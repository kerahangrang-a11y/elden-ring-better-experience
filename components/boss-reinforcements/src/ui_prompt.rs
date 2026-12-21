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

use crate::log;

static ACTIVE_SLOTS: AtomicU64 = AtomicU64::new(0);
static NOTIFICATION_IDS: [AtomicI32; 64] = [const { AtomicI32::new(0) }; 64];
const OPEN_GENERIC_DIALOG: i32 = 17;
const FORCE_CLOSE_GENERIC_DIALOG: i32 = 18;
const CHECK_GENERIC_DIALOG_OPEN: i32 = 58;
const PLAYER_TALK_ID: i32 = 1000;
const MODAL_VISIBILITY_GRACE: Duration = Duration::from_millis(450);
const MODAL_MAX_LIFETIME: Duration = Duration::from_secs(2);

struct ModalState {
    slot: usize,
    opened_at: Instant,
    seen_open: bool,
    visibility_logged: bool,
    custom_text: bool,
    line: Box<str>,
    fallback_notification_text_id: i32,
    log_enabled: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum PromptRoute {
    Modal,
    Notification,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum ModalDecision {
    Wait,
    MarkOpen,
    Closed,
    Fallback,
    Expired,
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
    show_internal(slot, line, fallback_text_id, false)
}

fn show_internal(
    slot: usize,
    line: &str,
    fallback_text_id: i32,
    log_enabled: bool,
) -> Option<&'static str> {
    // The system-announcement queue is driven by the game's own HUD state
    // machine. Prefer it over the raw blinking-message fields, whose writes can
    // be consumed without leaving a visible message.
    if enqueue_system_announcement(line) {
        log::line(
            log_enabled,
            format_args!("prompt notification: slot={slot} channel=system_announcement"),
        );
        return Some("system_announcement");
    }
    if let Some(text_id) = activate_text_slot(slot, line) {
        let Ok(fe_man) = (unsafe { CSFeManImp::instance_mut() }) else {
            clear_text_slot(slot);
            return None;
        };
        NOTIFICATION_IDS[slot].store(text_id, Ordering::Release);
        fe_man.blinking_message_id = text_id;
        fe_man.blinking_message_priority = 10;
        log::line(
            log_enabled,
            format_args!(
                "prompt notification: slot={slot} channel=custom_blinking text_id={text_id}"
            ),
        );
        return Some("custom_blinking");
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
    log::line(
        log_enabled,
        format_args!(
            "prompt notification: slot={slot} channel=vanilla_blinking text_id={fallback_text_id}"
        ),
    );
    Some("vanilla_blinking")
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

fn show_modal(
    slot: usize,
    line: &str,
    fallback_text_id: i32,
    fallback_notification_text_id: i32,
    log_enabled: bool,
) -> Option<&'static str> {
    if MODAL.lock().unwrap_or_else(|e| e.into_inner()).is_some() {
        return None;
    }
    let (text_id, custom_text, source) = match activate_text_slot(slot, line) {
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
    *MODAL.lock().unwrap_or_else(|e| e.into_inner()) = Some(ModalState {
        slot,
        opened_at: Instant::now(),
        seen_open: false,
        visibility_logged: false,
        custom_text,
        line: line.into(),
        fallback_notification_text_id,
        log_enabled,
    });
    log::line(
        log_enabled,
        format_args!("prompt modal requested: slot={slot} source={source} text_id={text_id}"),
    );
    Some(source)
}

fn prompt_route(style: &str, safe_for_modal: bool) -> PromptRoute {
    let style = style.trim();
    if style.eq_ignore_ascii_case("modal") {
        PromptRoute::Modal
    } else if style.eq_ignore_ascii_case("notification") {
        PromptRoute::Notification
    } else if safe_for_modal {
        PromptRoute::Modal
    } else {
        PromptRoute::Notification
    }
}

fn modal_decision(seen_open: bool, is_open: bool, elapsed: Duration) -> ModalDecision {
    if is_open {
        if elapsed >= MODAL_MAX_LIFETIME {
            ModalDecision::Expired
        } else {
            ModalDecision::MarkOpen
        }
    } else if seen_open {
        ModalDecision::Closed
    } else if elapsed >= MODAL_VISIBILITY_GRACE {
        ModalDecision::Fallback
    } else {
        ModalDecision::Wait
    }
}

pub(crate) fn show_for(
    slot: usize,
    line: &str,
    style: &str,
    safe_for_modal: bool,
    fallback_modal_text_id: i32,
    fallback_notification_text_id: i32,
    log_enabled: bool,
) -> (bool, &'static str, &'static str) {
    let modal = || {
        show_modal(
            slot,
            line,
            fallback_modal_text_id,
            fallback_notification_text_id,
            log_enabled,
        )
    };
    let notification = || show_internal(slot, line, fallback_notification_text_id, log_enabled);
    match prompt_route(style, safe_for_modal) {
        PromptRoute::Modal => match modal() {
            Some(source) => (true, "modal", source),
            None => notification().map_or((false, "notification", "none"), |source| {
                (true, "notification", source)
            }),
        },
        PromptRoute::Notification => notification()
            .map_or((false, "notification", "none"), |source| {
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
    enum PollAction {
        None,
        MarkedOpen,
        Closed {
            slot: usize,
            custom_text: bool,
            lifetime: Duration,
            log_enabled: bool,
        },
        Fallback {
            slot: usize,
            line: Box<str>,
            custom_text: bool,
            fallback_text_id: i32,
            log_enabled: bool,
            waited: Duration,
        },
        Expired {
            slot: usize,
            custom_text: bool,
            lifetime: Duration,
            log_enabled: bool,
        },
    }

    let action = {
        let mut guard = MODAL.lock().unwrap_or_else(|e| e.into_inner());
        let Some(modal) = guard.as_mut() else {
            return;
        };
        let elapsed = modal.opened_at.elapsed();
        let is_open = generic_dialog_open();
        match modal_decision(modal.seen_open, is_open, elapsed) {
            ModalDecision::Wait => PollAction::None,
            ModalDecision::MarkOpen => {
                modal.seen_open = true;
                if !modal.visibility_logged {
                    modal.visibility_logged = true;
                    PollAction::MarkedOpen
                } else {
                    PollAction::None
                }
            }
            ModalDecision::Closed => {
                let slot = modal.slot;
                let custom_text = modal.custom_text;
                let lifetime = elapsed;
                let log_enabled = modal.log_enabled;
                *guard = None;
                PollAction::Closed {
                    slot,
                    custom_text,
                    lifetime,
                    log_enabled,
                }
            }
            ModalDecision::Fallback => {
                let slot = modal.slot;
                let line = modal.line.clone();
                let custom_text = modal.custom_text;
                let fallback_text_id = modal.fallback_notification_text_id;
                let log_enabled = modal.log_enabled;
                *guard = None;
                PollAction::Fallback {
                    slot,
                    line,
                    custom_text,
                    fallback_text_id,
                    log_enabled,
                    waited: elapsed,
                }
            }
            ModalDecision::Expired => {
                let slot = modal.slot;
                let custom_text = modal.custom_text;
                let lifetime = elapsed;
                let log_enabled = modal.log_enabled;
                *guard = None;
                PollAction::Expired {
                    slot,
                    custom_text,
                    lifetime,
                    log_enabled,
                }
            }
        }
    };

    match action {
        PollAction::None => {}
        PollAction::MarkedOpen => {
            let guard = MODAL.lock().unwrap_or_else(|e| e.into_inner());
            if let Some(modal) = guard.as_ref() {
                log::line(
                    modal.log_enabled,
                    format_args!(
                        "prompt modal visible: slot={} waited_ms={}",
                        modal.slot,
                        modal.opened_at.elapsed().as_millis()
                    ),
                );
            }
        }
        PollAction::Closed {
            slot,
            custom_text,
            lifetime,
            log_enabled,
        } => {
            log::line(
                log_enabled,
                format_args!(
                    "prompt modal closed: slot={slot} lifetime_ms={}",
                    lifetime.as_millis()
                ),
            );
            if custom_text {
                clear_text_slot(slot);
            }
        }
        PollAction::Fallback {
            slot,
            line,
            custom_text,
            fallback_text_id,
            log_enabled,
            waited,
        } => {
            if custom_text {
                clear_text_slot(slot);
            }
            let source =
                show_internal(slot, &line, fallback_text_id, log_enabled).unwrap_or("none");
            log::line(
                log_enabled,
                format_args!(
                    "prompt modal fallback: slot={slot} waited_ms={} reason=not_visible channel={source}",
                    waited.as_millis()
                ),
            );
        }
        PollAction::Expired {
            slot,
            custom_text,
            lifetime,
            log_enabled,
        } => {
            log::line(
                log_enabled,
                format_args!(
                    "prompt modal expired: slot={slot} lifetime_ms={} action=force_close",
                    lifetime.as_millis()
                ),
            );
            if custom_text {
                clear_text_slot(slot);
            }
            force_close_generic_dialog();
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
    with_talk_script(|script| {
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
    })
    .unwrap_or(false)
}

fn force_close_generic_dialog() -> bool {
    with_talk_script(|script| script.event((FORCE_CLOSE_GENERIC_DIALOG, [])).is_ok())
        .unwrap_or(false)
}

fn generic_dialog_open() -> bool {
    with_talk_script(|script| {
        script
            .env((CHECK_GENERIC_DIALOG_OPEN, [EzStateValue::Int32(0)]))
            .map(i32::from)
            .is_ok_and(|open| open != 0)
    })
    .unwrap_or(false)
}

fn with_talk_script<T>(f: impl FnOnce(&mut TalkScript) -> T) -> Option<T> {
    let Ok(world) = (unsafe { WorldChrMan::instance() }) else {
        return None;
    };
    let player = world.main_player.as_ref()?;
    let handle = player.chr_ins.field_ins_handle;
    let mut opener = TALK_OPENER.lock().unwrap_or_else(|e| e.into_inner());
    let script = opener
        .0
        .get_or_insert_with(|| Box::new(TalkScript::new(BlockId::none(), PLAYER_TALK_ID, handle)));
    script.npc_talk.base.field_ins_handle = handle;
    Some(f(script))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn prompt_style_selects_expected_route() {
        assert_eq!(prompt_route("Modal", false), PromptRoute::Modal);
        assert_eq!(
            prompt_route("notification", true),
            PromptRoute::Notification
        );
        assert_eq!(prompt_route("Auto", true), PromptRoute::Modal);
        assert_eq!(prompt_route("Auto", false), PromptRoute::Notification);
        assert_eq!(prompt_route("", false), PromptRoute::Notification);
    }

    #[test]
    fn modal_waits_for_game_query_before_fallback() {
        assert_eq!(
            modal_decision(false, false, Duration::from_millis(200)),
            ModalDecision::Wait
        );
        assert_eq!(
            modal_decision(false, false, MODAL_VISIBILITY_GRACE),
            ModalDecision::Fallback
        );
        assert_eq!(
            modal_decision(false, true, Duration::from_millis(100)),
            ModalDecision::MarkOpen
        );
    }

    #[test]
    fn modal_closes_and_expires_at_expected_points() {
        assert_eq!(
            modal_decision(true, false, Duration::from_millis(500)),
            ModalDecision::Closed
        );
        assert_eq!(
            modal_decision(true, true, MODAL_MAX_LIFETIME),
            ModalDecision::Expired
        );
    }
}
