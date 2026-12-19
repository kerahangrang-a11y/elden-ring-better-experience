use std::{
    sync::{
        Mutex,
        atomic::{AtomicI32, AtomicU64, Ordering},
    },
    time::{Duration, Instant},
};

use eldenring::{
    cs::{
        AnnounceNotification, BlockId, CSFeManImp, CSMenuManImp, MenuString, SoloParamRepository,
        TalkScript, WorldChrMan,
    },
    dltx::DLString,
    ez_state::EzStateValue,
};
use fromsoftware_shared::FromStatic;

static ACTIVE_SLOTS: AtomicU64 = AtomicU64::new(0);
static NOTIFICATION_IDS: [AtomicI32; 64] = [const { AtomicI32::new(0) }; 64];
const OPEN_GENERIC_DIALOG: i32 = 17;
const PLAYER_TALK_ID: i32 = 1000;

struct ModalState {
    slot: usize,
    opened_at: Instant,
    seen_open: bool,
    custom_text: bool,
}

impl Default for ModalState {
    fn default() -> Self {
        Self {
            slot: 0,
            opened_at: Instant::now(),
            seen_open: false,
            custom_text: false,
        }
    }
}

struct TalkOpener(Option<Box<TalkScript>>);
unsafe impl Send for TalkOpener {}

static MODAL: Mutex<Option<ModalState>> = Mutex::new(None);
static TALK_OPENER: Mutex<TalkOpener> = Mutex::new(TalkOpener(None));

fn activate_text_slot(slot: usize, line: &str) -> Option<i32> {
    if slot >= 64 {
        return None;
    }
    npc_spawner::texts::install();
    npc_spawner::texts::set(slot, line);
    if !npc_spawner::texts::hook_for_dialog() {
        return None;
    }
    let text_id = npc_spawner::texts::id(slot);
    ACTIVE_SLOTS.fetch_or(1u64 << slot, Ordering::AcqRel);
    Some(text_id)
}

pub(crate) fn show(slot: usize, line: &str, fallback_text_id: i32) -> Option<&'static str> {
    if let Some(text_id) = activate_text_slot(slot, line) {
        let Ok(fe_man) = (unsafe { CSFeManImp::instance_mut() }) else {
            clear_text_slot(slot);
            return None;
        };
        NOTIFICATION_IDS[slot].store(text_id, Ordering::Release);
        fe_man.blinking_message_id = text_id;
        fe_man.blinking_message_priority = 10;
        return Some("custom");
    }
    if enqueue_system_announcement(line) {
        return Some("direct_custom");
    }
    if fallback_text_id <= 0 || slot >= 64 {
        return None;
    }
    let Ok(fe_man) = (unsafe { CSFeManImp::instance_mut() }) else {
        return None;
    };
    NOTIFICATION_IDS[slot].store(fallback_text_id, Ordering::Release);
    fe_man.blinking_message_id = fallback_text_id;
    fe_man.blinking_message_priority = 10;
    Some("vanilla_fallback")
}

fn enqueue_system_announcement(line: &str) -> bool {
    let Ok(params) = (unsafe { SoloParamRepository::instance() }) else {
        return false;
    };
    let Ok(allocated_string) = DLString::from_str(line, params.wep_reinforces.allocator) else {
        return false;
    };
    let Ok(menu_man) = (unsafe { CSMenuManImp::instance_mut() }) else {
        return false;
    };
    menu_man
        .system_announce_view_model
        .notifications
        .push_back(AnnounceNotification {
            is_active: true,
            message: MenuString {
                static_string: std::ptr::null(),
                allocated_string,
            },
        });
    true
}

pub(crate) fn show_modal(slot: usize, line: &str, fallback_text_id: i32) -> Option<&'static str> {
    if MODAL.lock().unwrap_or_else(|e| e.into_inner()).is_some() {
        return None;
    }
    let (text_id, custom_text, mut source) = match activate_text_slot(slot, line) {
        Some(text_id) => (text_id, true, "custom"),
        None if fallback_text_id > 0 => (fallback_text_id, false, "vanilla_fallback"),
        None => return None,
    };
    if !open_generic_dialog(text_id) {
        if custom_text {
            clear_text_slot(slot);
        }
        return None;
    }
    if !custom_text && enqueue_system_announcement(line) {
        source = "vanilla_fallback_with_custom_banner";
    }
    *MODAL.lock().unwrap_or_else(|e| e.into_inner()) = Some(ModalState {
        slot,
        opened_at: Instant::now(),
        seen_open: false,
        custom_text,
    });
    Some(source)
}

pub(crate) fn show_for(
    slot: usize,
    line: &str,
    style: &str,
    safe_for_modal: bool,
    fallback_modal_text_id: i32,
    fallback_notification_text_id: i32,
) -> (bool, &'static str, &'static str) {
    let modal = || show_modal(slot, line, fallback_modal_text_id);
    let notification = || show(slot, line, fallback_notification_text_id);
    match style.trim().to_ascii_lowercase().as_str() {
        "modal" => match modal() {
            Some(source) => (true, "modal", source),
            None => notification().map_or((false, "notification", "none"), |source| {
                (true, "notification", source)
            }),
        },
        "notification" => notification().map_or((false, "notification", "none"), |source| {
            (true, "notification", source)
        }),
        _ if safe_for_modal => match modal() {
            Some(source) => (true, "modal", source),
            None => notification().map_or((false, "notification", "none"), |source| {
                (true, "notification", source)
            }),
        },
        _ => notification().map_or((false, "notification", "none"), |source| {
            (true, "notification", source)
        }),
    }
}

pub(crate) fn clear(slot: usize) {
    if let Some(modal) = MODAL.lock().unwrap_or_else(|e| e.into_inner()).as_ref() {
        if modal.slot == slot {
            return;
        }
    }
    clear_text_slot(slot);
}

pub(crate) fn modal_open() -> bool {
    MODAL.lock().unwrap_or_else(|e| e.into_inner()).is_some()
}

pub(crate) fn poll() {
    let closed = {
        let mut guard = MODAL.lock().unwrap_or_else(|e| e.into_inner());
        let Some(modal) = guard.as_mut() else {
            return;
        };
        let menu_open = popup_menu_open();
        if menu_open {
            modal.seen_open = true;
            None
        } else if modal.seen_open || modal.opened_at.elapsed() >= Duration::from_secs(2) {
            let slot = modal.slot;
            let custom_text = modal.custom_text;
            *guard = None;
            Some((slot, custom_text))
        } else {
            None
        }
    };
    if let Some((slot, custom_text)) = closed {
        if custom_text {
            clear_text_slot(slot);
        }
    }
}

fn clear_text_slot(slot: usize) {
    if slot >= 64 {
        return;
    }
    let bit = 1u64 << slot;
    let custom_text_id = npc_spawner::texts::id(slot);
    let shown_text_id = NOTIFICATION_IDS[slot].swap(0, Ordering::AcqRel);
    if let Ok(fe_man) = unsafe { CSFeManImp::instance_mut() } {
        if fe_man.blinking_message_id == custom_text_id
            || (shown_text_id != 0 && fe_man.blinking_message_id == shown_text_id)
        {
            fe_man.blinking_message_id = 0;
            fe_man.blinking_message_priority = 0;
        }
        if fe_man.subarea_name_popup_message_id == custom_text_id {
            fe_man.subarea_name_popup_message_id = 0;
        }
    }
    npc_spawner::texts::set(slot, "");
    let previous = ACTIVE_SLOTS.fetch_and(!bit, Ordering::AcqRel);
    if previous & !bit == 0 {
        npc_spawner::texts::unhook();
    }
}

fn open_generic_dialog(text_id: i32) -> bool {
    let Ok(world) = (unsafe { WorldChrMan::instance() }) else {
        return false;
    };
    let Some(player) = world.main_player.as_ref() else {
        return false;
    };
    let handle = player.chr_ins.field_ins_handle;
    let mut opener = TALK_OPENER.lock().unwrap_or_else(|e| e.into_inner());
    let script = opener
        .0
        .get_or_insert_with(|| Box::new(TalkScript::new(BlockId::none(), PLAYER_TALK_ID, handle)));
    script.npc_talk.base.field_ins_handle = handle;
    script
        .event((
            OPEN_GENERIC_DIALOG,
            [
                EzStateValue::Int32(7),
                EzStateValue::Int32(text_id),
                EzStateValue::Int32(1),
                EzStateValue::Int32(0),
                EzStateValue::Int32(1),
            ],
        ))
        .is_ok()
}

fn popup_menu_open() -> bool {
    let Ok(man) = (unsafe { CSMenuManImp::instance() }) else {
        return false;
    };
    let Some(popup) = man.popup_menu else {
        return false;
    };
    let job = unsafe {
        (popup.as_ptr() as *const u8)
            .add(0xB0)
            .cast::<usize>()
            .read_unaligned()
    };
    job != 0 && job != usize::MAX
}
