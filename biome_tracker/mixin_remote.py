from io import BytesIO
from pathlib import Path
import os
import subprocess
import re
import sys
import threading
import time

from .field_input import replace_field_text
from .defaults import DEFAULT_CONFIG
from .diagnostics import read_session_tail, redact_log

from .base_support import *

REMOTE_LOG_DEFAULT_LINES = 30
SHUTDOWN_GRACE_SECONDS = 20
DAILY_QUEST_SELECT_DELAY = 2.5
DAILY_QUEST_REROLL_DELAY = 2.5

class RemoteMixin:
    # Live state for the panel: True while the Discord gateway is connected.
    _remote_bot_running = False

    # name -> (config key, what it does), for the /toggle command
    REMOTE_TOGGLE_FEATURES = {
        "fishing": ("fishing_mode", "Fishing mode - the macro fishes instead of the normal features"),
        "idle": ("enable_idle_mode", "Idle mode - pause scheduled game actions"),
        "potion": ("enable_potion_crafting", "Potion crafting - crafts potions on a schedule"),
        "reconnect": ("auto_reconnect", "Auto reconnect - rejoins the server after a disconnect"),
        "scheduled_rejoin": ("scheduled_rejoin_enabled", "Scheduled rejoin - use the interval or daily time set in the panel"),
        "aura": ("enable_aura_detection", "Aura alerts - send rolls that match your settings"),
        "record": ("enable_aura_record", "Aura recording - press the configured clip shortcut"),
        "obby": ("enable_obby_path", "Obby path - plays the obby route"),
        "autopop_glitched": ("auto_pop_glitched", "Auto-pop the buffs in Glitched"),
        "autopop_cyberspace": ("auto_pop_cyberspace", "Auto-pop the buffs in Cyberspace"),
        "autopop_dreamspace": ("auto_pop_dreamspace", "Auto-pop the buffs in Dreamspace"),
        "buff_glitched": ("enable_buff_glitched", "Use the luck buffs in Glitched"),
        "roll": ("auto_roll_biome_enabled", "Pause Auto-Roll in the selected biomes"),
        "failsafe": ("enable_ocr_failsafe", "OCR failsafe - recovers when the game gets stuck"),
        "idle_start": ("auto_start_on_idle", "Auto start - starts the macro after a long idle"),
        "fishing_rejoin": ("fishing_failsafe_rejoin", "Fishing failsafe - rejoins after two missed routes"),
        "nonvip": ("non_vip_movement_path", "Non-VIP walking speed - slows the recorded paths down"),
        "quest_board": ("quest_board_enabled", "Quest Board - check the board and process quests"),
        "memory_match": ("memory_match_enabled", "Memory Match - play the minigame when ready"),
        "daily_checkin": ("collect_daily_event_checkin", "Daily Check-In - collect the daily reward"),
        "jake": ("enable_jake_craft", "Auto Jake Craft - run the configured workshop routine"),
        "low_graphics": ("min_graphics_on_reconnect", "Minimum graphics after reconnect"),
        "merchant_teleporter": ("merchant_teleporter", "Use the Merchant Teleporter and buy the selected items"),
        "merchant_chat": ("merchant_ocr", "Check chat for merchants without buying"),
        "jester_exchange": ("enable_jester_exchange", "Exchange the selected items after shopping at Jester"),
        "fish_sell": ("fishing_enable_selling", "Sell fish at the configured catch count"),
        "fish_teleporter": ("fishing_use_merchant_every_x_fish", "Visit a merchant between catches instead of checking chat"),
        "fish_merchant_chat": ("fishing_use_merchant_ocr_every_x_fish", "Check chat between catches instead of visiting a merchant"),
        "fish_br_sc": ("fishing_use_br_sc_every_x_fish", "Use BR/SC between catches"),
        "eden": ("eden_detection", "Check chat for Eden"),
        "eden_contract": ("auto_eden_contract", "Use the configured Eden contract"),
        "daily_claim": ("auto_claim_daily_quests", "Claim daily quest rewards"),
        "scheduled_app_restart": ("scheduled_app_restart_enabled", "Restart EndSol on schedule without closing Roblox"),
    }
    REMOTE_POP_BIOMES = {
        "autopop_glitched": "GLITCHED", "autopop_cyberspace": "CYBERSPACE", "autopop_dreamspace": "DREAMSPACE",
    }

    # command name -> (config key, panel label, minimum, maximum, decimal places)
    REMOTE_SETTINGS = {
        "jake_interval": ("jake_craft_interval_min", "Jake craft interval (minutes)", 1, 1440, 0),
        "idle_timeout": ("auto_start_idle_minutes", "Idle timeout (minutes)", 1, 1440, 0),
        "fishing_speed": ("fishing_playback_multiplier", "Fishing path multiplier", 1, 2, 2),
        "rejoin_interval": ("scheduled_rejoin_minutes", "Scheduled rejoin interval (minutes)", 30, 720, 0),
        "app_restart_hours": ("scheduled_app_restart_hours", "Time between EndSol restarts (hours)", 1, 168, 0),
        "fish_sell_after": ("fishing_sell_after_x_fish", "Catches before selling", 1, 100000, 0),
        "fish_sell_count": ("fishing_sell_how_many_fish", "Fish selections per sale visit", 1, 100000, 0),
        "fish_teleporter_every": ("fishing_merchant_every_x_fish", "Catches between merchant visits", 1, 100000, 0),
        "fish_chat_every": ("fishing_merchant_ocr_every_x_fish_amt", "Catches between merchant chat checks", 1, 100000, 0),
        "fish_br_sc_every": ("fishing_br_sc_every_x_fish", "Catches between BR/SC uses", 1, 100000, 0),
    }

    def remote_settings_help(self) -> str:
        lines = []
        for name, (key, label, low, high, _) in self.REMOTE_SETTINGS.items():
            value = self.config.get(key, DEFAULT_CONFIG[key])
            lines.append(f"`{name}`: {value} ({low}–{high}) — {label}")
        return "\n".join(lines)

    def remote_setting_value(self, name, value=None):
        """Return a known setting and a value safe to write, or raise ValueError."""
        name = str(name or "").strip().lower()
        field = self.REMOTE_SETTINGS.get(name)
        if field is None:
            raise ValueError("Unknown setting. Run /set to list supported names.")
        key, label, low, high, digits = field
        if value is None:
            return key, self.config.get(key, DEFAULT_CONFIG[key])
        raw = str(value).strip()
        pattern = r"[0-9]{1,4}(?:\.[0-9]{1,2})?" if digits else rf"[0-9]{{1,{max(4, len(str(high)))}}}"
        if len(raw) > 8 or not re.fullmatch(pattern, raw):
            raise ValueError(f"{label} must be a {'number (up to two decimals)' if digits else 'whole number'} from {low} to {high}.")
        amount = float(raw) if digits else int(raw)
        if not low <= amount <= high:
            raise ValueError(f"{label} must be from {low} to {high}.")
        if key.startswith("fishing_") and isinstance(DEFAULT_CONFIG.get(key), str):
            amount = str(amount)
        return key, amount

    def _save_remote_changes(self, changes):
        hook = getattr(self, "on_remote_save_config", None)
        if callable(hook):
            result = hook(changes)
            if result is False or isinstance(result, dict) and result.get("success") is False:
                raise RuntimeError("The settings could not be saved.")
        else:
            from .config import save_config as core_save_config
            if core_save_config(changes) is False:
                raise OSError("Could not write EndSol settings.")
            self.config.update(changes)

    def remote_set_value(self, name, value):
        try:
            key, amount = self.remote_setting_value(name, value)
        except ValueError as exc:
            return False, str(exc)
        try:
            self._save_remote_changes({key: amount})
        except Exception as exc:
            self.error_logging(exc, "Could not save a remote setting.")
            return False, "Could not save the setting."
        if key == "scheduled_rejoin_minutes":
            if self.config.get("scheduled_rejoin_mode") == "daily":
                return True, f"Saved {amount} min. Daily time is still selected in the panel."
            if not self.config.get("scheduled_rejoin_enabled"):
                return True, f"Saved {amount} min. Use /toggle scheduled_rejoin on to start."
        return True, f"{name} is now {amount}."

    def remote_feature_list(self) -> list[tuple[str, str, bool]]:
        """(name, description, current state) of every switchable feature."""
        out = []
        for name, (key, desc) in self.REMOTE_TOGGLE_FEATURES.items():
            try:
                biome = self.REMOTE_POP_BIOMES.get(name)
                state = (self._get_auto_pop_biome_entry(biome).get("enabled", False)
                         if biome else bool(self.config.get(key, False)))
            except Exception:
                state = False
            out.append((name, desc, state))
        return out

    def remote_feature_help(self) -> str:
        """A readable list of the switchable features for Discord."""
        lines = []
        for name, desc, state in self.remote_feature_list():
            mark = "ON " if state else "off"
            lines.append(f"{mark}  {name:<18} {desc}")
        return "\n".join(lines) or "No switchable features."

    def remote_feature_chunks(self, limit: int = 1000) -> list[str]:
        """The feature list cut into embed-sized pieces.

        Discord allows 1024 characters per embed field and the whole list is
        longer than that, so it goes out in pieces.
        """
        out: list[str] = []
        cur = ""
        for line in self.remote_feature_help().splitlines():
            if cur and len(cur) + len(line) + 1 > limit:
                out.append(cur)
                cur = ""
            cur += line + "\n"
        if cur.strip():
            out.append(cur.rstrip("\n"))
        return out

    def remote_set_feature(self, name, state):
        """Switch a feature. state=None flips it, True/False set it."""
        wanted = str(name or "").strip().lower()
        entry = self.REMOTE_TOGGLE_FEATURES.get(wanted)
        if not entry:
            known = ", ".join(sorted(self.REMOTE_TOGGLE_FEATURES))
            return False, f"Unknown feature '{name}'.\nKnown features: {known}"
        key = entry[0]
        biome = self.REMOTE_POP_BIOMES.get(wanted)
        entry = self._get_auto_pop_biome_entry(biome) if biome else {}
        current = bool(entry.get("enabled", False) if biome else self.config.get(key, False))
        new = (not current) if state is None else bool(state)
        if key == "fishing_failsafe_rejoin" and new and not self.config.get("auto_reconnect"):
            return False, "Enable Auto Reconnect before enabling Fishing Failsafe."
        changes = {key: new}
        if new and wanted in ("merchant_chat", "merchant_teleporter"):
            other = "merchant_chat" if wanted == "merchant_teleporter" else "merchant_teleporter"
            other_key = self.REMOTE_TOGGLE_FEATURES[other][0]
            if self.config.get(other_key):
                return False, f"Turn off {other} first with /toggle."
            changes[other_key] = False
        if new and wanted in ("fish_teleporter", "fish_merchant_chat"):
            other = "fish_teleporter" if wanted == "fish_merchant_chat" else "fish_merchant_chat"
            changes[self.REMOTE_TOGGLE_FEATURES[other][0]] = False
        if biome:
            settings = self.config.get("auto_pop_biomes")
            settings = dict(settings) if isinstance(settings, dict) else {}
            settings[biome] = {**entry, "enabled": new}
            changes = {"auto_pop_biomes": settings}
        try:
            patch_save = getattr(self, "on_remote_save_patch", None)
            if biome and callable(patch_save):
                result = patch_save({"auto_pop_biomes": {biome: {"enabled": new}}})
                if result is False or isinstance(result, dict) and result.get("success") is False:
                    raise RuntimeError("The settings could not be saved.")
            else:
                self._save_remote_changes(changes)
        except Exception as exc:
            self.error_logging(exc, "Could not save a remote feature switch.")
            return False, f"Could not update {wanted}."
        return True, f"{wanted} is now {'ON' if new else 'OFF'}"

    def remote_log_tail(self, count=REMOTE_LOG_DEFAULT_LINES):
        from .config import APPDATA_BASE

        count = max(1, min(80, int(count)))
        try:
            return read_session_tail(Path(APPDATA_BASE) / "logs" / "macro_logs.txt", count, max_lines=80)
        except OSError:
            log = list(getattr(self, "logs", None) or [])
            return [redact_log(line) for line in log[-count:]]

    def remote_daily_stats(self):
        """The counters the macro collects during the day."""
        try:
            payload = self._daily_load()
            day_key = self._daily_day_key()
            entry = (payload.get("days") or {}).get(day_key)
            if not isinstance(entry, dict):
                return {}
            out = {}
            for key, value in entry.items():
                if isinstance(value, (dict, list)):
                    continue
                if key == "playtime_seconds":
                    try:
                        out["Playtime"] = str(timedelta(seconds=int(value or 0)))
                    except Exception:
                        out["Playtime"] = str(value)
                    continue
                out[str(key).replace("_", " ").title()] = value
            from .mixin_extras import detection_rows
            for key, title in (("biomes", "By biome"), ("merchants", "By merchant")):
                rows, _ = detection_rows([entry], key)
                if rows:
                    out[title] = " · ".join(rows)
            return out
        except Exception:
            return {}

    _remote_lifecycle_lock = threading.RLock()

    def _remote_owner(self):
        owner = str(self.config.get("remote_allowed_user_id") or "").strip()
        return owner if re.fullmatch(r"[1-9][0-9]{0,19}", owner) else ""

    def _remote_connected_session(self, owner, token, stop_event):
        return bool(
            owner and not getattr(self, "_spot_fishing_active", False)
            and self.config.get("remote_access_enabled") is True
            and self._remote_owner() == owner and self.remote_worker_running
            and self._remote_stop_event is stop_event and not stop_event.is_set()
            and self.remote_bot_token_var.get().strip() == token
        )

    # One-shot commands that don't need the detection loop or its scheduler.
    _REMOTE_WHILE_STOPPED = frozenset({
        "screenshot", "screenshot:all", "screenshot:inventory", "screenshot:aura", "screenshot:daily", "equip_aura", "use",
    })
    _REMOTE_CAPTURE_ONLY = frozenset({"screenshot", "screenshot:all"})

    def _remote_stopped_blocker(self):
        if self.detection_running or self._remote_waiting() or getattr(self, "_join_pending", False):
            return "Stop the macro and wait for Roblox recovery to finish first."
        if (getattr(self, "_panel_start_ticket", None) is not None
                or getattr(self, "_remote_restart_pending", None) is not None
                or getattr(self, "_spot_fishing_active", False)
                or getattr(self, "_spot_fishing_closing", False)
                or getattr(self, "_is_recording", False)):
            return "EndSol is starting, recording, or closing. Try again when it is idle."
        pending = getattr(self, "_status_stop_pending", None)
        fishing_done = getattr(self, "on_remote_idle_ready", None)
        if ((pending is not None and not pending.is_set())
                or (callable(fishing_done) and not fishing_done())):
            return "Wait for the previous cycle to finish stopping."
        busy = getattr(self, "_macro_busy_reason", None)
        reason = busy() if callable(busy) else ""
        return f"Wait for {reason} to finish." if reason else ""

    def _run_remote_when_stopped(self, name, action, authorized):
        if sys.platform != "win32" or name not in self._REMOTE_WHILE_STOPPED:
            return False, "Start the macro first to use this command."
        ticket = threading.Event()
        with self.lock:
            if not authorized():
                return False, "The remote session changed."
            if getattr(self, "_remote_idle_ticket", None) is not None or getattr(self, "_remote_app_restart_ticket", None) is not None:
                return False, "Another Remote action is already running."
            reason = self._remote_stopped_blocker()
            if reason:
                return False, reason
            generation = getattr(self, "_detection_gen", None)
            self._remote_idle_ticket = ticket

        def still_active():
            return (not ticket.is_set() and authorized() and not self.detection_running
                    and not self._remote_waiting() and not getattr(self, "_join_pending", False)
                    and not getattr(self, "_is_recording", False)
                    and not getattr(self, "_spot_fishing_closing", False)
                    and not getattr(self, "_panel_start_ticket", None)
                    and getattr(self, "_detection_gen", None) == generation)

        try:
            self._remote_action_active = still_active
            if name not in self._REMOTE_CAPTURE_ONLY and not self._remote_stopped_game_ready(refresh=True):
                return False, "Open the configured Roblox account and enter Sol's RNG first. No input was sent."
            if not still_active():
                return False, "The remote session changed or the command was stopped."
            result = action()
            return result if still_active() else (False, "The command was interrupted; check Roblox before trying again.")
        finally:
            self._remote_action_active = None
            with self.lock:
                if getattr(self, "_remote_idle_ticket", None) is ticket:
                    self._remote_idle_ticket = None

    def _remote_stopped_game_ready(self, hwnd=None, *, refresh=False):
        try:
            if hwnd is not None and self._preferred_main_hwnd(self._find_roblox_hwnds()) != hwnd:
                return False
            path = self._verified_player_log(self.get_latest_log_file(), refresh=refresh)
            return bool(path and self._scan_client_session_state(path) == "in_game")
        except Exception:
            return False

    def _remote_waiting(self):
        return any(getattr(self, flag, False) for flag in (
            "reconnecting_state", "_offline_watch_active", "_reconnect_in_progress",
            "_scheduled_rejoin_requested", "_fishing_rejoin_requested", "_remote_rejoin_requested",
        ))

    def get_remote_bot_status(self):
        thread = getattr(self, "remote_bot_thread", None)
        alive = bool(thread and thread.is_alive() and self.remote_worker_running)
        return {
            "running": alive and self._remote_bot_running,
            "enabled": self.config.get("remote_access_enabled") is True,
            "connecting": alive and not self._remote_bot_running,
            "servers": getattr(self, "_remote_sync_count", 0) if alive else 0,
            "status": getattr(self, "_remote_sync_status", ""),
        }

    def restart_remote_bot(self):
        with self._remote_lifecycle_lock:
            self.stop_remote_bot()
            return self.start_remote_bot()

    def _remote_access_toggle(self):
        if self.config.get("remote_access_enabled") is True:
            self.start_remote_bot()
        else:
            self.stop_remote_bot()

    def start_remote_bot(self):
        with self._remote_lifecycle_lock:
            if getattr(self, "_spot_fishing_active", False):
                return {"success": False, "reason": "Remote Access is paused while Fishing on the spot is running."}
            if self.config.get("remote_access_enabled") is not True:
                return {"success": False, "reason": "Remote access is off."}
            token = str(self.config.get("remote_bot_token") or "").strip()
            if not token or "://" in token or any(char.isspace() for char in token) or not self._remote_owner():
                return {"success": False, "reason": "Enter a bot token and your Discord user ID first."}
            thread = getattr(self, "remote_bot_thread", None)
            if thread and thread.is_alive():
                if not self.remote_worker_running:
                    return {"success": False, "reason": "The last session is still closing. Try again shortly."}
                return {"success": True, **self.get_remote_bot_status()}
            self._remote_bot_running = False
            self._remote_sync_count = 0
            self._remote_sync_status = ""
            self.remote_worker_running = True
            self._remote_stop_event = threading.Event()
            self.remote_bot_thread = threading.Thread(target=self._remote_bot_thread_func, name="DiscordRemote", daemon=True)
            self.remote_bot_thread.start()
            return {"success": True, **self.get_remote_bot_status()}

    def stop_remote_bot(self):
        with self._remote_lifecycle_lock:
            self.remote_worker_running = False
            self._remote_bot_running = False
            event = getattr(self, "_remote_stop_event", None)
            if event is not None:
                event.set()
            # Disconnect on the bot's own loop. Cancelling login also interrupts a stalled connection.
            loop = getattr(self, "_remote_loop", None)
            task = getattr(self, "_remote_login_task", None)
            if task and loop and not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(task.cancel)
                except RuntimeError:
                    pass
            thread = getattr(self, "remote_bot_thread", None)
            if thread and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=5)

    def _remote_bot_thread_func(self):
        loop = bot = None
        try:
            token = self.remote_bot_token_var.get().strip()
            owner = self._remote_owner()
            stop_event = self._remote_stop_event
            if not token or not self._remote_connected_session(owner, token, stop_event):
                return
            import asyncio
            import discord
            from discord import app_commands

            loop = asyncio.new_event_loop()
            self._remote_loop = loop
            asyncio.set_event_loop(loop)
            intents = discord.Intents.none()
            intents.guilds = True
            result_tasks = set()
            registered = set()
            shared = {}
            sync_retries = {}
            syncing = asyncio.Lock()
            shutdown_ticket = None

            def active():
                return self._remote_connected_session(owner, token, stop_event)

            class _RemoteBot(discord.Client):
                def __init__(self):
                    super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
                    self.tree = app_commands.CommandTree(self)

            bot = _RemoteBot()
            self.remote_bot_obj = bot

            def ours(commands):
                names = {command.name for command in commands}
                own = {command.name for command in bot.tree.get_commands()}
                return ({"close_roblox_and_stop_macro", "reroll_quest"} <= names <= own
                        and all(command.type == discord.AppCommandType.chat_input for command in commands))

            def serving():
                return registered | {guild_id for guild_id, names in shared.items() if names}

            async def sync_guild(guild):
                async with syncing:
                    if not active() or guild.id in registered:
                        return
                    try:
                        # Guild sync replaces the whole command list, not just commands with matching names.
                        existing = await bot.tree.fetch_commands(guild=guild)
                        if not active():
                            return
                        if existing and not ours(existing):
                            # A bulk sync would erase unrelated commands. If
                            # this is a mixed EndSol app, bind the familiar
                            # slash commands locally without changing Discord.
                            names = {cmd.name for cmd in existing if cmd.type == discord.AppCommandType.chat_input}
                            known = {cmd.name for cmd in bot.tree.get_commands()}
                            matches = names & known if {"close_roblox_and_stop_macro", "reroll_quest"} <= names else set()
                            shared[guild.id] = frozenset(matches)
                            self._remote_sync_status = "shared"
                            if matches:
                                for cmd in bot.tree.get_commands():
                                    if cmd.name in matches:
                                        bot.tree.add_command(cmd, guild=guild, override=True)
                                self.append_log(f"[Remote] Using {len(matches)} existing EndSol commands. Other commands were left untouched.")
                            else:
                                self.append_log("[Remote] Other commands found. Use a separate Discord application for EndSol.")
                            self._remote_sync_count = len(serving())
                            return
                        bot.tree.copy_global_to(guild=guild)
                        await bot.tree.sync(guild=guild)
                        if not active():
                            return
                        shared.pop(guild.id, None)
                        registered.add(guild.id)
                        self._remote_sync_count = len(serving())
                    except Exception as error:
                        self._remote_sync_status = "sync_error"
                        self.append_log(f"[Remote] Could not register commands ({type(error).__name__}). Check applications.commands.")
                        if (isinstance(error, (OSError, asyncio.TimeoutError)) or getattr(error, "status", 0) in (429, 500, 502, 503, 504)):
                            if guild.id not in sync_retries:
                                async def retry():
                                    try:
                                        for wait in (15, 45, 120):
                                            await asyncio.sleep(wait)
                                            if not active() or guild.id in registered or guild.id in shared or bot.get_guild(guild.id) is None:
                                                return
                                            await sync_guild(guild)
                                            if guild.id in registered:
                                                if not shared and len(registered) == len(bot.guilds):
                                                    self._remote_sync_status = "ready"
                                                self.append_log("[Remote] Command registration recovered.")
                                                return
                                    finally:
                                        sync_retries.pop(guild.id, None)
                                sync_retries[guild.id] = asyncio.create_task(retry())

            @bot.event
            async def on_ready():
                if not active():
                    return
                self._remote_bot_running = True
                self._remote_sync_status = "syncing"
                guilds = tuple(bot.guilds)
                ids = {guild.id for guild in guilds}
                registered.intersection_update(ids)
                for gone in shared.keys() - ids:
                    shared.pop(gone, None)
                for guild in guilds:
                    await sync_guild(guild)
                self._remote_sync_count = len(serving())
                if self._remote_sync_status == "syncing":
                    self._remote_sync_status = "ready" if registered else "no_guild"
                self.append_log(f"[Remote] Online. Commands available on {len(serving())} of {len(guilds)} server(s).")
                # Only retire legacy global copies once every local guild has commands.
                if active() and registered and len(registered) == len(guilds):
                    try:
                        old = await bot.tree.fetch_commands()
                        if old and ours(old):
                            for command in old:
                                if not active():
                                    break
                                await command.delete()
                    except Exception as error:
                        self.append_log(f"[Remote] Could not check legacy commands ({type(error).__name__}).")

            @bot.event
            async def on_guild_join(guild):
                await sync_guild(guild)
                if guild.id in registered:
                    self._remote_sync_status = "ready"

            @bot.event
            async def on_guild_remove(guild):
                registered.discard(guild.id)
                shared.pop(guild.id, None)
                pending = sync_retries.pop(guild.id, None)
                if pending:
                    pending.cancel()
                self._remote_sync_count = len(serving())
                if not serving():
                    self._remote_sync_status = "no_guild"

            @bot.event
            async def on_disconnect():
                nonlocal shutdown_ticket
                shutdown_ticket = None
                self._remote_bot_running = False

            @bot.event
            async def on_resumed():
                self._remote_bot_running = active()

            def _check_auth(ctx):
                user = getattr(ctx, "user", None)
                guild_id = getattr(ctx, "guild_id", None)
                if guild_id in shared and getattr(getattr(ctx, "command", None), "name", None) not in shared[guild_id]:
                    return False
                return (active() and not getattr(user, "bot", False)
                        and str(getattr(user, "id", None)) == owner)

            async def _reply(ctx, embed, *, file=None, edit=False):
                try:
                    if edit:
                        kwargs = {"attachments": [file]} if file else {}
                        await ctx.edit_original_response(embed=embed, **kwargs)
                    else:
                        await ctx.response.send_message(embed=embed, ephemeral=True)
                except Exception as error:
                    self.append_log(f"[Remote] Discord reply failed ({type(error).__name__}).")
                    if edit and _check_auth(ctx):
                        try:
                            if file:
                                file.reset()
                            kwargs = {"file": file} if file else {}
                            await ctx.followup.send(embed=embed, ephemeral=True, **kwargs)
                        except Exception as retry:
                            self.append_log(f"[Remote] Follow-up failed ({type(retry).__name__}).")

            async def _notice(ctx, title, text, color=0x5865F2, *, edit=False):
                await _reply(ctx, discord.Embed(title=title, description=str(text)[:3900], color=color), edit=edit)

            async def _authorized(ctx):
                if _check_auth(ctx):
                    return True
                await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000)
                return False

            @bot.tree.error
            async def command_error(ctx: discord.Interaction, error: app_commands.AppCommandError):
                self.append_log(f"[Remote] Command failed ({type(error).__name__}).")
                if _check_auth(ctx):
                    await _notice(ctx, "Command failed", "Check the macro log for details.", 0xE67E22,
                                  edit=ctx.response.is_done())

            async def _submit(ctx, name, action, priority=3, *, coalesce=False, control=False):
                if not await _authorized(ctx):
                    return

                result_style = {
                    "done": ("Command completed", 0x2ECC71),
                    "requested": ("Request accepted", 0x00AAFF),
                    "error": ("Command failed", 0xE67E22),
                    "cancelled": ("Command not run", 0xE67E22),
                    "unknown": ("Command finished", 0x5865F2),
                    "pending": ("Command still pending", 0xE67E22),
                }

                stopped_action = (sys.platform == "win32" and not self.detection_running
                                  and name in self._REMOTE_WHILE_STOPPED)
                if stopped_action or (control and (not self.detection_running or (name == "stop" and self._remote_waiting()))):
                    await ctx.response.defer(ephemeral=True)
                    if not _check_auth(ctx):
                        await _notice(ctx, "Command not run", "The remote session changed.", edit=True)
                        return
                    try:
                        if stopped_action:
                            result = await asyncio.to_thread(self._run_remote_when_stopped, name, action,
                                                             lambda: _check_auth(ctx))
                        else:
                            result = await asyncio.to_thread(lambda: action() if _check_auth(ctx) else False)
                        status, message = self._remote_command_result(name, result)
                    except Exception as exc:
                        self.error_logging(exc, f"Remote Control: {name}")
                        status, message = "error", "The command failed. See /logs for details."
                    if not _check_auth(ctx):
                        status, message = "cancelled", "The remote session changed."
                    title, color = result_style[status]
                    await _notice(ctx, title, message, color, edit=True)
                    return

                result_loop = asyncio.get_running_loop()
                result_future = result_loop.create_future()

                def deliver(outcome):
                    def resolve():
                        if not result_future.done():
                            result_future.set_result(outcome)
                    try:
                        result_loop.call_soon_threadsafe(resolve)
                    except RuntimeError:
                        pass  # The session ended before the action finished.

                ok, message = self._schedule_remote_action(
                    name, action, priority=priority, coalesce=coalesce, requires_game=not control, on_result=deliver,
                )
                await _notice(ctx, "Command queued" if ok else "Command unavailable", message,
                              0x00AAFF if ok else 0xFFAA00)
                if not ok:
                    result_future.cancel()
                    return

                async def show_result():
                    try:
                        try:
                            status, detail = await asyncio.wait_for(asyncio.shield(result_future), timeout=20)
                        except asyncio.TimeoutError:
                            if _check_auth(ctx):
                                await _notice(ctx, "Command still queued", self._remote_queue_note(), edit=True)
                            status, detail = await asyncio.wait_for(result_future, timeout=14 * 60 - 20)
                    except asyncio.TimeoutError:
                        status, detail = "pending", "This reply is expiring. Check /logs for the result."
                    if not _check_auth(ctx):
                        status, detail = "cancelled", "The remote session changed."
                    title, color = result_style[status]
                    await _notice(ctx, title, f"/{name.replace(':', ' ')}: {detail}", color, edit=True)

                task = asyncio.create_task(show_result())
                result_tasks.add(task)
                task.add_done_callback(result_tasks.discard)

            async def details(ctx, embed, text, filename, *, edit=False):
                if not _check_auth(ctx):
                    if edit:
                        await _notice(ctx, "Command not run", "The remote session changed.", edit=True)
                    return
                if len(text.encode("utf-16-le")) // 2 <= 3800:
                    embed.description = text
                    await _reply(ctx, embed, edit=edit)
                else:
                    if not edit:
                        await ctx.response.defer(ephemeral=True)
                    if not _check_auth(ctx):
                        await _notice(ctx, "Command not run", "The remote session changed.", edit=True)
                        return
                    embed.description = "Full details attached."
                    file = discord.File(BytesIO(text.encode("utf-8")), filename=filename)
                    try:
                        await _reply(ctx, embed, file=file, edit=True)
                    finally:
                        file.close()

            def counts():
                rows = [(str(name), value) for name, value in dict(getattr(self, "biome_counts", {}) or {}).items()
                        if isinstance(value, (int, float)) and value > 0]
                rows.sort(key=lambda pair: pair[1], reverse=True)
                return "**Biome counts**\n" + ("\n".join(f"{key.title()}: {value}" for key, value in rows) or "None yet.")

            @bot.tree.command(name="start", description="Start the macro")
            async def start_macro(ctx: discord.Interaction):
                if self.detection_running:
                    if await _authorized(ctx):
                        await _notice(ctx, "Macro already running", "The macro is already running.")
                    return
                await _submit(ctx, "start", lambda: self._remote_control("start"), control=True)

            @bot.tree.command(name="stop", description="Stop the macro at the next action boundary")
            async def stop_macro(ctx: discord.Interaction):
                await _submit(ctx, "stop", lambda: self._remote_control("stop"), priority=0, coalesce=True, control=True)

            @bot.tree.command(name="status", description="Show current macro status")
            async def status_macro(ctx: discord.Interaction):
                if not await _authorized(ctx):
                    return
                running = self.detection_running
                state = "Reconnecting" if self._remote_waiting() else "Running" if running else "Stopped"
                elapsed = int(getattr(self, "saved_session", 0) or 0)
                start = getattr(self, "start_time", None)
                if running and start:
                    elapsed += max(0, int((datetime.now(start.tzinfo) - start).total_seconds()))
                embed = discord.Embed(title="Macro status", color=0x00AAFF)
                embed.add_field(name="Status", value=state)
                embed.add_field(name="Current biome", value=str(getattr(self, "current_biome", "") or "None")[:200])
                embed.add_field(name="Session time", value=str(timedelta(seconds=elapsed)))
                embed.add_field(name="Fishing mode", value="On" if self.config.get("fishing_mode") else "Off")
                result = getattr(self, "_last_webhook_result", None)
                if result:
                    stamp, code = result
                    outcome = "No confirmation" if code is None else f"HTTP {code}"
                    embed.add_field(name="Last webhook attempt", value=f"{outcome} · <t:{int(stamp)}:R>")
                embed.set_footer(text=f"EndSol Macro {current_ver}")
                await details(ctx, embed, counts(), "biomes.txt")

            @bot.tree.command(name="toggle", description="Turn a macro feature on or off (run without a name to see the list)")
            @app_commands.choices(state=[app_commands.Choice(name=value, value=value) for value in ("on", "off", "toggle")])
            async def toggle_feature(ctx: discord.Interaction, feature: str = "", state: str = "toggle"):
                if not await _authorized(ctx):
                    return
                key = str(feature or "").strip().lower()
                if not key:
                    await _notice(ctx, "Switchable features", "Use `/toggle <name> [on|off]` to change one.\n"
                                  "Without a state the switch flips.\n\n" + self.remote_feature_help())
                    return
                values = {
                    "toggle": None, "": None,
                    "on": True, "true": True, "1": True, "yes": True, "enable": True, "enabled": True,
                    "off": False, "false": False, "0": False, "no": False, "disable": False, "disabled": False,
                }
                requested = str(state).strip().lower()
                if key not in self.REMOTE_TOGGLE_FEATURES or requested not in values:
                    await _notice(ctx, "Feature switch", "Use /toggle to list features, then choose on, off or toggle.", 0xFFAA00)
                    return
                await _submit(ctx, "toggle", lambda: self.remote_set_feature(key, values[requested]), control=True)

            @bot.tree.command(name="set", description="List, read or change supported macro settings")
            async def set_value(ctx: discord.Interaction, setting: str = "", value: str = ""):
                if not await _authorized(ctx):
                    return
                name = str(setting).strip().lower()
                raw = str(value).strip()
                if not name:
                    await _notice(ctx, "Macro settings",
                                  "Use `/set setting:<name> value:<number>` to change a setting.\n\n"
                                  + self.remote_settings_help())
                    return
                try:
                    _, current = self.remote_setting_value(name, raw or None)
                except ValueError as exc:
                    await _notice(ctx, "Setting unavailable", str(exc), 0xFFAA00)
                    return
                if not raw:
                    await _notice(ctx, "Macro setting", f"{name}: {current}")
                    return
                await _submit(ctx, "set", lambda: self.remote_set_value(name, raw), control=True)

            @bot.tree.command(name="logs", description="Send the last lines of the macro log")
            async def show_logs(ctx: discord.Interaction, lines: str = str(REMOTE_LOG_DEFAULT_LINES)):
                if not await _authorized(ctx):
                    return
                await ctx.response.defer(ephemeral=True)
                try:
                    count = max(1, min(80, int(str(lines).strip() or REMOTE_LOG_DEFAULT_LINES)))
                except (TypeError, ValueError):
                    count = REMOTE_LOG_DEFAULT_LINES
                tail = await asyncio.to_thread(self.remote_log_tail, count)
                embed = discord.Embed(title=f"Macro log · {len(tail)} lines", color=0x5865F2)
                body = "\n".join(tail) if tail else "The log is empty."
                if len(body.encode("utf-16-le")) // 2 <= 3790:
                    body = "```\n" + body.replace("```", "'''") + "\n```"
                await details(ctx, embed, body, "macro-log.txt", edit=True)

            @bot.tree.command(name="biome", description="Show the current biome and what was rolled")
            async def biome_info(ctx: discord.Interaction):
                if not await _authorized(ctx):
                    return
                from .aura_alerts import listed
                embed = discord.Embed(title="Current biome", color=0x00AAFF)
                embed.add_field(name="Biome", value=str(getattr(self, "current_biome", "") or "None")[:200])
                last = getattr(self, "last_aura_found", None)
                info = {}
                if last and getattr(self, "auras_data", None):
                    from .aura_lookup import aura_snapshot, aura_row
                    data, indices = aura_snapshot(self)
                    info = aura_row(last, data, indices[1])
                if not self.config.get("enable_aura_detection") or listed(
                    self.config.get("no_report_auras"), last, info.get("name"), info.get("_fandom_title")
                ):
                    last = None
                if last:
                    embed.add_field(name="Last aura", value=str(last).replace("_", " ")[:200])
                embed.add_field(name="Macro", value="Running" if self.detection_running else "Stopped")
                await details(ctx, embed, counts(), "biomes.txt")

            @bot.tree.command(name="stats", description="Show today's macro stats")
            async def stats_today(ctx: discord.Interaction):
                if not await _authorized(ctx):
                    return
                await ctx.response.defer(ephemeral=True)
                stats = await asyncio.to_thread(self.remote_daily_stats)
                body = "\n".join(f"**{key}:** {value}" for key, value in stats.items()) or "No stats collected yet today."
                await details(ctx, discord.Embed(title="Today", color=0x00AAFF), body, "stats.txt", edit=True)

            @bot.tree.command(name="restart_macro", description="Stop and start the macro at the next action boundary")
            async def restart_macro(ctx: discord.Interaction):
                await _submit(ctx, "restart", lambda: self._remote_control("restart"), priority=0, coalesce=True, control=True)

            @bot.tree.command(name="close_roblox_and_stop_macro", description="Stop the macro and close Roblox at the next action boundary")
            async def close_roblox_and_stop_macro(ctx: discord.Interaction):
                await _submit(ctx, "close", self._remote_close_roblox, priority=0, coalesce=True, control=True)

            @bot.tree.command(name="equip_aura", description="Search for and equip an aura by name")
            async def equip_aura(ctx: discord.Interaction, name: str):
                await _submit(ctx, "equip_aura", lambda: self.remote_equip_aura(name), priority=2)

            @bot.tree.command(name="rejoin", description="Rejoin through Auto Reconnect at the next action boundary")
            async def rejoin(ctx: discord.Interaction):
                if _check_auth(ctx) and not self.config.get("auto_reconnect"):
                    await _notice(ctx, "Rejoin unavailable", "Enable Auto Reconnect first.", 0xFFAA00)
                    return
                await _submit(ctx, "rejoin", self._remote_request_rejoin, priority=1, coalesce=True)

            if sys.platform == "win32":
                @bot.tree.command(name="restart_app", description="Restart EndSol itself after the macro has stopped")
                @app_commands.describe(confirm="Confirm that the EndSol window should close and reopen")
                async def restart_app(ctx: discord.Interaction, confirm: bool = False):
                    if not await _authorized(ctx):
                        return
                    if not confirm:
                        await _notice(ctx, "Restart EndSol", "Stop the macro first, then run /restart_app with confirm set to True.")
                        return
                    callback = getattr(self, "on_remote_restart_app", None)
                    if not callable(callback):
                        await _notice(ctx, "Restart unavailable", "The EndSol desktop app is not ready.")
                        return
                    await ctx.response.defer(ephemeral=True)
                    if not _check_auth(ctx):
                        return
                    ok, detail = await asyncio.to_thread(callback, lambda: _check_auth(ctx))
                    await _notice(ctx, "Restart requested" if ok else "Restart not started", detail,
                                  0x00AAFF if ok else 0xE67E22, edit=True)

                @bot.tree.command(name="shutdown_pc", description="Shut down this Windows PC in 20 seconds")
                @app_commands.describe(cancel="Cancel a pending shutdown")
                async def shutdown_pc(ctx: discord.Interaction, cancel: bool = False):
                    nonlocal shutdown_ticket
                    if not await _authorized(ctx):
                        return
                    if cancel:
                        pending = shutdown_ticket is not None
                        shutdown_ticket = None
                        if pending:
                            self.append_log("[Remote] PC shutdown cancelled.")
                        await _notice(ctx, "Shutdown cancelled" if pending else "No shutdown pending",
                                      "Windows was not asked to shut down.")
                        return
                    if shutdown_ticket is not None:
                        await _notice(ctx, "Shutdown already pending", "Use /shutdown_pc cancel:True to cancel it.")
                        return
                    ticket = shutdown_ticket = object()
                    try:
                        # If Discord cannot show the cancellation window, do not arm it.
                        await ctx.response.send_message(
                            f"This PC will shut down in {SHUTDOWN_GRACE_SECONDS} seconds. "
                            "Use /shutdown_pc cancel:True to cancel. Apps with unsaved work can block shutdown.",
                            ephemeral=True,
                        )
                        await asyncio.sleep(SHUTDOWN_GRACE_SECONDS)
                        if shutdown_ticket is not ticket or not _check_auth(ctx) or not self._remote_bot_running:
                            return
                        shutdown_ticket = None
                        self.append_log("[Remote] Sending a non-forced shutdown request to Windows.")
                        ok, message = await asyncio.to_thread(
                            self._request_windows_shutdown,
                            lambda: _check_auth(ctx) and self._remote_bot_running,
                        )
                        self.append_log(f"[Remote] {message}")
                        await _notice(ctx, "Shutdown requested" if ok else "Shutdown not started", message,
                                      0x2ECC71 if ok else 0xE67E22, edit=True)
                    finally:
                        if shutdown_ticket is ticket:
                            shutdown_ticket = None

            @bot.tree.command(name="help", description="Show available commands and feature names")
            async def help_cmd(ctx: discord.Interaction, page: int = 1):
                if not await _authorized(ctx):
                    return
                commands = [cmd for cmd in bot.tree.get_commands()
                            if (cmd.name not in {"screenshot_all", "shutdown_pc", "restart_app"} or sys.platform == "win32")]
                per = 6
                total = max(1, (len(commands) + per - 1) // per)
                page = max(1, min(page, total))
                embed = discord.Embed(title="Remote access", color=0x5865F2)
                for command in commands[(page - 1) * per:page * per]:
                    usage = " ".join(f"<{p.name}>" if p.required else f"[{p.name}]" for p in command.parameters)
                    embed.add_field(name=f"/{command.name} {usage}".strip(), value=command.description, inline=False)
                for chunk in self.remote_feature_chunks():
                    embed.add_field(name="Features for /toggle", value=chunk, inline=False)
                embed.set_footer(text=f"Page {page}/{total} · /help page:1")
                await _reply(ctx, embed)

            def suggestions(values, current):
                from .aura_lookup import normalize_aura_name
                query = normalize_aura_name(current) or str(current).strip().lower()
                choices = {}
                for value in values:
                    label = str(value).strip()
                    key = normalize_aura_name(label) or label.lower()
                    if label and query in key and len(label.encode("utf-16-le")) <= 200:
                        choices[label] = (not key.startswith(query), key)
                return [app_commands.Choice(name=value, value=value)
                        for value in sorted(choices, key=choices.get)[:25]]

            @toggle_feature.autocomplete("feature")
            async def suggest_feature(ctx: discord.Interaction, current: str):
                return suggestions(self.REMOTE_TOGGLE_FEATURES, current) if _check_auth(ctx) else []

            @set_value.autocomplete("setting")
            async def suggest_setting(ctx: discord.Interaction, current: str):
                return suggestions(self.REMOTE_SETTINGS, current) if _check_auth(ctx) else []

            @equip_aura.autocomplete("name")
            async def suggest_aura(ctx: discord.Interaction, current: str):
                if not _check_auth(ctx):
                    return []
                provider = getattr(self, "remote_aura_names", None)
                try:
                    if callable(provider):
                        names = await asyncio.wait_for(asyncio.to_thread(provider), timeout=1.5)
                    else:
                        names = [name.replace("_", " ") for name in (getattr(self, "auras_data", None) or {})]
                except Exception:
                    return []
                return suggestions(names, current) if _check_auth(ctx) else []

            @bot.tree.command(name="use", description="Use an item remotely")
            async def use(ctx: discord.Interaction, item: str, amount: app_commands.Range[int, 1] = 1):
                await _submit(ctx, "use", lambda: self.remote_use_item(item, amount), priority=1)

            @bot.tree.command(name="check_merchant", description="Use the merchant teleporter and check for a merchant")
            async def check_merchant(ctx: discord.Interaction):
                await _submit(ctx, "check_merchant", self._remote_check_merchant, coalesce=True)

            @bot.tree.command(name="screenshot", description="Take an in-game screenshot and send it to webhooks")
            @app_commands.describe(target="Type of screenshot to take")
            @app_commands.choices(target=[
                app_commands.Choice(name="Fullscreen", value="full"),
                app_commands.Choice(name="Inventory", value="inventory"),
                app_commands.Choice(name="Aura Storage", value="aura"),
                app_commands.Choice(name="Daily Quests", value="daily"),
            ])
            async def screenshot(ctx: discord.Interaction, target: str = None):
                if target == "daily":
                    await _submit(ctx, "screenshot:daily", self._remote_daily_screenshot, priority=2, coalesce=True)
                elif target == "inventory":
                    await _submit(ctx, "screenshot:inventory", lambda: self._remote_storage_screenshot("inventory"), coalesce=True)
                elif target == "aura":
                    await _submit(ctx, "screenshot:aura", lambda: self._remote_storage_screenshot("aura"), priority=2, coalesce=True)
                else:
                    await _submit(ctx, "screenshot", self.remote_take_and_send_screenshot, priority=0, coalesce=True)

            @bot.tree.command(name="screenshot_all", description="Screenshot every Roblox window in Multi-Instances mode")
            async def screenshot_all(ctx: discord.Interaction):
                if _check_auth(ctx) and sys.platform.startswith("linux"):
                    await _notice(ctx, "One client only", "Use /screenshot for the current Roblox window on Linux.", 0xFFAA00)
                    return
                if _check_auth(ctx) and not self.config.get("multiple_instances_enabled"):
                    await _notice(ctx, "Multi-Instances disabled", "Enable Multiple-Instances to use /screenshot_all.", 0xFFAA00)
                    return
                await _submit(ctx, "screenshot:all", self._remote_take_all_screenshots, priority=1, coalesce=True)

            @bot.tree.command(name="reroll_quest", description="Reroll a selected daily quest")
            @app_commands.describe(quest="Quest to reroll")
            @app_commands.choices(quest=[
                app_commands.Choice(name="Quest 1", value="1"),
                app_commands.Choice(name="Quest 2", value="2"),
                app_commands.Choice(name="Quest 3", value="3"),
            ])
            async def reroll_quest(ctx: discord.Interaction, quest: str):
                await _submit(ctx, "reroll", lambda: self._remote_reroll_quest(quest), priority=6, coalesce=True)

            attempt = 0
            while active():
                try:
                    if bot.is_closed():
                        bot.clear()
                    self._remote_login_task = loop.create_task(bot.start(token))
                    if stop_event.is_set():
                        self._remote_login_task.cancel()
                    loop.run_until_complete(self._remote_login_task)
                    break
                except asyncio.CancelledError:
                    break
                except discord.LoginFailure:
                    self._remote_sync_status = "login_error"
                    self.append_log("[Remote] Login failed. Check the bot token.")
                    break
                except discord.PrivilegedIntentsRequired:
                    self._remote_sync_status = "sync_error"
                    self.append_log("[Remote] Gateway refused the requested intents.")
                    break
                except Exception as error:
                    if not active():
                        break
                    attempt += 1
                    self._remote_bot_running = False
                    # A failed login can leave an aiohttp session open before the gateway exists.
                    try:
                        loop.run_until_complete(asyncio.wait_for(bot.close(), timeout=3))
                    except Exception:
                        pass
                    wait = min(60, 10 * attempt)
                    self.append_log(f"[Remote] Connection lost ({type(error).__name__}). Retrying in {wait}s.")
                    stop_event.wait(wait)
        except Exception as error:
            self._remote_sync_status = "sync_error"
            self.append_log(f"[Remote] Bot stopped ({type(error).__name__}).")
        finally:
            self._remote_bot_running = False
            self.remote_worker_running = False
            self._remote_login_task = None
            self._remote_loop = None
            self.remote_bot_obj = None
            if loop is not None:
                try:
                    if bot is not None:
                        loop.run_until_complete(asyncio.wait_for(bot.close(), timeout=3))
                except Exception:
                    pass
                try:
                    pending = asyncio.all_tasks(loop)
                    for task in pending:
                        task.cancel()
                    if pending:
                        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    loop.run_until_complete(loop.shutdown_asyncgens())
                finally:
                    loop.close()
                    asyncio.set_event_loop(None)

    @staticmethod
    def _remote_command_result(name, result):
        from .diagnostics import redact_log

        if isinstance(result, tuple) and len(result) == 2:
            ok, message = result
        elif isinstance(result, dict) and "success" in result:
            ok = result["success"]
            message = result.get("message") or result.get("error")
        else:
            ok, message = (result if isinstance(result, bool) else None), None

        detail = redact_log(str(message)) if message else ""
        if ok is False:
            return "error", detail or "The action did not run. See /logs for details."
        if ok is True:
            requested = {"start", "close", "rejoin", "use", "equip_aura", "reroll", "restart", "check_merchant"}
            status = "requested" if name in requested or name.startswith("screenshot") else "done"
            return status, detail or "The action ran."
        if name in {"start", "restart"}:
            return "requested", "The macro start was requested. Check /status to confirm it is running."
        return "unknown", detail or "The macro has returned from the command, but its result was not verified. See /logs."

    def _remote_queue_note(self):
        if self._remote_waiting():
            return "Waiting for Roblox to reconnect."
        if self.is_fishing_mode_enabled():
            return "Waiting for the current catch or sale to finish. Check that the fishing window is visible."
        busy = getattr(self, "_macro_busy_reason", None)
        reason = busy() if callable(busy) else ""
        return f"Waiting for {reason} to finish." if reason else "Waiting for the next safe break between actions."

    def _schedule_remote_action(self, name, action, *, priority=3, coalesce=False, requires_game=True, on_result=None):
        if not self.detection_running:
            return False, "Start the macro first."
        if self._remote_waiting():
            return False, "The macro is already waiting for Roblox to reconnect."
        scheduler = self._action_scheduler
        bot_thread = self.remote_bot_thread
        owner_id = self._remote_owner()
        token = self.remote_bot_token_var.get().strip()
        stop_event = self._remote_stop_event
        reconnect_generation = getattr(self, "_reconnect_generation", 0)
        run_generation = getattr(self, "_detection_gen", None)
        submitted = time.monotonic()

        def session_active():
            return (self.remote_bot_thread is bot_thread and self.detection_running
                    and getattr(self, "_detection_gen", None) == run_generation
                    and self._remote_connected_session(owner_id, token, stop_event))

        if not session_active():
            return False, "Remote access is no longer active."

        def report(status, message):
            if on_result is not None:
                on_result((status, message))

        def run():
            if not session_active():
                report("cancelled", "The macro stopped or the remote session changed.")
                return False
            if time.monotonic() - submitted >= 14 * 60:
                self.append_log(f"[Remote] Expired before execution: {name}.")
                report("cancelled", "The queued command expired. Please send it again.")
                return False
            if requires_game and (self._remote_waiting() or
                                  getattr(self, "_reconnect_generation", 0) != reconnect_generation):
                report("cancelled", "Roblox reconnected or a rejoin is pending. Please send the command again.")
                return False
            # Rejoin must work from the menu, not just once already in-game.
            if requires_game and name not in {"rejoin", "screenshot", "screenshot:all"} and not self._game_ready_for_actions():
                self.append_log(f"[Remote] {name} skipped: Roblox is not in the game.")
                report("cancelled", "Roblox is not in the game.")
                return False
            self._remote_action_active = lambda: (session_active() and
                (not requires_game or getattr(self, "_reconnect_generation", 0) == reconnect_generation))
            self._remote_running = True
            try:
                result = action()
                status, detail = self._remote_command_result(name, result)
                report(status, detail)
                if isinstance(result, tuple):
                    ok, message = result
                    self.append_log(f"[Remote] {detail}")
                    return ok if name not in {"set", "toggle"} else False
                if result is not False:
                    self.append_log(f"[Remote] {name} finished.")
                return result
            except Exception:
                report("error", "The command failed. See /logs for details.")
                raise
            finally:
                self._remote_running = False
                self._remote_action_active = None

        if on_result is not None:
            run._on_action_discarded = lambda reason: report("cancelled", reason)
        if not scheduler.enqueue_action(run, name=f"remote:{name}", priority=priority, coalesce=coalesce):
            if getattr(self, "_jake_full_owns_game", lambda: False)():
                return False, "Jake is using the game in full mode. Use /toggle jake off before running this action."
            return False, "This action is unavailable in the current mode."
        if self.is_fishing_mode_enabled():
            return True, "Waiting until the catch result is closed or the sale is finished."
        return True, "Waiting for the current action to finish."

    @staticmethod
    def _request_windows_shutdown(still_authorized):
        if sys.platform != "win32":
            return False, "PC shutdown is only available on Windows."
        if not still_authorized():
            return False, "The remote session changed."
        windows = Path(os.environ.get("SystemRoot", ""))
        if not windows.is_absolute():
            return False, "Windows system folder not found."
        try:
            # A positive /t implies /f. Keep the countdown in the bot so apps can veto.
            result = subprocess.run(
                [str(windows / "System32" / "shutdown.exe"), "/s", "/t", "0"],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=8,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            return False, "Windows did not return a result. Check the PC before retrying."
        except OSError:
            return False, "Could not run Windows Shutdown."
        if result.returncode:
            return False, f"Windows declined shutdown (code {result.returncode}). Check the account's shutdown permission."
        return True, "Windows accepted the shutdown request."

    def _remote_control(self, action):
        callback = getattr(self, f"on_remote_{action}", None)
        if not callable(callback):
            return False, "The macro core is not ready."
        if action in ("start", "restart"):
            guard = vars(self).setdefault("_remote_start_guard", threading.Lock())
            if not guard.acquire(blocking=False):
                return False, "The macro is already starting."
            try:
                if getattr(self, "_remote_restart_pending", None) is not None:
                    return False, "A restart is already pending."
                if action == "start" and self.detection_running:
                    return False, "The macro is already running."
                return callback()
            finally:
                guard.release()
        result = callback()
        if result is None and action == "stop" and not self.detection_running:
            return True, "The macro stopped."
        return result

    def _remote_close_roblox(self):
        if getattr(self, "_remote_idle_ticket", None) is not None or getattr(self, "_remote_app_restart_ticket", None) is not None:
            return False, "Wait for the current Remote action to finish before closing Roblox."
        result = self._remote_control("stop")
        if result is False or (isinstance(result, tuple) and not result[0]) or (
                isinstance(result, dict) and result.get("success") is False):
            return result
        if self.detection_running:
            return False, "The macro has not stopped. Roblox was left open."
        if self.terminate_roblox_processes() is False:
            return False, "The macro stopped but the Roblox close request failed."
        return True, "The macro stopped and requested Roblox to close."

    def _remote_request_rejoin(self):
        if not self.config.get("auto_reconnect"):
            return False, "Auto Reconnect is disabled."
        if self._remote_waiting():
            return False, "Roblox is already reconnecting."
        if not self._build_reconnect_deep_links(self.config.get("private_server_link")):
            return False, "Set a valid Sol's RNG private server link before requesting a rejoin."
        self._remote_rejoin_requested = True
        return True, "Server rejoin requested."

    def _remote_check_merchant(self):
        previous = getattr(self, "_fishing_br_sc_override", False)
        fishing = self._action_scheduler.in_fishing_window()
        owner = getattr(self, "_fishing_input_owner", None)
        if fishing:
            self._fishing_input_owner = threading.get_ident()
        self._fishing_br_sc_override = previous or fishing
        try:
            self._merchant_teleporter_impl()
            if not getattr(self, "_last_merchant_sequence_ran", False):
                return False, "Merchant teleporter was not used."
            return True, "Merchant check requested. Purchases were not verified."
        finally:
            self._fishing_br_sc_override = previous
            if fishing:
                self._fishing_input_owner = owner

    def _remote_calibration_ready(self, *keys):
        from .coordinates import get_client_rect_screen, valid_client_point

        hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
        rect = get_client_rect_screen(hwnd) if hwnd else None
        missing = next((key for key in keys if not valid_client_point(self.config.get(key), rect)), None)
        if missing:
            self.append_log(f"[Remote] Action skipped: calibrate {missing}.")
            return False
        return True

    def _remote_storage_screenshot(self, target):
        if not self.get_webhook_list():
            return False, "Configure a screenshot webhook first."
        if target == "inventory":
            steps = (("inventory_menu", 0.35), ("items_tab", 1.0), ("search_bar", 0.35))
        elif target == "aura":
            steps = (("aura_menu", 0.67), ("aura_search_bar", 0.67))
        else:
            return False, "Choose inventory or aura storage."
        hwnd = self._remote_begin_inventory_action(*(key for key, _ in steps), "inventory_close_button")
        if not hwnd:
            return False, "Roblox did not take focus or calibration is missing."
        if target == "aura" and not self._ensure_chat_closed_for_aura(
                hwnd=hwnd, can_input=lambda: self._remote_input_ready(hwnd)):
            return False, "Could not confirm that Roblox chat was closed."
        opened = False
        try:
            for key, delay in steps:
                if not self._remote_click(hwnd, self.config[key]):
                    return False, "Could not open storage safely."
                opened = True
                time.sleep(delay)
            if not self._remote_input_ready(hwnd):
                return False, "Roblox lost focus."
            return self.remote_take_and_send_screenshot(hwnd)
        finally:
            if opened and self._remote_click(hwnd, self.config["inventory_close_button"]):
                time.sleep(0.3)

    def _remote_daily_screenshot(self):
        if not self.get_webhook_list():
            return False, "Configure a screenshot webhook first."
        return self._daily_quest_action()

    def _remote_reroll_quest(self, quest):
        if quest not in ("1", "2", "3"):
            return False, "Choose quest 1, 2 or 3."
        return self._daily_quest_action(int(quest) - 1)

    def _daily_quest_action(self, index=None):
        from .coordinates import capture_roblox_client, get_client_rect_screen

        keys = ["quest_menu", "inventory_close_button"]
        if index is not None:
            keys.extend((f"quest{index+1}_button", "quest_reroll_button"))

        def point(key):
            value = self.config.get(key)
            return tuple(value) if isinstance(value, (tuple, list)) else ()

        points = {k: point(k) for k in keys}
        hwnd = self._remote_begin_inventory_action(*keys)
        if not hwnd:
            return False, "Roblox did not take focus or calibration is missing."
        rect = get_client_rect_screen(hwnd)
        opened = False

        def ready():
            return (self._remote_input_ready(hwnd) and rect and get_client_rect_screen(hwnd) == rect
                    and all(point(k) == v for k, v in points.items()))

        def click(key):
            return ready() and self._remote_click(hwnd, points[key], guard=ready) and ready()

        def wait(seconds):
            time.sleep(seconds)
            return ready()

        if not ready():
            return False, "Roblox window changed. No input was sent."

        try:
            if not click("quest_menu"):
                return False, "Could not open Daily Quests safely."
            opened = True
            if not wait(1.0):
                return False, "The Roblox window or command changed."

            if index is not None:
                if not click(f"quest{index+1}_button") or not wait(DAILY_QUEST_SELECT_DELAY):
                    return False, "Quest selection was interrupted."

                if not click("quest_reroll_button"):
                    return False, "The reroll input was interrupted. No repeat click was sent."
                if not wait(DAILY_QUEST_REROLL_DELAY):
                    return False, "Reroll input sent; the window or command changed before the screenshot. No repeat click was sent."

            image = capture_roblox_client(hwnd) if ready() else None
            try:
                sent, detail = (self.remote_take_and_send_screenshot(hwnd, daily_quests=True, verified_image=image)
                                if image is not None and ready() else (False, "Roblox screenshot unavailable."))
            except Exception:
                sent, detail = False, "Screenshot unavailable."
            if index is None:
                return sent, detail
            note = "Daily Quests screenshot queued." if sent else "Screenshot unavailable."
            return True, f"Quest {index+1} reroll input sent; the replacement was not verified. {note}"
        finally:
            if opened and ready():
                click("inventory_close_button")

    def _remote_begin_inventory_action(self, *keys):
        if not self._remote_calibration_ready(*keys):
            return False
        self.activate_roblox_window()
        time.sleep(0.35)
        hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
        if not hwnd or not self._remote_input_ready(hwnd):
            self.append_log("[Remote] Action skipped: Roblox did not take focus.")
            return False
        return hwnd

    def _remote_input_ready(self, hwnd=None):
        try:
            active = getattr(self, "_remote_action_active", None)
            stopped_input = getattr(self, "_remote_idle_ticket", None) is not None and callable(active)
            return ((self.detection_running or stopped_input) and not self._remote_waiting()
                    and (not active or active()) and self.is_roblox_focused()
                    and (hwnd is None or win32gui.GetForegroundWindow() == hwnd)
                    and (self._remote_stopped_game_ready(hwnd) if stopped_input
                         else (not active or self._game_ready_for_actions())))
        except Exception:
            return False

    def _remote_click(self, hwnd, point, *, guard=None, on_sent=None):
        def still_ready():
            if not self._remote_input_ready(hwnd) or (guard is not None and not guard()):
                return False
            if getattr(self, "_remote_action_active", None) and hasattr(self, "is_in_game_now"):
                return self.is_in_game_now(force=True)
            return True

        if not still_ready() or not self.Global_MouseClick(*point, before_click=still_ready, expected_hwnd=hwnd):
            return False
        if on_sent is not None:
            on_sent()
        return self._remote_input_ready(hwnd)

    def _remote_type_search(self, hwnd, point, value, *, guard=None):
        def ready():
            return self._remote_input_ready(hwnd) and (guard is None or guard())
        if not ready() or not self._remote_click(hwnd, point, guard=guard):
            return False
        return replace_field_text(autoit.send, lambda text: autoit.send(text, 1), value, ready)

    def remote_use_item(self, item_name, amount):
        from .item_labels import item_search_text

        item_name = item_search_text(item_name)
        if not item_name or len(item_name) > 150 or not isinstance(amount, int) or amount < 1:
            return False, "Enter an item name and an amount of at least 1."
        if (item_name.casefold() in {"merchant teleporter", "portable crack"}
                and getattr(self, "_jake_full_owns_game", lambda: False)()):
            return False, "This item moves the character away from Jake's Workshop."
        lock = self.__dict__.setdefault("_inventory_item_lock", threading.Lock())
        if not lock.acquire(blocking=False):
            return False, "Another item is using the inventory. Try again after it finishes."
        try:
            return self._remote_use_item_locked(item_name, amount)
        finally:
            lock.release()

    def _remote_use_item_locked(self, item_name, amount):
        from .coordinates import get_client_rect_screen, valid_client_point
        from .mixin_actions import ActionsMixin

        keys = ("inventory_menu", "items_tab", "search_bar", "first_item_inventory_slot_pos",
                "amount_box", "use_button", "inventory_close_button")
        hwnd = self._remote_begin_inventory_action(*keys)
        if not hwnd:
            return False, "Roblox did not take focus or calibration is missing."
        rect = get_client_rect_screen(hwnd)
        key = self._input_session_key()
        if not key or key[0] != hwnd or key[3] != rect:
            return False, "Roblox window changed."
        points = {k: tuple(self.config.get(k) or ()) for k in keys}
        if not all(valid_client_point(point, rect) for point in points.values()):
            return False, "Roblox calibration changed."
        menu, items, search, slot, amount_box, use, close = points.values()
        delay = max(0, int(self.config.get("inventory_click_delay") or 0)) / 1000

        def ready():
            return (self._remote_input_ready(hwnd) and self._input_session_key() == key
                    and get_client_rect_screen(hwnd) == rect
                    and all(tuple(self.config.get(k) or ()) == value for k, value in points.items()))

        def click(point, on_sent=None):
            return ready() and self._remote_click(hwnd, point, guard=ready, on_sent=on_sent)

        def opened():
            ActionsMixin._remember_pending_inventory(self, close, key)
            if self.detection_running and self.is_fishing_mode_enabled():
                ActionsMixin._remember_fishing_panel(self, close, key)

        def closed():
            ActionsMixin._forget_pending_inventory(self, close, key)

        ensure_english_layout_silent()
        if not ActionsMixin._finish_pending_inventory(self, can_input=ready):
            return False, "Waiting to close the previous inventory on this Roblox window."
        if not click(menu, on_sent=opened):
            return False, "Inventory could not be opened safely."
        try:
            time.sleep(0.4 + delay)
            if not click(items):
                return False, "The Items tab could not be selected safely."
            time.sleep(0.4 + delay)
            if not self._remote_type_search(hwnd, search, item_name, guard=ready):
                return False, "Item search was interrupted."
            time.sleep(0.65 + delay)
            if not ready():
                return False, "Roblox lost focus."
            if self.config.get("enable_ocr_failsafe") and not self._ocr_first_slot_matches(item_name, strict=True):
                if not getattr(self, "_remote_running", False):
                    self.append_log("[Remote] Item search could not be confirmed.")
                return False, "Item search could not be confirmed."
            if not click(slot):
                return False, "Item selection was interrupted."
            time.sleep(0.35 + delay)
            if not self._remote_type_search(hwnd, amount_box, str(amount), guard=ready):
                return False, "Amount entry was interrupted."
            time.sleep(0.2 + delay)
            if not click(use):
                return False, "The Use action could not be sent safely."
            time.sleep(0.35)
            return True, "Use was sent to Roblox; consumption was not verified."
        finally:
            if click(close, on_sent=closed):
                time.sleep(0.3)

    def remote_equip_aura(self, aura_name):
        aura_name = " ".join(str(aura_name).split())
        if not aura_name or len(aura_name) > 150:
            return False, "Enter an aura name."
        keys = ("aura_menu", "aura_search_bar", "first_aura_slot_pos", "equip_aura_button", "inventory_close_button")
        hwnd = self._remote_begin_inventory_action(*keys)
        if not hwnd:
            return False, "Roblox did not take focus or calibration is missing."
        menu, search, slot, equip, close = (self.config[key] for key in keys)
        step = 0.67 + max(0, int(self.config.get("inventory_click_delay") or 0)) / 1000
        if not self._ensure_chat_closed_for_aura(hwnd=hwnd, can_input=lambda: self._remote_input_ready(hwnd)):
            return False, "Could not confirm that Roblox chat was closed."
        if not self._remote_click(hwnd, menu):
            return False, "Inventory could not be opened safely."
        try:
            time.sleep(step)
            if not self._remote_input_ready(hwnd):
                return False, "Roblox lost focus."
            if not self._remote_type_search(hwnd, search, aura_name):
                return False, "Aura search was interrupted."
            time.sleep(step)
            if not self._remote_input_ready(hwnd):
                return False, "Roblox lost focus."
            autoit.send("{ENTER}")
            time.sleep(step)
            if not self._remote_input_ready(hwnd):
                return False, "Roblox lost focus."
            autoit.mouse_move(*slot, speed=3)
            time.sleep(step)
            if not self._remote_input_ready(hwnd):
                return False, "Roblox lost focus."
            autoit.mouse_wheel("up", 42)
            time.sleep(step)
            if not self._remote_click(hwnd, slot):
                return False, "Aura selection was interrupted."
            time.sleep(step)
            if not self._remote_click(hwnd, equip):
                return False, "The Equip action could not be sent safely."
            time.sleep(step)
            return True, "Equip was sent to Roblox; the change was not verified in the game."
        finally:
            if self._remote_click(hwnd, close):
                time.sleep(0.3)

    def remote_take_and_send_screenshot(self, bound_hwnd=None, *, daily_quests=False, verified_image=None):
        from .config import APPDATA_BASE
        from .coordinates import capture_roblox_client

        if not self.get_webhook_list():
            return False, "Configure a screenshot webhook first."
        hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
        if not hwnd or (bound_hwnd is not None and (bound_hwnd != hwnd or not self._remote_input_ready(hwnd))):
            return False, "Roblox window unavailable."
        image = verified_image if verified_image is not None else capture_roblox_client(hwnd)
        if image is None:
            return False, "Roblox window could not be captured."
        if bound_hwnd is not None and not self._remote_input_ready(hwnd):
            return False, "Roblox lost focus during capture."
        images = APPDATA_BASE / "images"
        images.mkdir(parents=True, exist_ok=True)
        path = images / f"remote_screenshot_{time.time_ns()}.png"
        image.save(path)
        if daily_quests:
            self._send_remote_screenshots((str(path),), daily_quests=True)
        else:
            self._send_remote_screenshots((str(path),))
        return True, "Screenshot captured and handed off to the webhook sender. Delivery was not verified."

    def _remote_take_all_screenshots(self):
        from . import multi_instance

        if sys.platform.startswith("linux"):
            return False, "Use /screenshot for the current Roblox window on Linux."
        if not self.config.get("multiple_instances_enabled"):
            return False, "Multiple-Instances is disabled."
        if not self.get_webhook_list():
            return False, "Configure a screenshot webhook first."
        shots = multi_instance.screenshot_all_window_images()
        if not shots:
            return False, "No Roblox windows could be captured."
        self._send_remote_screenshots(tuple(shot["path"] for shot in shots))
        return True, f"Captured {len(shots)} window(s) and handed them off to the webhook sender. Delivery was not verified."

    def _send_remote_screenshots(self, paths, *, daily_quests=False):
        from .config import APPDATA_BASE

        active = getattr(self, "_remote_action_active", None)
        destinations = tuple(self.get_webhook_list()) if callable(active) else None
        sender = self.send_quest_screenshot_webhook if daily_quests else self.send_screen_screenshot_webhook

        def send():
            for path in paths:
                try:
                    sender(path, destinations=destinations, active=active)
                except Exception as error:
                    self.append_log(f"Could not send screenshot: {type(error).__name__}")
                finally:
                    image = Path(path)
                    if (image.parent == APPDATA_BASE / "images"
                            and re.fullmatch(r"remote_screenshot_[0-9]+\.png", image.name)):
                        try:
                            image.unlink(missing_ok=True)
                        except OSError:
                            self.append_log("Could not remove the temporary screenshot.")

        threading.Thread(target=send, name="RemoteScreenshots", daemon=True).start()
