from .base_support import *
from .coordinates import enable_dpi_awareness, get_client_rect_screen, is_unset_calibration, resolve_calibration
from .config import normalize_auto_pop_biomes, save_config as core_save_config

class LifecycleMixin:
    # `detection_running` is a generation-aware property. Background loops
    # spawned by start_detection register their run generation (see the
    # thread spawner in mixin_detection); after a quick Stop->Start old
    # (zombie) loop threads from the previous run see False here and exit
    # instead of silently duplicating their work (this is how Anti-AFK used
    # to fire 3x per interval after two quick restarts).
    @property
    def detection_running(self):
        if not getattr(self, "_run_flag", False):
            return False
        gen = getattr(self, "_thread_gen", {}).get(threading.get_ident())
        return gen is None or gen == getattr(self, "_detection_gen", 0)

    @detection_running.setter
    def detection_running(self, value):
        self._run_flag = bool(value)

    def _register_loop_thread(self):
        """Mark the CURRENT thread as belonging to the active detection run."""
        if not hasattr(self, "_thread_gen"):
            self._thread_gen = {}
        self._thread_gen[threading.get_ident()] = getattr(self, "_detection_gen", 0)

    def _calibration_watch_loop(self):
        """Follow the Roblox window with the calibration points.

        The metadata is the truth, the pixels are only where it points right
        now. When the window moves or the resolution changes they are
        recalculated.
        """
        while True:
            try:
                rect = get_client_rect_screen()
                if rect and tuple(rect) != tuple(self._calibration_rect or ()):
                    self._calibration_rect = rect
                    self._refresh_calibration_pixels(rect)
            except Exception:
                pass
            # Window geometry changes only when the user moves/resizes the
            # client; 3 s keeps the always-on watcher almost free.
            time.sleep(3.0)

    def _refresh_calibration_pixels(self, rect):
        """Recalculate the stored coordinates for the current client area."""
        meta = self.config.get("_calibration_meta")
        if not isinstance(meta, dict) or not meta:
            return
        changed = {}
        for key, entry in meta.items():
            current = self.config.get(key)
            if not isinstance(entry, dict) or is_unset_calibration(current):
                continue
            resolved = resolve_calibration(entry, rect)
            if resolved is None:
                continue
            if isinstance(current, (list, tuple)) and list(current) == list(resolved):
                continue
            self.config[key] = list(resolved)
            changed[key] = list(resolved)
        if not changed:
            return
        try:
            core_save_config(changed)
        except Exception:
            pass

    def _unregister_loop_thread(self):
        try:
            self._thread_gen.pop(threading.get_ident(), None)
        except Exception:
            pass

    def __init__(self):
        enable_dpi_awareness()
        try:
            locale.setlocale(locale.LC_ALL, 'en_US.UTF-8')
        except locale.Error:
            locale.setlocale(locale.LC_ALL, '')

        self.logs_dir = os.path.join(os.getenv('LOCALAPPDATA'), 'Roblox', 'logs')
        self.config = self.load_config()
        # The calibration coordinates follow the Roblox window — see
        # _calibration_watch_loop.
        self._calibration_rect = None
        threading.Thread(target=self._calibration_watch_loop, daemon=True, name="CalibrationWatch").start()
        # Read both historical spellings without deleting or rewriting user data.
        raw_webhook = self.config.get("webhook_urls")
        if not raw_webhook:
            raw_webhook = self.config.get("webhook_url", "")
        if isinstance(raw_webhook, list):
            self.webhook_urls = [u for u in raw_webhook if isinstance(u, str) and u.strip()]
        elif isinstance(raw_webhook, str):
            rw = raw_webhook.strip()
            if rw.startswith("[") and rw.endswith("]"):
                try:
                    parsed = json.loads(rw)
                    if isinstance(parsed, list):
                        self.webhook_urls = [u for u in parsed if isinstance(u, str) and u.strip()]
                    else:
                        self.webhook_urls = [rw] if rw else []
                except Exception:
                    self.webhook_urls = [rw] if rw else []
            else:
                self.webhook_urls = [rw] if rw else []
        else:
            self.webhook_urls = []
        
        self._active_webhook_channel_lookup_urls = []
        self._active_webhook_channel_mentions = []
        try:
            if hasattr(self, "refresh_active_webhook_channels"):
                threading.Thread(
                    target=self.refresh_active_webhook_channels,
                    args=(True,),
                    daemon=True,
                    name="InitWebhookChannels"
                ).start()
        except Exception as e:
            try:
                print(f"Failed to resolve active webhook channels on startup: {e}")
            except Exception:
                pass
        # Startup must not block on Fandom. The cache/snapshot is instant; the
        # live wiki refresh runs in the background once the panel is up (a
        # slow line used to freeze the window for tens of seconds here).
        self.auras_data = self.load_auras_json(allow_network=False)
        self.logs = self.load_logs()
        self.biome_data = self.load_biome_data(allow_network=False)

        # Sync biome_notifier with biome_data from GitHub so new biomes appear in frontend
        if "biome_notifier" not in self.config:
            self.config["biome_notifier"] = {}
        for biome_name in self.biome_data.keys():
            if biome_name != "NORMAL" and biome_name not in self.config["biome_notifier"]:
                self.config["biome_notifier"][biome_name] = "Message"

        self.config["auto_pop_biomes"] = normalize_auto_pop_biomes(self.config, list(self.biome_data.keys()))

        self.current_biome = None
        self._pending_biome_observation = None
        self._previous_confirmed_biome = None
        self._biome_refresh_lock = threading.Lock()
        self._biome_refresh_failed = False
        self._biome_refresh_started = None
        self._biome_refresh_for_unknown = False
        self.last_sent = {biome: datetime.min for biome in self.biome_data}

        self.biome_counts = self.config.get("biome_counts", {})
        for biome in self.biome_data.keys():
            if biome not in self.biome_counts:
                self.biome_counts[biome] = 0

        self.merchant_counts = self.config.get("merchant_counts", {})
        for merchant in ("Mari", "Jester", "Rin"):
            if merchant not in self.merchant_counts:
                self.merchant_counts[merchant] = 0
        self.config["merchant_counts"] = self.merchant_counts

        # Offline parking: the macro stays "started" while the watcher waits
        # for the line, only the main loop is suspended. `_offline_cancel`
        # lets Stop (F2 / panel) end that wait instead of leaving it parked.
        self._offline_watch_active = False
        self._offline_cancel = threading.Event()
        self._offline_since = None
        self._offline_report_pending = False

        # Live wiki refresh (aura + biome) on a daemon thread — see
        # _background_wiki_refresh.
        try:
            threading.Thread(
                target=self._background_wiki_refresh,
                name="WikiDataRefresh",
                daemon=True,
            ).start()
        except Exception:
            pass

        self.start_time = None
        self.saved_session = self.parse_session_time(self.config.get("session_time", "0:00:00"))
        self._session_window_reset_performed = False
        self.current_session = 0
        self.session_window_start = None
        session_window_str = self.config.get("session_window_start", "")
        if session_window_str:
            try:
                self.session_window_start = datetime.fromisoformat(session_window_str)
            except Exception:
                self.session_window_start = None
        self.has_started_once = False
        self.stop_sent = False
        self.just_reconnected = False
        self.reconnect_confirm_deadline = None
        # True only while the offline watcher is relaunching into the game;
        # start_detection keeps reconnecting_state set until the cycle ends.
        self._join_pending = False
        self._last_in_game_probe = 0.0
        self._ingame_lost_since = 0.0

        self.last_position = 0
        self._run_flag = False
        self._detection_gen = 0
        self._thread_gen = {}
        self.detection_running = False
        self.detection_thread = None
        self.lock = threading.Lock()
        self._log_lock = threading.Lock()
        self.biome_history = []

        # item use
        self.last_br_time = datetime.min
        self.last_sc_time = datetime.min
        self.last_mt_time = datetime.min
        self.last_crack_time = datetime.min
        self.on_auto_merchant_state = False
        self._br_sc_running = False
        self._portable_crack_running = False
        self._cancel_next_actions_until = datetime.min
        self._merchant_condition = threading.Condition()
        self._remote_running = False
        self._mt_running = getattr(self, "_mt_running", False)
        self._action_scheduler = ActionScheduler(self)
        # Buff variables
        self.auto_pop_state = False
        self.buff_vars = {}
        self.buff_amount_vars = {}
        self.easyocr_active = True
        self._easyocr_reader = None
        self._easyocr_lock = threading.Lock()
        # Reconnect state
        self.reconnecting_state = False
        self._pending_fishing_failsafe_rejoin = False
        self.timer_paused_by_disconnect = False
        self.register_shutdown_handler()
        self.initialize_paths_and_files()
        self._obby_running = False
        self.last_obby_claim = datetime.min
        self._eden_running = False
        self._eden_path_pending = False
        self._potion_thread_active = False
        self._fishing_busy = False
        screenshot_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "EndSolMacro", "images")
        try:
            if os.path.exists(screenshot_dir):
                for fname in os.listdir(screenshot_dir):
                    if fname.startswith(("merchant_", "aura_", "inventory_", "quest", "remote_")):
                        try:
                            os.remove(os.path.join(screenshot_dir, fname))
                        except Exception:
                            pass
        except Exception as e:
            try:
                self.error_logging(e, "Error deleting merchant images on startup")
            except Exception:
                pass

        # start gui
        self.variables = {}

        # --- ConfigVar (replaces Tkinter BooleanVar / StringVar) ----
        # These let detection threads call  self.xxx_var.get()  without a Tkinter root window. 
        # The modern TSX frontend uses pywebview to set these values via the API.
        
        self.mt_var               = ConfigVar(self.config, "merchant_teleporter", False)
        self.mt_duration_var      = ConfigVar(self.config, "mt_duration", "1")
        self.br_var               = ConfigVar(self.config, "biome_randomizer", False)
        self.br_duration_var      = ConfigVar(self.config, "br_duration", "30")
        self.sc_var               = ConfigVar(self.config, "strange_controller", False)
        self.sc_duration_var      = ConfigVar(self.config, "sc_duration", "15")
        self.disabled_biomes_br_sc_var = ConfigVar(self.config, "disabled_biomes_br_sc", [])
        self.anti_afk_var         = ConfigVar(self.config, "anti_afk", True)
        # Memory Match automation
        self.memory_match_enabled_var = ConfigVar(self.config, "memory_match_enabled", False)
        self.memory_match_play_on_fishing_var = ConfigVar(self.config, "memory_match_play_on_fishing", True)
        self.memory_match_cell_padding_var = ConfigVar(self.config, "memory_match_cell_padding", 4)
        # Quest Board automation (self-sufficient quests only)
        self.quest_board_enabled_var = ConfigVar(self.config, "quest_board_enabled", False)
        self.quest_board_check_interval_var = ConfigVar(self.config, "quest_board_check_interval_minutes", "15")
        self.quest_board_play_with_fishing_var = ConfigVar(self.config, "quest_board_play_with_fishing", True)
        self.anti_afk_interval_var = ConfigVar(self.config, "anti_afk_interval", "5")
        self.auto_reconnect_var   = ConfigVar(self.config, "auto_reconnect", False)
        self.macro_idle_mode_var  = ConfigVar(self.config, "enable_idle_mode", False)
        self.auto_roblox_fullscreen_var = ConfigVar(self.config, "auto_roblox_fullscreen", False)
        self.auto_chat_close_var  = ConfigVar(self.config, "auto_chat_close", False)
        self.auto_pop_glitched_var = ConfigVar(self.config, "auto_pop_glitched", False)
        self.enable_aura_detection_var = ConfigVar(self.config, "enable_aura_detection", False)
        self.enable_aura_record_var   = ConfigVar(self.config, "enable_aura_record", False)
        self.aura_record_keybind_var  = ConfigVar(self.config, "aura_record_keybind", "shift + F8")
        self.aura_record_minimum_var  = ConfigVar(self.config, "aura_record_minimum", "500000")
        self.aura_screenshot_var      = ConfigVar(self.config, "aura_detection_screenshot", False)
        self.periodical_aura_var      = ConfigVar(self.config, "periodical_aura_screenshot", False)
        self.periodical_aura_interval_var = ConfigVar(self.config, "periodical_aura_interval", "5")
        self.periodical_inventory_var     = ConfigVar(self.config, "periodical_inventory_screenshot", False)
        self.periodical_inventory_interval_var = ConfigVar(self.config, "periodical_inventory_interval", "5")
        self.auto_merchant_in_limbo_var = ConfigVar(self.config, "auto_merchant_in_limbo", False)
        self.auto_claim_quests_var     = ConfigVar(self.config, "auto_claim_daily_quests", False)
        self.auto_claim_interval_var   = ConfigVar(self.config, "auto_claim_interval", "30")
        self.enable_obby_var            = ConfigVar(self.config, "enable_obby_path", False)
        self.obby_claim_interval_var    = ConfigVar(self.config, "obby_claim_interval", "15")
        self.enable_potion_crafting_var = ConfigVar(self.config, "enable_potion_crafting", False)
        self.selected_potion_file_var = ConfigVar(self.config, "selected_potion_file", "")
        self.potion_file_1_var = ConfigVar(self.config, "potion_file_1", "")
        self.potion_file_2_var = ConfigVar(self.config, "potion_file_2", "")
        self.potion_file_3_var = ConfigVar(self.config, "potion_file_3", "")
        self.potion_last_file_var = ConfigVar(self.config, "potion_last_file", "")
        self.reset_on_rare_var     = ConfigVar(self.config, "reset_on_rare", False)
        self.teleport_back_to_limbo_var = ConfigVar(self.config, "teleport_back_to_limbo", False)
        self.enable_buff_glitched_var   = ConfigVar(self.config, "enable_buff_glitched", False)
        self.record_rarest_biome_var    = ConfigVar(self.config, "record_rare_biome", False)
        self.rarest_biome_keybind_var   = ConfigVar(self.config, "rare_biome_record_keybind", "shift + F8")
        self.click_delay_var            = ConfigVar(self.config, "inventory_click_delay", "0")
        self.enable_ocr_failsafe_var    = ConfigVar(self.config, "enable_ocr_failsafe", False)
        self.fishing_mode_var           = ConfigVar(self.config, "fishing_mode", False)
        self.fishing_ui_nav_close_var   = ConfigVar(self.config, "fishing_ui_nav_close", False)
        self.ping_minimum_var           = ConfigVar(self.config, "ping_minimum", "100000")
        self.aura_user_id_var           = ConfigVar(self.config, "aura_user_id", "")
        self.force_ping_auras_var       = ConfigVar(self.config, "force_ping_auras", "")
        self.force_record_auras_var     = ConfigVar(self.config, "force_record_auras", "")
        self.ping_mari_var              = ConfigVar(self.config, "ping_mari", False)
        self.mari_user_id_var           = ConfigVar(self.config, "mari_user_id", "")
        self.ping_jester_var            = ConfigVar(self.config, "ping_jester", False)
        self.jester_user_id_var         = ConfigVar(self.config, "jester_user_id", "")
        self.enable_jester_exchange_var = ConfigVar(self.config, "enable_jester_exchange", False)
        self.jester_exchange_threshold_var = ConfigVar(self.config, "jester_exchange_threshold", "3")
        self.ping_rin_var               = ConfigVar(self.config, "ping_rin", False)
        self.rin_user_id_var            = ConfigVar(self.config, "rin_user_id", "")
        self.merchant_extra_slot_var    = ConfigVar(self.config, "merchant_extra_slot", "0")
        self.remote_access_var          = ConfigVar(self.config, "remote_access_enabled", False)
        self.remote_bot_token_var       = ConfigVar(self.config, "remote_bot_token", "")
        self.remote_allowed_user_id_var = ConfigVar(self.config, "remote_allowed_user_id", "")

        # Eden detection:
        self.eden_detection_var         = ConfigVar(self.config, "eden_detection", False)
        self.eden_check_interval_var    = ConfigVar(self.config, "eden_check_interval", "5")
        self.ping_eden_var              = ConfigVar(self.config, "ping_eden", False)
        self.eden_user_id_var           = ConfigVar(self.config, "eden_user_id", "")
        self._eden_checking_pending     = False
        self._eden_checking             = False
        
        if not hasattr(self, "_help_command_list"):
            self._help_command_list = [
                ("start", "", "Start the macro (biome detection)."),
                ("stop", "", "Stop the macro at the next safe point."),
                ("status", "", "Show current macro status."),
                ("close_roblox_and_stop_macro", "", "Stop the macro and close Roblox at the next safe point."),
                ("screenshot", "[target]", "Send a screenshot to your webhooks. Fullscreen keeps the fishing spot."),
                ("screenshot_all", "", "Send a screenshot of every Roblox window in Multi-Instances mode."),
                ("equip_aura", "{name}", "Search for and equip an aura by name."),
                ("reroll_quest", "{quest name}", "Reroll a daily quest."),
                ("check_merchant", "", "Use merchant teleporter and check for merchant."),
                ("use", "{item_name} {amount}", "Use an item remotely."),
                ("rejoin", "", "Request a server rejoin through Auto Reconnect."),
                ("toggle", "{feature} [on|off]", "Turn a macro feature on or off (fishing, idle, potion, ...)."),
                ("logs", "[lines]", "Send the last lines of the macro log."),
                ("biome", "", "Show the current biome, the last aura and the biome counts."),
                ("stats", "", "Show today's macro stats."),
                ("restart_macro", "", "Stop and start the macro again."),
            ]
        if not hasattr(self, "remote_worker_running"):
            self.remote_worker_running = False
        if not hasattr(self, "remote_bot_thread"):
            self.remote_bot_thread = None
        if not hasattr(self, "remote_bot_obj"):
            self.remote_bot_obj = None
        if not hasattr(self, "_remote_running"):
            self._remote_running = False

        self.auto_pop_cyberspace_var    = ConfigVar(self.config, "auto_pop_cyberspace", False)
        self.auto_pop_dreamspace_var    = ConfigVar(self.config, "auto_pop_dreamspace", False)
        self.cyberspace_only_warp_var   = ConfigVar(self.config, "cyberspace_only_warp", False)
        self.azerty_mode_var            = ConfigVar(self.config, "azerty_mode", False)

        # ── Frontend-controlled settings that were missing ConfigVars ──
        self.rare_biome_screenshot_var      = ConfigVar(self.config, "rare_biome_screenshot", False)
        self.auto_update_enabled_var        = ConfigVar(self.config, "auto_update_enabled", True)
        self.enable_glitch_effect_var       = ConfigVar(self.config, "enable_glitch_effect", False)
        self.enable_potion_switching_var    = ConfigVar(self.config, "enable_potion_switching", False)
        self.potion_switch_interval_var     = ConfigVar(self.config, "potion_switch_interval", "60")

        # ── Auto-start on idle ──
        self.auto_start_on_idle_var         = ConfigVar(self.config, "auto_start_on_idle", False)
        self.auto_start_idle_minutes_var    = ConfigVar(self.config, "auto_start_idle_minutes", "15")

        # aura detection:
        self.last_aura_found = None
        self.last_aura_screenshot_time = datetime.min
        self.last_inventory_screenshot_time = datetime.min
        
        # Start remote bot if enabled on startup
        try:
            if hasattr(self, "_remote_access_toggle"):
                self._remote_access_toggle()
        except Exception:
            pass

        # Keep this watcher alive even while the macro is stopped; otherwise
        # the setting could never trigger a first automatic start.
        self._start_idle_monitor()

    def _start_idle_monitor(self):
        """Start the Windows idle watcher used by Auto-Start after inactivity.

        The watcher is deliberately independent from detection_running: this
        option must be able to start the macro while the macro is stopped.
        """
        if getattr(self, "_idle_monitor_thread", None) and self._idle_monitor_thread.is_alive():
            return
        self._idle_monitor_running = True
        self._idle_autostart_latched = False
        self._idle_autostart_saw_running = False
        self._idle_autostart_last_start_ts = 0.0
        self._idle_monitor_thread = threading.Thread(
            target=self._idle_monitor_loop,
            name="AutoStartIdleMonitor",
            daemon=True,
        )
        self._idle_monitor_thread.start()

    def _stop_idle_monitor(self):
        self._idle_monitor_running = False

    @staticmethod
    def _system_idle_seconds():
        """Return Windows' global last-input duration, or None if unavailable."""
        if os.name != "nt":
            return None
        try:
            class LASTINPUTINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
            info = LASTINPUTINFO()
            info.cbSize = ctypes.sizeof(LASTINPUTINFO)
            if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
                return None
            # GetLastInputInfo uses a 32-bit tick counter, so unsigned
            # subtraction correctly handles its wraparound.
            elapsed_ms = (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
            return elapsed_ms / 1000.0
        except Exception:
            return None

    def _idle_monitor_loop(self):
        last_report = 0.0
        while getattr(self, "_idle_monitor_running", False):
            try:
                enabled = bool(self.config.get("auto_start_on_idle", False))
                idle_seconds = self._system_idle_seconds()
                try:
                    timeout_minutes = float(self.config.get("auto_start_idle_minutes", 15))
                except (TypeError, ValueError):
                    timeout_minutes = 15.0
                # Honor the configured value: the old 5-minute floor silently
                # overrode short timeouts like "2 minutes" and made the
                # feature look broken. Only guard against nonsense values.
                timeout_seconds = max(60.0, min(timeout_minutes * 60.0, 86400.0))

                if not enabled or idle_seconds is None:
                    self._idle_autostart_latched = False
                    time.sleep(2.0)
                    continue

                # Any new input rearms the feature, allowing a later idle
                # period to start the macro again after a manual stop.
                if idle_seconds < timeout_seconds:
                    self._idle_autostart_latched = False
                    self._idle_autostart_saw_running = False
                    time.sleep(2.0)
                    continue

                if getattr(self, "detection_running", False):
                    self._idle_autostart_saw_running = True
                    time.sleep(2.0)
                    continue

                if getattr(self, "_idle_autostart_latched", False):
                    # The macro was already started (or a start was attempted)
                    # during this idle period. If it stopped ON ITS OWN while
                    # the user is STILL away, allow one retry per idle window —
                    # but only if the previous run actually came up (a start
                    # that failed instantly must not loop error dialogs). Any
                    # user input resets the latch in the branch above.
                    saw_running = bool(getattr(self, "_idle_autostart_saw_running", False))
                    started_at = float(getattr(self, "_idle_autostart_last_start_ts", 0.0) or 0.0)
                    if saw_running and (time.time() - started_at) >= timeout_seconds:
                        self.append_log("[Auto-Start] Macro stopped on its own while the user is still idle — restarting.")
                        self._idle_autostart_latched = False
                        self._idle_autostart_saw_running = False
                    else:
                        time.sleep(2.0)
                        continue

                if not self.check_roblox_procs():
                    now = time.monotonic()
                    if now - last_report > 60:
                        self.append_log("[Auto-Start] Inactivity threshold reached, but Roblox is not running; macro was not started.")
                        last_report = now
                    self._idle_autostart_latched = True
                    time.sleep(2.0)
                    continue

                self._idle_autostart_latched = True
                self._idle_autostart_last_start_ts = time.time()
                self._idle_autostart_saw_running = False
                self.append_log(f"[Auto-Start] Starting macro after {timeout_minutes:g} minutes of user inactivity.")
                # Auto-start must run the SAFE cycle: force Idle Mode ON
                # before the main loop starts, so the auto-started session
                # is idle + anti-AFK only - never the user's full automation
                # setup (fishing, quests, Memory Match, ...).
                if not bool(self.config.get("enable_idle_mode", False)):
                    self.config["enable_idle_mode"] = True
                    try:
                        self.save_config()
                    except Exception:
                        pass
                    if hasattr(self, "on_stats_update") and callable(self.on_stats_update):
                        try:
                            self.on_stats_update()  # panel refresh: toggle shows ON
                        except Exception:
                            pass
                    self.append_log("[Auto-Start] Idle Mode enabled — the auto-started cycle runs idle + anti-AFK only.")
                self.start_detection()
            except Exception as e:
                try:
                    self.append_log(f"[Auto-Start] Idle monitor error: {e}")
                except Exception:
                    pass
            time.sleep(2.0)

    def is_fishing_mode_enabled(self):
        try:
            return bool(self.config.get("fishing_mode", False) and not self.config.get("enable_idle_mode", False))
        except Exception:
            return False


    def set_title_threadsafe(self, title_text):
        try:
            root = getattr(self, "root", None)
            if root is None:
                print(f"[title] {title_text}")
                return
            if threading.current_thread() is threading.main_thread():
                root.title(title_text)
            else:
                root.after(0, lambda: root.title(title_text))
        except Exception:
            pass

    def _on_exit_handler(self):
        try:
            self.detection_running = False
            if getattr(self, 'has_started_once', False):
                if self.start_time:
                    now = datetime.now()
                    elapsed = int((now - self.start_time).total_seconds())
                    self.saved_session += elapsed
                    self.start_time = None
                self.save_config()
        except Exception:
            pass
