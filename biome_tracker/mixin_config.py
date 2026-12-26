"""Config load/save/import logic. Handles merging defaults, legacy compat, etc."""

from .base_support import *
from .defaults import DEFAULT_CONFIG
from .panel_settings import commit_lock
from .config import (
    load_config as core_load_config,
    save_config as core_save_config,
    _default_biome_icon_overrides,
)

class ConfigMixin:
    def save_config(self):
        # A session checkpoint and a panel/Discord edit must use the same snapshot.
        with commit_lock:
            return self._save_runtime_snapshot()

    def _save_runtime_snapshot(self):
        try:
            config = core_load_config()
        except Exception:
            config = {}

        if not config or len(config) < 5:
            print("[ConfigSave] WARNING: Loaded config is empty or corrupt. Skipping save to protect user data.")
            return
        
        auto_buff_glitched = config.get("auto_buff_glitched", self.config.get("auto_buff_glitched", {}))
        session_time = self.get_total_session_time()
        if hasattr(self, "webhook_urls") and self.webhook_urls:
            webhook_save_val = self.webhook_urls
        else:
            webhook_save_val = self.config.get("webhook_url", "")
        macro_last_start_val = self.config.get("macro_last_start", "")
        if self.start_time:
            macro_last_start_val = self.start_time.isoformat()
        session_window_start_val = self.session_window_start.isoformat() if self.session_window_start else self.config.get(
            "session_window_start", "")
        config.update({
            # ── Core / Session ──
            "webhook_url": webhook_save_val,
            "webhook_rare_join_only_urls": self.config.get("webhook_rare_join_only_urls", []),
            "private_server_link": self.private_server_link_entry.get() if hasattr(self, "private_server_link_entry") else self.config.get("private_server_link", ""),
            "roblox_username": self.config.get("roblox_username", ""),
            "auto_reconnect": self.auto_reconnect_var.get(),
            "biome_notifier": {biome: self.variables[biome].get() for biome in self.biome_data} if self.variables else self.config.get("biome_notifier", {}),
            "biome_pings": self.config.get("biome_pings", {}),
            "biome_counts": self.biome_counts,
            "merchant_counts": getattr(self, "merchant_counts", self.config.get("merchant_counts", {"Jester": 0, "Mari": 0, "Rin": 0})),
            "custom_biome_overrides": self.config.get("custom_biome_overrides", {}),
            "session_time": session_time,
            "session_window_start": session_window_start_val,
            "macro_last_start": macro_last_start_val,
            "daily_event_claimed_date": self.config.get("daily_event_claimed_date", config.get("daily_event_claimed_date", "")),
            "selected_theme": self.root.style.theme.name if hasattr(self, "root") and self.root is not None and hasattr(self.root, "style") else self.config.get("selected_theme", DEFAULT_CONFIG["selected_theme"]),
            "update_notifications_disabled": self.config.get("update_notifications_disabled", False),
            # Tag of the release that is installed — a fix release can carry a
            # different tag than the macro version, so the update prompt uses
            # this instead of comparing versions.
            "last_applied_release": self.config.get("last_applied_release", ""),
            "auto_update_enabled": self.auto_update_enabled_var.get() if hasattr(self, "auto_update_enabled_var") else self.config.get("auto_update_enabled", True),
            "auto_update_biome_data": self.config.get("auto_update_biome_data", True),
            "auto_update_biome_aura_data": self.config.get("auto_update_biome_aura_data", True),
            "custom_auto_pop_buffs": self.config.get("custom_auto_pop_buffs", []),
            "auto_start_on_idle": self.auto_start_on_idle_var.get() if hasattr(self, "auto_start_on_idle_var") else self.config.get("auto_start_on_idle", False),
            "auto_start_idle_minutes": self.auto_start_idle_minutes_var.get() if hasattr(self, "auto_start_idle_minutes_var") else self.config.get("auto_start_idle_minutes", "15"),
            "anti_afk": self.anti_afk_var.get(),
            "enable_idle_mode": self.macro_idle_mode_var.get() if hasattr(self, "macro_idle_mode_var") else self.config.get("enable_idle_mode", False),
            "auto_roblox_fullscreen": self.auto_roblox_fullscreen_var.get() if hasattr(self, "auto_roblox_fullscreen_var") else self.config.get("auto_roblox_fullscreen", False),
            "enable_glitch_effect": self.enable_glitch_effect_var.get() if hasattr(self, "enable_glitch_effect_var") else self.config.get("enable_glitch_effect", False),
            "auto_chat_close": self.config.get("auto_chat_close", False),
            "azerty_mode": self.azerty_mode_var.get() if hasattr(self, "azerty_mode_var") else self.config.get("azerty_mode", False),
            "fishing_mode": self.config.get("fishing_mode", False),
            "fishing_on_spot": self.config.get("fishing_on_spot") is True,
            "fishing_use_merchant_ocr_every_x_fish": self.config.get("fishing_use_merchant_ocr_every_x_fish", False),
            "fishing_merchant_ocr_every_x_fish_amt": self.config.get("fishing_merchant_ocr_every_x_fish_amt", "30"),
            "fishing_ui_nav_close": self.fishing_ui_nav_close_var.get() if hasattr(self, "fishing_ui_nav_close_var") else self.config.get("fishing_ui_nav_close", False),

            # ── Item Use (BR / SC / MT) ──
            "biome_randomizer": self.br_var.get(),
            "br_duration": self.br_duration_var.get(),
            "strange_controller": self.sc_var.get(),
            "sc_duration": self.sc_duration_var.get(),
            "biome_selector": self.config.get("biome_selector", False),
            "bs_drive": self.config.get("bs_drive", ""),
            "bs_duration": self.config.get("bs_duration", "60"),
            "fishing_use_bs_every_x_fish": self.config.get("fishing_use_bs_every_x_fish", False),
            **{key: self.config.get(key, DEFAULT_CONFIG[key]) for key in (
                "bs_charge_region", "bs_drive_list_region", "bs_selected_region", "bs_confirm_region",
                "bs_confirm_charge_region", "bs_close_button", "bs_confirm_close_button", "bs_confirm_button")},
            "disabled_biomes_br_sc": self.config.get("disabled_biomes_br_sc", []),
            "merchant_teleporter": self.mt_var.get(),
            "mt_duration": self.mt_duration_var.get(),
            "merchant_ocr": self.config.get("merchant_ocr", False),
            "merchant_ocr_interval": self.config.get("merchant_ocr_interval", "60"),
            "auto_merchant_in_limbo": self.auto_merchant_in_limbo_var.get(),
            "merchant_extra_slot": self.merchant_extra_slot_var.get(),

            # ── Auto Pop / Glitched ──
            "auto_pop_glitched": self.auto_pop_glitched_var.get(),
            "auto_pop_dreamspace": self.auto_pop_dreamspace_var.get() if hasattr(self, "auto_pop_dreamspace_var") else self.config.get("auto_pop_dreamspace", False),
            "auto_pop_cyberspace": self.auto_pop_cyberspace_var.get() if hasattr(self, "auto_pop_cyberspace_var") else self.config.get("auto_pop_cyberspace", False),
            "auto_pop_biomes": self.config.get("auto_pop_biomes", {}),
            "cyberspace_only_warp": self.cyberspace_only_warp_var.get() if hasattr(self, "cyberspace_only_warp_var") else self.config.get("cyberspace_only_warp", False),
            "enable_buff_glitched": self.enable_buff_glitched_var.get() if hasattr(self, "enable_buff_glitched_var") else self.config.get("enable_buff_glitched", False),
            "glitched_menu_button": self.config.get("glitched_menu_button", DEFAULT_CONFIG["glitched_menu_button"]),
            "glitched_settings_button": self.config.get("glitched_settings_button", DEFAULT_CONFIG["glitched_settings_button"]),
            "glitched_buff_enable_button": self.config.get("glitched_buff_enable_button", DEFAULT_CONFIG["glitched_buff_enable_button"]),
            "auto_buff_glitched": {
                buff: (self.buff_vars[buff].get(), int(self.buff_amount_vars[buff].get()))
                for buff in self.buff_vars
            } if self.buff_vars else self.config.get("auto_buff_glitched", {}),
            "reset_on_rare": self.reset_on_rare_var.get() if hasattr(self, "reset_on_rare_var") else self.config.get("reset_on_rare", False),
            "teleport_back_to_limbo": self.teleport_back_to_limbo_var.get() if hasattr(self, "teleport_back_to_limbo_var") else self.config.get("teleport_back_to_limbo", False),

            # ── Merchant Calibration ──
            "Mari_Items": self.config.get("Mari_Items", {}),
            "Jester_Items": self.config.get("Jester_Items", {}),
            "Rin_Items": self.config.get("Rin_Items", {}),
            "ping_mari": self.ping_mari_var.get(),
            "mari_user_id": self.mari_user_id_var.get(),
            "ping_jester": self.ping_jester_var.get(),
            "jester_user_id": self.jester_user_id_var.get(),
            "ping_rin": self.ping_rin_var.get(),
            "rin_user_id": self.rin_user_id_var.get(),
            "merchant_open_button": self.config.get("merchant_open_button", [579, 906]),
            "merchant_leave_button": self.config.get("merchant_leave_button", [0, 0]),
            "jester_exchange_button": self.config.get("jester_exchange_button", DEFAULT_CONFIG["jester_exchange_button"]),
            "jester_exchange_count": self.config.get("jester_exchange_count", 0),
            "enable_jester_exchange": self.enable_jester_exchange_var.get() if hasattr(self, "enable_jester_exchange_var") else self.config.get("enable_jester_exchange", False),
            "jester_exchange_threshold": self.jester_exchange_threshold_var.get() if hasattr(self, "jester_exchange_threshold_var") else self.config.get("jester_exchange_threshold", "1"),
            "Jester_Exchange_Items": self.config.get("Jester_Exchange_Items", {}),
            "merchant_dialogue_box": self.config.get("merchant_dialogue_box", [1114, 796]),
            "purchase_amount_button": self.config.get("purchase_amount_button", [700, 584]),
            "purchase_button": self.config.get("purchase_button", [739, 635]),
            "autobuy_set_to_max_button": self.config.get("autobuy_set_to_max_button", DEFAULT_CONFIG["autobuy_set_to_max_button"]),
            "jester_exchange_set_to_max_button": self.config.get("jester_exchange_set_to_max_button", DEFAULT_CONFIG["jester_exchange_set_to_max_button"]),
            "first_item_merchant_slot_pos": self.config.get("first_item_merchant_slot_pos", [954, 696]),
            "second_item_merchant_slot_pos": self.config.get("second_item_merchant_slot_pos", [0, 0]),
            "merchant_name_ocr_pos": self.config.get("merchant_name_ocr_pos", [746, 680, 103, 32]),
            "item_name_ocr_pos": self.config.get("item_name_ocr_pos", DEFAULT_CONFIG["item_name_ocr_pos"]),
            "merchant_close_button": self.config.get("merchant_close_button", [1086, 342]),

            # ── Aura Detection ──
            "enable_aura_detection": self.enable_aura_detection_var.get(),
            "ping_minimum": self.ping_minimum_var.get(),
            "aura_user_id": self.aura_user_id_var.get(),
            "force_ping_auras": self.force_ping_auras_var.get() if hasattr(self, 'force_ping_auras_var') else self.config.get("force_ping_auras", ""),
            "no_ping_auras": self.config.get("no_ping_auras", ""),
            "no_report_auras": self.config.get("no_report_auras", ""),
            "aura_webhook_minimum_rarity": self.config.get("aura_webhook_minimum_rarity", "0"),
            "force_record_auras": self.force_record_auras_var.get() if hasattr(self, 'force_record_auras_var') else self.config.get("force_record_auras", ""),
            "enable_aura_record": self.enable_aura_record_var.get(),
            "aura_record_keybind": self.aura_record_keybind_var.get(),
            "aura_record_minimum": self.aura_record_minimum_var.get(),
            "aura_detection_screenshot": self.aura_screenshot_var.get(),
            "record_rare_biome": self.record_rarest_biome_var.get(),
            "rare_biome_record_keybind": self.rarest_biome_keybind_var.get(),
            "rare_biome_screenshot": self.rare_biome_screenshot_var.get() if hasattr(self, "rare_biome_screenshot_var") else self.config.get("rare_biome_screenshot", False),

            # ── Periodical Screenshots ──
            "periodical_aura_screenshot": self.periodical_aura_var.get() if hasattr(self, "periodical_aura_var") else self.config.get("periodical_aura_screenshot", False),
            "periodical_aura_interval": self.periodical_aura_interval_var.get() if hasattr(self, "periodical_aura_interval_var") else self.config.get("periodical_aura_interval", "5"),
            "periodical_inventory_screenshot": self.periodical_inventory_var.get() if hasattr(self, "periodical_inventory_var") else self.config.get("periodical_inventory_screenshot", False),
            "periodical_inventory_interval": self.periodical_inventory_interval_var.get() if hasattr(self, "periodical_inventory_interval_var") else self.config.get("periodical_inventory_interval", "5"),

            # ── Inventory Calibration ──
            "inventory_menu": self.config.get("inventory_menu", [36, 535]),
            "items_tab": self.config.get("items_tab", [1272, 329]),
            "search_bar": self.config.get("search_bar", [855, 358]),
            "first_item_inventory_slot_pos": self.config.get("first_item_inventory_slot_pos", [845, 460]),
            "amount_box": self.config.get("amount_box", [594, 570]),
            "use_button": self.config.get("use_button", [710, 573]),
            "inventory_close_button": self.config.get("inventory_close_button", [1418, 298]),
            "reconnect_start_button": self.config.get("reconnect_start_button", DEFAULT_CONFIG["reconnect_start_button"]),
            "inventory_click_delay": self.click_delay_var.get(),
            "first_item_slot_ocr_pos": self.config.get("first_item_slot_ocr_pos", [0, 0, 80, 80]),
            "enable_ocr_failsafe": self.enable_ocr_failsafe_var.get(),
            "aura_menu": self.config.get("aura_menu", [1200, 500]),
            "aura_search_bar": self.config.get("aura_search_bar", [834, 364]),
            "first_aura_slot_pos": self.config.get("first_aura_slot_pos", [0, 0]),
            "equip_aura_button": self.config.get("equip_aura_button", [0, 0]),

            # ── Float Aura ──
            "use_float_aura": self.config.get("use_float_aura", False),
            "float_aura_name": self.config.get("float_aura_name", ""),

            # ── Quest System ──
            "auto_claim_daily_quests": self.auto_claim_quests_var.get() if hasattr(self, "auto_claim_quests_var") else self.config.get("auto_claim_daily_quests", False),
            "auto_claim_interval": self.auto_claim_interval_var.get() if hasattr(self, "auto_claim_interval_var") else self.config.get("auto_claim_interval", "30"),
            "quest_menu": self.config.get("quest_menu", [0, 0]),
            "quest1_button": self.config.get("quest1_button", [0, 0]),
            "quest2_button": self.config.get("quest2_button", [0, 0]),
            "quest3_button": self.config.get("quest3_button", [0, 0]),
            "claim_quest_button": self.config.get("claim_quest_button", [0, 0]),
            "quest_reroll_button": self.config.get("quest_reroll_button", [0, 0]),

            # ── Pathing / Obby Paths ──
            "collections_button": self.config.get("collections_button", [30, 455]),
            "exit_collections_button": self.config.get("exit_collections_button", [375, 124]),
            "chat_hover_pos": self.config.get("chat_hover_pos", [272, 252]),
            "chat_tab_ocr_pos": self.config.get("chat_tab_ocr_pos", DEFAULT_CONFIG["chat_tab_ocr_pos"]),
            "chat_here_tab_pos": self.config.get("chat_here_tab_pos", DEFAULT_CONFIG["chat_here_tab_pos"]),
            "chat_close_button": self.config.get("chat_close_button", [174, 40]),
            "chat_box_ocr_pos": self.config.get("chat_box_ocr_pos", [14, 161, 587, 244]),
            "enable_obby_path": self.enable_obby_var.get() if hasattr(self, "enable_obby_var") else self.config.get("enable_obby_path", False),
            "obby_claim_interval": self.obby_claim_interval_var.get() if hasattr(self, "obby_claim_interval_var") else self.config.get("obby_claim_interval", "15"),
            "non_vip_movement_path": self.config.get("non_vip_movement_path", False),

            # ── Potion Crafting ──
            "potion_last_file": self.config.get("potion_last_file", ""),
            "enable_potion_crafting": self.enable_potion_crafting_var.get(),
            "enable_potion_switching": self.enable_potion_switching_var.get() if hasattr(self, "enable_potion_switching_var") else self.config.get("enable_potion_switching", False),
            "potion_switch_interval": self.potion_switch_interval_var.get() if hasattr(self, "potion_switch_interval_var") else self.config.get("potion_switch_interval", "60"),
            # Slot files: legacy UI keeps them in combobox vars (they were
            # never saved before), modern code reads potion_file_1/2/3. Save
            # from the vars when the legacy UI is up and mirror the legacy
            # potion_file2/3 spellings so old and new readers stay in sync.
            "potion_file_1": self.config.get("potion_file_1", ""),
            "potion_file_2": self.potion2_var.get() if hasattr(self, "potion2_var") else self.config.get("potion_file_2", ""),
            "potion_file_3": self.potion3_var.get() if hasattr(self, "potion3_var") else self.config.get("potion_file_3", ""),
            "potion_file2": self.potion2_var.get() if hasattr(self, "potion2_var") else self.config.get("potion_file_2", self.config.get("potion_file2", "")),
            "potion_file3": self.potion3_var.get() if hasattr(self, "potion3_var") else self.config.get("potion_file_3", self.config.get("potion_file3", "")),

            # ── Fishing Calibration ──
            "fishing_bar_region": self.config.get("fishing_bar_region", [757, 762, 405, 21]),
            "fishing_detect_pixel": self.config.get("fishing_detect_pixel", [1176, 836]),
            "fishing_click_position": self.config.get("fishing_click_position", [862, 843]),
            "fishing_midbar_sample_pos": self.config.get("fishing_midbar_sample_pos", [955, 767]),
            "fishing_close_button_pos": self.config.get("fishing_close_button_pos", [1113, 342]),
            "fishing_flarg_dialogue_box": self.config.get("fishing_flarg_dialogue_box", [1046, 782]),
            "fishing_shop_open_button": self.config.get("fishing_shop_open_button", [616, 938]),
            "fishing_shop_sell_tab": self.config.get("fishing_shop_sell_tab", [1285, 312]),
            "fishing_shop_close_button": self.config.get("fishing_shop_close_button", [1458, 269]),
            "fishing_shop_first_fish": self.config.get("fishing_shop_first_fish", [827, 404]),
            "fishing_shop_sell_all_button": self.config.get("fishing_shop_sell_all_button", [662, 799]),
            "fishing_confirm_sell_all_button": self.config.get("fishing_confirm_sell_all_button", [800, 619]),
            "fishing_failsafe_rejoin": self.config.get("fishing_failsafe_rejoin", False),
            "fishing_enable_selling": self.config.get("fishing_enable_selling", False),
            "fishing_reverse": self.config.get("fishing_reverse", False),
            "fishing_sell_after_x_fish": self.config.get("fishing_sell_after_x_fish", "30"),
            "fishing_sell_how_many_fish": self.config.get("fishing_sell_how_many_fish", "1"),
            "fishing_equip_aura_before_movement": self.config.get("fishing_equip_aura_before_movement", False),
            "fishing_movement_aura_name": self.config.get("fishing_movement_aura_name", ""),
            "fishing_use_merchant_every_x_fish": self.config.get("fishing_use_merchant_every_x_fish", False),
            "fishing_merchant_every_x_fish": self.config.get("fishing_merchant_every_x_fish", "30"),
            "fishing_use_br_sc_every_x_fish": self.config.get("fishing_use_br_sc_every_x_fish", False),
            "fishing_br_sc_every_x_fish": self.config.get("fishing_br_sc_every_x_fish", "30"),
            "fishing_actions_delay_ms": self.config.get("fishing_actions_delay_ms", "200"),
            "fishing_playback_multiplier": self.config.get("fishing_playback_multiplier", 1.0),
            
            # ── Remote Bot ──
            "remote_access_enabled": self.remote_access_var.get() if hasattr(self, "remote_access_var") else self.config.get("remote_access_enabled", False),
            "remote_bot_token": self.remote_bot_token_var.get() if hasattr(self, "remote_bot_token_var") else self.config.get("remote_bot_token", ""),
            "remote_allowed_user_id": self.remote_allowed_user_id_var.get() if hasattr(self, "remote_allowed_user_id_var") else self.config.get("remote_allowed_user_id", ""),
            
            # ── Eden ──
            "eden_detection": self.config.get("eden_detection", False),
            "ping_eden": self.config.get("ping_eden", False),
            "eden_user_id": self.config.get("eden_user_id", ""),
            "eden_check_interval": self.config.get("eden_check_interval", "2"),
            "eden_path_interval": self.config.get("eden_path_interval", "35"),
            "go_to_eden_spawn": self.config.get("go_to_eden_spawn", False),
            "auto_eden_contract": self.config.get("auto_eden_contract", False),
            "eden_contract_button": self.config.get("eden_contract_button", DEFAULT_CONFIG["eden_contract_button"]),
            "eden_contract_extra1_button": self.config.get("eden_contract_extra1_button", [0, 0]),
            "eden_contract_extra2_button": self.config.get("eden_contract_extra2_button", [0, 0]),
            "auto_roll_biome_enabled": self.config.get("auto_roll_biome_enabled", False),
            "auto_roll_biome_list": self.config.get("auto_roll_biome_list", []),
            "autoroll_status_region": self.config.get("autoroll_status_region", DEFAULT_CONFIG["autoroll_status_region"]),
            "autoroll_toggle_button": self.config.get("autoroll_toggle_button", DEFAULT_CONFIG["autoroll_toggle_button"]),
            "eden_contract_interval": self.config.get("eden_contract_interval", "2"),

            # ── Memory Match (Eon 1-2+; Summer 2026 active) ─────────
            "memory_match_enabled": self.config.get("memory_match_enabled", False),
            "memory_match_play_on_fishing": self.config.get("memory_match_play_on_fishing", True),
            "memory_match_cell_padding": self.config.get("memory_match_cell_padding", 4),
            "memory_match_grid_region": self.config.get("memory_match_grid_region", DEFAULT_CONFIG["memory_match_grid_region"]),
            "memory_match_start_button": self.config.get("memory_match_start_button", DEFAULT_CONFIG["memory_match_start_button"]),
            "memory_match_close_button": self.config.get("memory_match_close_button", DEFAULT_CONFIG["memory_match_close_button"]),
            "memory_match_start_close_button": self.config.get("memory_match_start_close_button", DEFAULT_CONFIG["memory_match_start_close_button"]),
            "memory_match_playback_multiplier": self.config.get("memory_match_playback_multiplier", 1.0),
            "memory_match_last_played": self.config.get("memory_match_last_played", ""),
            "memory_match_attempt_gap": self.config.get("memory_match_attempt_gap", 0.8),

            # ── Quest Board (passive self-sufficient quests) ─────────
            "quest_board_enabled": self.config.get("quest_board_enabled", False),
            "quest_board_check_interval_minutes": self.config.get("quest_board_check_interval_minutes", 15),
            "quest_board_play_with_fishing": self.config.get("quest_board_play_with_fishing", True),
            "quest_board_close_button": self.config.get("quest_board_close_button", [0, 0]),
            "quest_board_right_arrow": self.config.get("quest_board_right_arrow", [0, 0]),
            "quest_board_accept_button": self.config.get("quest_board_accept_button", [0, 0]),
            "quest_board_dismiss_button": self.config.get("quest_board_dismiss_button", [0, 0]),
            "quest_board_claim_button": self.config.get("quest_board_claim_button", [0, 0]),
            "quest_board_ocr_region": self.config.get("quest_board_ocr_region", [0, 0, 400, 60]),
            "quest_board_last_roll_rarity": self.config.get("quest_board_last_roll_rarity", 0),
            "quest_board_last_breakthrough_biome": self.config.get("quest_board_last_breakthrough_biome", ""),
            "quest_board_session_minutes": self.config.get("quest_board_session_minutes", 0.0),
        })

        if not config["auto_buff_glitched"]: config["auto_buff_glitched"] = auto_buff_glitched
        if core_save_config(config) is False:
            return False
        self.config.update(config)
        return True

    def load_config(self):
        try:
            from .config import load_config as core_load_config, save_config as core_save_config
            disk_config = core_load_config()
            default_config = {
                "Jester_Items": {
                    "Heavenly Potion": [ False, 1, False ],
                    "Lucky Potion": [ False, 1, False ],
                    "Merchant Tracker": [ False, 1, False ],
                    "Oblivion Potion": [ False, 1, False ],
                    "Potion of bound": [ False, 1, False ],
                    "Random Potion Sack": [ False, 1, False ],
                    "Rune Of Corruption": [ False, 1, False ],
                    "Rune Of Hell": [ False, 1, False ],
                    "Rune of Dust": [ False, 1, False ],
                    "Rune of Everything": [ False, 1, False ],
                    "Rune of Frost": [ False, 1, False ],
                    "Rune of Galaxy": [ False, 1, False ],
                    "Rune of Nothing": [ False, 1, False ],
                    "Rune of Rainstorm": [ False, 1, False ],
                    "Rune of Wind": [ False, 1, False ],
                    "Speed Potion": [ False, 1, False ],
                    "Stella's Candle": [ False, 1, False ],
                    "Strange Potion": [ False, 1, False ]
                },
                "Mari_Items": {
                    "Gear A": [ False, 1, False ],
                    "Gear B": [ False, 1, False ],
                    "Lucky Penny": [ False, 1, False ],
                    "Lucky Potion": [ False, 1, False ],
                    "Lucky Potion L": [ False, 1, False ],
                    "Lucky Potion XL": [ False, 1, False ],
                    "Mixed Potion": [ False, 1, False ],
                    "Speed Potion": [ False, 1, False ],
                    "Speed Potion L": [ False, 1, False ],
                    "Speed Potion XL": [ False, 1, False ],
                    "Void Coin": [ False, 1, False ]
                },
                "Rin_Items": {
                    "Day and Night Talisman": [ False, 1, False ],
                    "Moonstone Talisman": [ False, 1, False ],
                    "Overtime Talisman": [ False, 1, False ],
                    "Soul Collector's Talisman": [ False, 1, False ],
                    "Soul Master's Talisman": [ False, 1, False ],
                    "Sunstone Talisman": [ False, 1, False ]
                },
                "amount_box": [566, 577],
                "anti_afk": False,
                "aura_detection_screenshot": False,
                "aura_menu": [28, 401],
                "aura_search_bar": [809, 361],
                "aura_record_keybind": DEFAULT_CONFIG["aura_record_keybind"],
                "aura_record_minimum": DEFAULT_CONFIG["aura_record_minimum"],
                "aura_user_id": "",
                "force_ping_auras": "",
                "no_ping_auras": "",
                "no_report_auras": "",
                "aura_webhook_minimum_rarity": "0",
                "force_record_auras": "",
                "auto_buff_glitched": {
                    "Fortune Potion I": [ False, 1 ],
                    "Fortune Potion II": [ False, 1 ],
                    "Fortune Potion III": [ False, 1 ],
                    "Godlike Potion": [ False, 1 ],
                    "Haste Potion I": [ False, 1 ],
                    "Haste Potion II": [ False, 1 ],
                    "Haste Potion III": [ False, 1 ],
                    "Heavenly Potion": [ False, 1 ],
                    "Lucky Potion": [ False, 1 ],
                    "Oblivion Potion": [ False, 1 ],
                    "Potion of bound": [ False, 1 ],
                    "Speed Potion": [ False, 1 ],
                    "Stella's Candle": [ False, 1 ],
                    "Strange Potion I": [ False, 1 ],
                    "Strange Potion II": [ False, 1 ],
                    "Transcendent Potion": [ False, 1 ],
                    "Warp Potion": [ False, 1 ],
                    "Xyz Potion": [ False, 1 ]
                },
                "auto_claim_daily_quests": False,
                "collect_daily_event_checkin": False,
                "daily_event_check_button": [0, 0],
                "daily_event_close_button": [0, 0],
                "daily_event_popup_region": [0, 0, 0, 0],
                "daily_event_claimed_date": "",
                "auto_claim_interval": "30",
                "auto_merchant_in_limbo": False,
                "auto_obby_interval": "25",
                "auto_pop_cyberspace": False,
                "auto_pop_dreamspace": False,
                "auto_pop_glitched": False,
                "auto_pop_biomes": {},
                "biome_pings": {},
                "auto_reconnect": False,
                "biome_counts": {
                    "AURORA": 0, "CORRUPTION": 0, "CYBERSPACE": 0, "DREAMSPACE": 0,
                    "GLITCHED": 0, "HEAVEN": 0, "HELL": 0, "NORMAL": 0, "NULL": 0,
                    "RAINY": 0, "SAND STORM": 0, "SNOWY": 0, "STARFALL": 0, "WINDY": 0
                },
                "biome_notifier": {
                    "CORRUPTION": "Message", "CYBERSPACE": "Message", "DREAMSPACE": "Message",
                    "GLITCHED": "Message", "HELL": "Message", "NORMAL": "Message", "NULL": "Message",
                    "RAINY": "Message", "SAND STORM": "Message", "SNOWY": "Message",
                    "STARFALL": "Message", "WINDY": "Message", "HEAVEN": "Message",
                    "AURORA": "Message", "EGGLAND": "Message", "BLAZING SUN": "Message",
                    "PUMPKIN MOON": "Message", "GRAVEYARD": "Message", "BLOOD RAIN": "Message",
                    "SINGULARITY": "Message",
                    "THE HYPERSPACE REALM": "Message", "\u8d64\u3044\u6e80\u6708": "Message",
                    "THE NULL'S EXISTENCE": "Message", "THE CITADEL OF ORDERS": "Message"
                },
                "biome_randomizer": False,
                "br_duration": "36",
                "claim_quest_button": [618, 770],
                "collections_button": [35, 463],
                # Square "spawn icon" images for the biome ICONS (list + detail
                # header). The info-page PREVIEW (rectangular in-game view)
                # uses the separate `preview_url` field built in
                # load_biome_data from the Fandom snapshot.
                #
                # The icons ship with this repository (assets/biome_icons/) and
                # are served through the project's own CDN — see
                # biome_tracker/biome_icons.py for the map and the fallback
                # hosts. The admin-only Red Full Moon has no icon in the
                # repository yet, so it keeps the OysterDetector copy.
                "custom_biome_overrides": _default_biome_icon_overrides(),
                "cyberspace_only_warp": False,
                "update_notifications_disabled": False,
                "auto_update_enabled": False,
                "auto_update_biome_data": True,
                "auto_update_biome_aura_data": True,
                "auto_start_on_idle": False,
                "auto_start_idle_minutes": 15,
                "memory_match_enabled": False,
                "memory_match_play_on_fishing": True,
                "memory_match_cell_padding": 4,
                "memory_match_grid_region": DEFAULT_CONFIG["memory_match_grid_region"],
                "memory_match_start_button": DEFAULT_CONFIG["memory_match_start_button"],
                "memory_match_close_button": DEFAULT_CONFIG["memory_match_close_button"],
            "memory_match_start_close_button": DEFAULT_CONFIG["memory_match_start_close_button"],
                "memory_match_playback_multiplier": 1.0,
                "memory_match_last_played": "",
                "memory_match_attempt_gap": 0.8,
                "quest_board_enabled": False,
                "quest_board_check_interval_minutes": 15,
                "quest_board_play_with_fishing": True,
                "quest_board_close_button": [0, 0],
                "quest_board_right_arrow": [0, 0],
                "quest_board_accept_button": [0, 0],
                "quest_board_dismiss_button": [0, 0],
                "quest_board_claim_button": [0, 0],
                "quest_board_ocr_region": [0, 0, 400, 60],
                "quest_board_last_roll_rarity": 0,
                "quest_board_last_breakthrough_biome": "",
                "quest_board_session_minutes": 0.0,
                "enable_aura_detection": False,
                "enable_aura_record": False,
                "enable_auto_obby": False,
                "enable_buff_glitched": False,
                "enable_glitch_effect": False,
                "enable_ocr_failsafe": False,
                "enable_potion_crafting": False,
                "enable_potion_switching": False,
                # SIMPLE craft mode + occupancy defaults
                "potion_craft_mode": "recording",
                "potion_simple_name": "",
                "potion_occupancy": "full",
                "potion_auto_target_state": "on",
                "potion_add_wait": DEFAULT_CONFIG["potion_add_wait"],
                "potion_craft_wait": DEFAULT_CONFIG["potion_craft_wait"],
                "potion_partial_interval_min": "60",
                "potion_partial_duration_min": "10",
                "fishing_mode": False,
                "fishing_on_spot": False,
                "equip_aura_button": [623, 637],
                "exit_collections_button": [386, 126],
                "first_aura_slot_pos": [821, 437],
                "first_item_inventory_slot_pos": [846, 480],
                "first_item_merchant_slot_pos": [952, 719],
                "first_item_slot_ocr_pos": [805, 433, 87, 89],
                "fishing_bar_region": [757, 762, 405, 21],
                "fishing_detect_pixel": [1176, 836],
                "fishing_click_position": [862, 843],
                "fishing_midbar_sample_pos": [955, 767],
                "fishing_close_button_pos": [1113, 342],
                "fishing_flarg_dialogue_box": [1046, 782],
                "fishing_shop_open_button": [616, 938],
                "fishing_shop_sell_tab": [1285, 312],
                "fishing_shop_close_button": [1458, 269],
                "fishing_shop_first_fish": [827, 404],
                "fishing_shop_sell_all_button": [662, 799],
                "fishing_confirm_sell_all_button": [800, 619],
                "fishing_failsafe_rejoin": False,
                "fishing_enable_selling": False,
                "fishing_reverse": False,
                "fishing_sell_after_x_fish": "30",
                "fishing_sell_how_many_fish": "1",
                "fishing_equip_aura_before_movement": False,
                "fishing_movement_aura_name": "",
                "fishing_use_merchant_every_x_fish": False,
                "fishing_merchant_every_x_fish": "30",
                "fishing_use_br_sc_every_x_fish": False,
                "fishing_br_sc_every_x_fish": "30",
                "fishing_actions_delay_ms": "200",
                "fishing_playback_multiplier": 1.0,
                "float_aura_name": "",
                "glitched_buff_enable_button": DEFAULT_CONFIG["glitched_buff_enable_button"],
                "glitched_menu_button": DEFAULT_CONFIG["glitched_menu_button"],
                "glitched_settings_button": DEFAULT_CONFIG["glitched_settings_button"],
                "inventory_click_delay": "0",
                "inventory_close_button": [1413, 301],
                "inventory_menu": [32, 515],
                "item_name_ocr_pos": DEFAULT_CONFIG["item_name_ocr_pos"],
                "items_tab": [1272, 337],
                "jester_user_id": "",
                "jester_exchange_button": DEFAULT_CONFIG["jester_exchange_button"],
                "jester_exchange_count": 0,
                "enable_jester_exchange": False,
                "jester_exchange_threshold": "1",
                "Jester_Exchange_Items": {},
                "macro_last_start": "",
                "mari_user_id": "",
                "merchant_close_button_pos": [ 1811, 325 ],
                "merchant_counts": { "Jester": 0, "Mari": 0, "Rin": 0 },
                "merchant_dialogue_box": [768, 836],
                "merchant_extra_slot": "0",
                "merchant_name_ocr_pos": [730, 683, 276, 52],
                "merchant_open_button": [654, 946],
                "merchant_leave_button": [1266, 946],
                "merchant_teleporter": False,
                "mt_duration": "1",
                "periodical_aura_interval": "25",
                "periodical_aura_screenshot": False,
                "periodical_inventory_interval": "25",
                "periodical_inventory_screenshot": False,
                "ping_jester": False,
                "ping_mari": False,
                "ping_minimum": DEFAULT_CONFIG["ping_minimum"],
                "ping_rin": False,
                "potion_auto_button": [ 403, 781 ],
                "potion_auto_add_button": [426, 813],
                "potion_add_everything_button": [845, 689],
                "potion_craft_button": [1066, 686],
                "potion_auto_state_region": [368, 803, 129, 36],
                "potion_file_1": "",
                "potion_file_2": "",
                "potion_file_3": "",
                "potion_items_tab": [1507, 227],
                "potion_recipe_button": [200, 815],
                "potion_search_bar": [1448, 264],
                "potion_switch_interval": "180",
                "private_server_link": "",
                "roblox_username": "",
                "purchase_amount_button": [1044, 611],
                "purchase_button": [982, 666],
                "autobuy_set_to_max_button": DEFAULT_CONFIG["autobuy_set_to_max_button"],
                "jester_exchange_set_to_max_button": DEFAULT_CONFIG["jester_exchange_set_to_max_button"],
                "quest1_button": [1100, 524],
                "quest2_button": [1104, 595],
                "quest3_button": [1101, 677],
                "quest_menu": [38, 624],
                "quest_reroll_button": [623, 585],
                "rare_biome_record_keybind": "F8",
                "rare_biome_screenshot": True,
                "reconnect_start_button": list(DEFAULT_CONFIG["reconnect_start_button"]),
                "record_rare_biome": False,
                "remote_access_enabled": False,
                "remote_allowed_user_id": "",
                "remote_bot_token": "",
                "reset_on_rare": False,
                "rin_user_id": "",
                "sc_duration": "21",
                **{key: DEFAULT_CONFIG[key] for key in ("biome_selector", "bs_drive", "bs_duration", "fishing_use_bs_every_x_fish",
                    "bs_charge_region", "bs_drive_list_region", "bs_selected_region", "bs_confirm_region",
                    "bs_confirm_charge_region", "bs_close_button", "bs_confirm_close_button", "bs_confirm_button")},
                "search_bar": [828, 369],
                "selected_potion_file": "",
                "potion_simple_name": "",
                "selected_theme": DEFAULT_CONFIG["selected_theme"],
                "session_time": "",
                "session_window_start": "",
                "strange_controller": False,
                "disabled_biomes_br_sc": [],
                "teleport_back_to_limbo": False,
                "use_button": [687, 581],
                "use_float_aura": False,
                "enable_idle_mode": False,
                "auto_roblox_fullscreen": False,
                "rare_biome_confirmation_popup": False,
                "auto_chat_close": False,
                "enable_obby_path": False,
                "obby_claim_interval": "15",
                "merchant_close_button": [1809, 346],
                "webhook_url": [],
                "webhook_rare_join_only_urls": [],
                "non_vip_movement_path": False,
                "azerty_mode": False,
                "fishing_ui_nav_close": False,
                "eden_detection": False,
                "ping_eden": False,
                "eden_user_id": "",
                "eden_check_interval": "2",
                "eden_path_interval": "35",
                "go_to_eden_spawn": False,
                "auto_eden_contract": False,
                "eden_contract_button": DEFAULT_CONFIG["eden_contract_button"],
                "eden_contract_extra1_button": [0, 0],
                "eden_contract_extra2_button": [0, 0],
                "eden_contract_interval": "3",
                "auto_roll_biome_enabled": False,
                "auto_roll_biome_list": [],
                "autoroll_status_region": DEFAULT_CONFIG["autoroll_status_region"],
                "autoroll_toggle_button": DEFAULT_CONFIG["autoroll_toggle_button"],
            }

            if getattr(self, "biome_data", None):
                default_config["biome_pings"] = {biome: {"id": "", "type": "userid"} for biome in self.biome_data if biome != "NORMAL"}

            # The disk config takes precedence over these legacy fallbacks.
            calibration_defaults = {
                "collections_button": [35, 463],
                "exit_collections_button": [386, 126],
                "quest_menu": [38, 624],
                "quest1_button": [1100, 524],
                "quest2_button": [1104, 595],
                "quest3_button": [1101, 677],
                "claim_quest_button": [618, 770],
                "quest_reroll_button": [623, 585],
                "merchant_open_button": [654, 946],
                "merchant_leave_button": [1266, 946],
                "merchant_dialogue_box": [768, 836],
                "purchase_amount_button": [1044, 611],
                "purchase_button": [982, 666],
                "first_item_merchant_slot_pos": [952, 719],
                "merchant_close_button": [1809, 346],
                "merchant_name_ocr_pos": [730, 683, 276, 52],
                "item_name_ocr_pos": DEFAULT_CONFIG["item_name_ocr_pos"],
                "glitched_menu_button": DEFAULT_CONFIG["glitched_menu_button"],
                "glitched_settings_button": DEFAULT_CONFIG["glitched_settings_button"],
                "glitched_buff_enable_button": DEFAULT_CONFIG["glitched_buff_enable_button"],
                "aura_menu": [28, 401],
                "aura_search_bar": [809, 361],
                "first_aura_slot_pos": [821, 437],
                "equip_aura_button": [623, 637],
                "inventory_menu": [32, 515],
                "items_tab": [1272, 337],
                "search_bar": [828, 369],
                "first_item_inventory_slot_pos": [846, 480],
                "amount_box": [566, 577],
                "use_button": [687, 581],
                "inventory_close_button": [1413, 301],
                "reconnect_start_button": list(DEFAULT_CONFIG["reconnect_start_button"]),
                "first_item_slot_ocr_pos": [805, 433, 87, 89],
                "potion_items_tab": [1507, 227],
                "potion_search_bar": [1448, 264],
                "potion_first_potion_slot_pos": [1512, 332],
                "potion_recipe_button": [200, 815],
                "potion_auto_button": [424, 821],
                "potion_auto_add_button": [426, 813],
                # SIMPLE mode button calibrations + Auto-state region
                "potion_add_everything_button": [845, 689],
                "potion_craft_button": [1066, 686],
                "potion_auto_state_region": [368, 803, 129, 36],
                "fishing_bar_region": [757, 762, 405, 21],
                "fishing_detect_pixel": [1176, 836],
                "fishing_click_position": [862, 843],
                "fishing_midbar_sample_pos": [955, 767],
                "fishing_close_button_pos": [1113, 342],
                "fishing_flarg_dialogue_box": [1046, 782],
                "fishing_shop_open_button": [616, 938],
                "fishing_shop_sell_tab": [1285, 312],
                "fishing_shop_close_button": [1458, 269],
                "fishing_shop_first_fish": [827, 404],
                "fishing_shop_sell_all_button": [662, 799],
                "fishing_confirm_sell_all_button": [800, 619],
            }
            default_config.update(calibration_defaults)
             
            # If the disk_config is completely missing or completely empty (e.g. `{}`), write the fresh defaults to disk right now
            needs_save = False
            if not disk_config:
                needs_save = True

            # Merge disk_config into default_config (1 level deep overwrite is fine for our usage here, but we will preserve nested dicts like biome_counts)
            for k, v in disk_config.items():
                if isinstance(v, dict) and k in default_config and isinstance(default_config[k], dict):
                    default_config[k].update(v)
                else:
                    default_config[k] = v
            
            # Optional backwards-compatibility hook for very old biome counts or webhook logic
            raw_webhook = default_config.get("webhook_url", [])
            if isinstance(raw_webhook, str):
                default_config["webhook_url"] = [raw_webhook] if raw_webhook else []

            deprecated_keys = ()
            for key in deprecated_keys:
                if key in default_config:
                    default_config.pop(key, None)
                    needs_save = True

            # Legacy merchant key compatibility
            if "merchant_close_button" not in disk_config:
                legacy_close = default_config.get("merchant_close_button_pos")
                if isinstance(legacy_close, list) and len(legacy_close) >= 2:
                    try:
                        default_config["merchant_close_button"] = [int(legacy_close[0]), int(legacy_close[1])]
                    except Exception:
                        pass

            if "potion_auto_add_button" not in disk_config:
                legacy_auto_add = default_config.get("potion_auto_button")
                if isinstance(legacy_auto_add, list) and len(legacy_auto_add) >= 2:
                    try:
                        default_config["potion_auto_add_button"] = [int(legacy_auto_add[0]), int(legacy_auto_add[1])]
                        needs_save = True
                    except Exception:
                        pass

            # Update self.config IN-PLACE for ConfigVars to keep their ref
            if not hasattr(self, "config"): self.config = {}
            self.config.clear()
            self.config.update(default_config)
            
            if needs_save: core_save_config(self.config)
            return self.config
            
        except Exception as e:
            try:
                self.error_logging(e, "Error at loading config")
            except Exception:
                pass
            return {"biome_counts": {}, "session_time": "0:00:00"}

    def import_config(self):
        try:
            file_path = filedialog.askopenfilename(
                defaultextension=".json",
                filetypes=[("JSON files", "*.json")],
                title="Select CONFIG.JSON please!"
            )

            if not file_path: return
            with open(file_path, "r") as file:
                config = json.load(file)
            # Merge over defaults so configs saved by older versions still
            # get every key added later (missing keys take default values).
            try:
                from .defaults import get_default_config
                merged = dict(get_default_config())
            except Exception:
                merged = {}
            if not isinstance(config, dict):
                raise ValueError("This file has no EndSol settings.")
            merged.update(config)
            # Old desktop imports follow the same rule as the panel: only local settings choose recipients.
            for key in ("remote_access_enabled", "remote_bot_token", "remote_allowed_user_id",
                        "webhook_url", "webhook_urls", "webhook_rare_join_only_urls", "webhook_disabled_urls",
                        "multi_instance_webhook_url", "user_id", "biome_pings", "aura_user_id",
                        "eden_user_id", "mari_user_id", "jester_user_id", "rin_user_id",
                        "custom_theme_data", "selected_theme"):
                merged[key] = self.config.get(key, DEFAULT_CONFIG.get(key, ""))
            config = merged
            self.config.update(config)
            for key in self.config.keys() - config.keys():
                del self.config[key]

            raw = config.get("webhook_url", "")
            if isinstance(raw, list):
                self.webhook_urls = [u for u in raw if u]
                entry_val = raw[0] if len(raw) == 1 else f"{len(raw)} webhooks configured"
            else:
                self.webhook_urls = [raw] if raw else []
                entry_val = raw
            if hasattr(self, "webhook_display_label"):
                self.webhook_display_label.config(text=entry_val)

            self.private_server_link_entry.delete(0, 'end')
            self.private_server_link_entry.insert(0, config.get("private_server_link", ""))

            # misc
            self.auto_pop_glitched_var.set(config.get("auto_pop_glitched", False))
            if hasattr(self, "reset_on_rare_var"): self.reset_on_rare_var.set(config.get("reset_on_rare", False))
            if hasattr(self, "teleport_back_to_limbo_var"): self.teleport_back_to_limbo_var.set(config.get("teleport_back_to_limbo", False))
            self.record_rarest_biome_var.set(config.get("record_rare_biome", False))
            self.rarest_biome_keybind_var.set(config.get("rare_biome_record_keybind", "shift + F8"))
            self.br_var.set(config.get("biome_randomizer", False))
            self.br_duration_var.set(config.get("br_duration", "30"))
            self.sc_var.set(config.get("strange_controller", False))
            self.sc_duration_var.set(config.get("sc_duration", "15"))
            self.mt_var.set(config.get("merchant_teleporter", False))
            self.mt_duration_var.set(config.get("mt_duration", "1"))
            if hasattr(self, "auto_merchant_in_limbo_var"):
                self.auto_merchant_in_limbo_var.set(config.get("auto_merchant_in_limbo", False))
            self.auto_reconnect_var.set(config.get("auto_reconnect", False))
            self.anti_afk_var.set(config.get("anti_afk", True))
            if hasattr(self, "rare_biome_screenshot_var"): self.rare_biome_screenshot_var.set(config.get("rare_biome_screenshot", False))
            if hasattr(self, "auto_roblox_fullscreen_var"): self.auto_roblox_fullscreen_var.set(config.get("auto_roblox_fullscreen", False))
            if hasattr(self, "auto_update_enabled_var"): self.auto_update_enabled_var.set(config.get("auto_update_enabled", True))
            self.config["auto_update_biome_data"] = config.get("auto_update_biome_data", True)
            self.config["auto_update_biome_aura_data"] = config.get("auto_update_biome_aura_data", True)
            if hasattr(self, "auto_start_on_idle_var"): self.auto_start_on_idle_var.set(config.get("auto_start_on_idle", False))
            if hasattr(self, "auto_start_idle_minutes_var"): self.auto_start_idle_minutes_var.set(config.get("auto_start_idle_minutes", "15"))
            if hasattr(self, "enable_glitch_effect_var"): self.enable_glitch_effect_var.set(config.get("enable_glitch_effect", False))
            self.click_delay_var.set(config.get("inventory_click_delay", "0"))
            auto_buff_glitched = config.get("auto_buff_glitched", {})
            for buff, (enabled, amount) in auto_buff_glitched.items():
                if buff in self.buff_vars:
                    self.buff_vars[buff].set(enabled)
                    self.buff_amount_vars[buff].set(amount)
            # aura
            self.enable_aura_detection_var.set(config.get("enable_aura_detection", False))
            self.aura_user_id_var.set(config.get("aura_user_id", ""))
            self.ping_minimum_var.set(config.get("ping_minimum", "100000"))
            if hasattr(self, "force_ping_auras_var"): self.force_ping_auras_var.set(config.get("force_ping_auras", ""))
            if hasattr(self, "force_record_auras_var"): self.force_record_auras_var.set(config.get("force_record_auras", ""))
            self.enable_aura_record_var.set(config.get("enable_aura_record", False))
            self.aura_record_keybind_var.set(config.get("aura_record_keybind", "shift + F8"))
            if hasattr(self, "aura_record_minimum_var"): self.aura_record_minimum_var.set(config.get("aura_record_minimum", DEFAULT_CONFIG["aura_record_minimum"]))
            if hasattr(self, "periodical_aura_var"): self.periodical_aura_var.set(config.get("periodical_aura_screenshot", False))
            if hasattr(self, "aura_screenshot_var"): self.aura_screenshot_var.set(config.get("aura_detection_screenshot", False))
            if hasattr(self, "periodical_aura_interval_var"): self.periodical_aura_interval_var.set(str(config.get("periodical_aura_interval", "5")))
            if hasattr(self, "periodical_inventory_var"): self.periodical_inventory_var.set(config.get("periodical_inventory_screenshot", False))
            if hasattr(self, "periodical_inventory_interval_var"): self.periodical_inventory_interval_var.set(str(config.get("periodical_inventory_interval", "5")))
            if hasattr(self, "auto_claim_quests_var"): self.auto_claim_quests_var.set(config.get("auto_claim_daily_quests", False))
            if hasattr(self, "auto_claim_interval_var"): self.auto_claim_interval_var.set(str(config.get("auto_claim_interval", "30")))
            if hasattr(self, "macro_idle_mode_var"): self.macro_idle_mode_var.set(config.get("enable_idle_mode", False))
            if hasattr(self, "enable_obby_var"): self.enable_obby_var.set(config.get("enable_obby_path", False))
            if hasattr(self, "obby_claim_interval_var"): self.obby_claim_interval_var.set(str(config.get("obby_claim_interval", "15")))
            if hasattr(self, "auto_pop_dreamspace_var"): self.auto_pop_dreamspace_var.set(config.get("auto_pop_dreamspace", False))
            if hasattr(self, "auto_pop_cyberspace_var"): self.auto_pop_cyberspace_var.set(config.get("auto_pop_cyberspace", False))
            if hasattr(self, "cyberspace_only_warp_var"): self.cyberspace_only_warp_var.set(config.get("cyberspace_only_warp", False))
            if hasattr(self, "enable_buff_glitched_var"): self.enable_buff_glitched_var.set(config.get("enable_buff_glitched", False))
            if hasattr(self, "enable_potion_crafting_var"): self.enable_potion_crafting_var.set(config.get("enable_potion_crafting", False))
            if hasattr(self, "enable_ocr_failsafe_var"): self.enable_ocr_failsafe_var.set(config.get("enable_ocr_failsafe", False))
            if hasattr(self, "fishing_mode_var"): self.fishing_mode_var.set(config.get("fishing_mode", False))
            # merchant
            self.merchant_extra_slot_var.set(config.get("merchant_extra_slot", "0"))
            self.ping_mari_var.set(config.get("ping_mari", False))
            self.mari_user_id_var.set(config.get("mari_user_id", ""))
            self.ping_jester_var.set(config.get("ping_jester", False))
            self.jester_user_id_var.set(config.get("jester_user_id", ""))
            if hasattr(self, "ping_rin_var"): self.ping_rin_var.set(config.get("ping_rin", False))
            if hasattr(self, "rin_user_id_var"): self.rin_user_id_var.set(config.get("rin_user_id", ""))
            try:
                if "potion_last_file" in config:
                    if hasattr(self, "potion_file_var"):
                        self.potion_file_var.set(config.get("potion_last_file", ""))
                try:
                    self._refresh_potion_files("crafting_files_do_not_open")
                except Exception:
                    pass
            except Exception:
                pass
            # NOTE: these must run in the NORMAL path (they used to sit inside
            # the except-block above and were applied only when the try failed).
            # Modern configs store potion_file_2/3, legacy ones potion_file2/3 —
            # accept both so the craft-switcher sees the imported values.
            if "potion_file_2" in config or "potion_file2" in config:
                if hasattr(self, "potion2_var"):
                    self.potion2_var.set(config.get("potion_file_2", config.get("potion_file2", "")))
            if "potion_file_3" in config or "potion_file3" in config:
                if hasattr(self, "potion3_var"):
                    self.potion3_var.set(config.get("potion_file_3", config.get("potion_file3", "")))
            if "enable_potion_switching" in config:
                if hasattr(self, "enable_potion_switching_var"): self.enable_potion_switching_var.set(config.get("enable_potion_switching", False))
            if "potion_switch_interval" in config:
                if hasattr(self, "potion_switch_interval_var"): self.potion_switch_interval_var.set(str(config.get("potion_switch_interval", "60")))
            # biome count
            self.biome_counts = config.get("biome_counts", {biome: 0 for biome in self.biome_data})
            for biome, count in self.biome_counts.items():
                if biome in self.stats_labels:
                    self.stats_labels[biome].config(text=f"{biome}: {count}")

            total_biomes = sum(self.biome_counts.values())
            self.total_biomes_label.config(text=f"Total Biomes Found: {total_biomes}")

            session_time = config.get("session_time")
            self.session_label.config(text=f"Running Session: {session_time}")
            self.save_config()
            messagebox.askokcancel("Ok imported!!", "Your selected config.json imported and saved successfully!")
        except Exception as e:
            self.error_logging(e, "Error at importing config.json")
