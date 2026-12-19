mod attraction;
mod config;
mod log;
mod priority;
mod reinforcements;
mod ui_prompt;

use std::{
    ffi::c_void,
    panic::AssertUnwindSafe,
    path::PathBuf,
    sync::{Mutex, OnceLock},
    thread,
    time::{Duration, Instant},
};

use eldenring::{
    cs::{BlockId, CSTaskGroupIndex, CSTaskImp, SoloParamRepository, WorldChrMan},
    fd4::FD4TaskData,
};
use fromsoftware_shared::{FromStatic, SharedTaskImpExt};
use npc_spawner::{
    arena::{Arena, PlayerView},
    catalog, formation, game,
};
use windows::Win32::{
    Foundation::{HINSTANCE, HMODULE},
    System::{LibraryLoader::GetModuleFileNameW, Threading::GetCurrentProcessId},
};

const BUILD: &str = concat!(
    "BetterExperience.BossReinforcements ",
    env!("CARGO_PKG_VERSION")
);
const DLL_PROCESS_ATTACH: u32 = 1;

struct State {
    arena: Arena,
    controller: reinforcements::Controller,
    attraction_arena: Arena,
    attraction: attraction::Controller,
    next_catalog_try: Option<Instant>,
    catalog_logged: bool,
    had_player: bool,
    last_player: Option<(usize, [f32; 3], (u8, u8, u8, u8), Instant)>,
}

impl Default for State {
    fn default() -> Self {
        Self {
            arena: Arena::default(),
            controller: reinforcements::Controller::default(),
            attraction_arena: Arena::default(),
            attraction: attraction::Controller::default(),
            next_catalog_try: None,
            catalog_logged: false,
            had_player: false,
            last_player: None,
        }
    }
}

static STATE: Mutex<Option<State>> = Mutex::new(None);
static STARTED: OnceLock<()> = OnceLock::new();

#[unsafe(no_mangle)]
/// # Safety
/// Windows loader entry point.
pub unsafe extern "system" fn DllMain(hmodule: HINSTANCE, reason: u32, _: *mut c_void) -> i32 {
    if reason != DLL_PROCESS_ATTACH {
        return 1;
    }
    let mut buf = [0u16; 1024];
    let n = unsafe { GetModuleFileNameW(Some(HMODULE(hmodule.0)), &mut buf) } as usize;
    let path = PathBuf::from(String::from_utf16_lossy(&buf[..n]));
    if let Some(dir) = path.parent() {
        start(dir.to_path_buf());
    }
    1
}

fn start(dir: PathBuf) {
    if STARTED.set(()).is_err() {
        return;
    }
    log::init(&dir);
    log::line(
        true,
        format_args!(
            "{BUILD} loaded (pid {}) from {}",
            unsafe { GetCurrentProcessId() },
            dir.display()
        ),
    );

    thread::spawn(move || {
        let started = Instant::now();
        let mut last_error = String::new();
        let task = loop {
            match CSTaskImp::wait_for_instance(Duration::ZERO) {
                Ok(task) => break task,
                Err(error) => {
                    let error = format!("{error:?}");
                    if error != last_error {
                        log::line(true, format_args!("waiting for task scheduler: {error}"));
                        last_error = error;
                    }
                    if started.elapsed() > Duration::from_secs(180) {
                        log::line(
                            true,
                            format_args!("task scheduler unavailable after 180 s; mod inactive"),
                        );
                        return;
                    }
                    thread::sleep(Duration::from_millis(250));
                }
            }
        };
        std::mem::forget(
            task.run_recurring(frame as fn(&FD4TaskData), CSTaskGroupIndex::FrameBegin),
        );
        log::line(true, format_args!("frame task installed"));
    });
}

fn frame(_: &FD4TaskData) {
    if std::panic::catch_unwind(AssertUnwindSafe(frame_inner)).is_err() {
        log::line(true, format_args!("panic in frame task (caught)"));
    }
}

fn frame_inner() {
    ui_prompt::poll();
    let mut guard = STATE.lock().unwrap_or_else(|e| e.into_inner());
    let state = guard.get_or_insert_with(State::default);

    let Ok(world) = (unsafe { WorldChrMan::instance_mut() }) else {
        return;
    };
    let Some(player) = world.main_player.as_ref() else {
        if state.had_player {
            state.had_player = false;
            state.last_player = None;
            state.arena.forget_world();
            state.controller.reset();
            state.attraction_arena.forget_world();
            state.attraction.reset();
            log::line(
                true,
                format_args!("world unloaded; reinforcement state cleared"),
            );
        }
        return;
    };

    let pc = &player.chr_ins;
    let block_id = pc.block_id;
    if block_id == BlockId::none() {
        if state.had_player
            || !state.arena.spawned.is_empty()
            || state.arena.queued() > 0
            || state.controller.is_active()
            || !state.attraction_arena.spawned.is_empty()
            || state.attraction_arena.queued() > 0
            || state.attraction.is_active()
        {
            state.had_player = false;
            state.last_player = None;
            state.arena.forget_world();
            state.controller.reset();
            state.attraction_arena.forget_world();
            state.attraction.reset();
            log::line(
                true,
                format_args!("waiting for playable world (title or transition)"),
            );
        }
        return;
    }
    let q = pc.modules.physics.orientation;
    let p = pc.modules.physics.position;
    let view = PlayerView {
        ptr: pc as *const _ as usize,
        pos: [p.0, p.1, p.2],
        forward: formation::forward_of([q.0, q.1, q.2, q.3]),
        target: pc.is_locked_on.then(|| {
            [
                pc.lock_on_target_position.0,
                pc.lock_on_target_position.1,
                pc.lock_on_target_position.2,
            ]
        }),
        team: pc.team_type,
    };
    let player_dead = pc.modules.data.hp <= 0;
    let block = (
        block_id.area(),
        block_id.block(),
        block_id.region(),
        block_id.index(),
    );
    let now = Instant::now();
    let transition = state.last_player.is_some_and(|(ptr, pos, last_block, at)| {
        ptr != view.ptr
            || last_block != block
            || (now.saturating_duration_since(at) <= Duration::from_secs(2)
                && distance_3d(pos, view.pos) > 25.0)
    });
    let had_activity = !state.arena.spawned.is_empty()
        || state.arena.queued() > 0
        || state.controller.is_active()
        || !state.attraction_arena.spawned.is_empty()
        || state.attraction_arena.queued() > 0
        || state.attraction.is_active();
    state.last_player = Some((view.ptr, view.pos, block, now));
    if transition {
        state.arena.forget_world();
        state.controller.reset();
        state.attraction_arena.forget_world();
        state.attraction.reset();
        if had_activity {
            log::line(
                true,
                format_args!(
                    "world transition detected at {block_id}; reinforcement state cleared"
                ),
            );
        }
    }

    if !state.had_player {
        state.had_player = true;
        log::line(
            true,
            format_args!(
                "{BUILD}: player loaded at ({:.2},{:.2},{:.2}) block={block_id}; debug ChrSet {:?} of {}",
                view.pos[0],
                view.pos[1],
                view.pos[2],
                game::debug_set_used(world),
                world.debug_chr_set.capacity
            ),
        );
    }

    if !catalog::is_built() && state.next_catalog_try.is_none_or(|at| Instant::now() >= at) {
        state.next_catalog_try = Some(Instant::now() + Duration::from_secs(1));
        let params_ready = unsafe { SoloParamRepository::instance() }.is_ok_and(|repo| {
            repo.solo_param_holders
                .get(6)
                .and_then(|holder| holder.get_res_cap(0))
                .is_some()
        });
        if !params_ready {
            return;
        }
        npc_spawner::texts::install();
        if let Some(dir) = log::dir() {
            catalog::build(dir, false);
        }
        if catalog::is_built() && !state.catalog_logged {
            state.catalog_logged = true;
            log::line(
                true,
                format_args!(
                    "catalog ready: {} NpcParam rows with names, types and map zones",
                    catalog::entry_count()
                ),
            );
        }
    }

    if !state.arena.creator_checked {
        state.arena.creator_checked = true;
        state.arena.creator = game::find_creator(world);
        state.arena.lookup = game::find_allocator_lookup(world);
        state.attraction_arena.creator = state.arena.creator;
        state.attraction_arena.lookup = state.arena.lookup;
        log::line(
            true,
            format_args!(
                "spawner ready: creator=0x{:x}, allocator_lookup=0x{:x}",
                state.arena.creator, state.arena.lookup
            ),
        );
    }

    {
        let State {
            arena,
            controller,
            attraction_arena,
            attraction,
            ..
        } = state;
        arena.step_spawning(world);
        arena.maintain(world, true, false);
        attraction_arena.step_spawning(world);
        attraction_arena.maintain(world, true, false);
        if !arena.spawned.is_empty() {
            arena.boss_fixes(world, &view);
        }
        controller.tick(world, arena, &view, player_dead);
        attraction.tick(world, attraction_arena, &view, player_dead);
    }
}

fn distance_3d(a: [f32; 3], b: [f32; 3]) -> f32 {
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let dz = a[2] - b[2];
    (dx * dx + dy * dy + dz * dz).sqrt()
}
