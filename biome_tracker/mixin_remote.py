from collections import deque
from io import BytesIO
import re

from .field_input import select_field_text
from .defaults import DEFAULT_CONFIG
from .diagnostics import redact_log

from .base_support import *

REMOTE_LOG_DEFAULT_LINES = 30

class RemoteMixin:
    # Live state for the panel: True while the Discord gateway is connected.
    _remote_bot_running = False

    # name -> (config key, what it does), for the /toggle command
    REMOTE_TOGGLE_FEATURES = {
        "fishing": ("fishing_mode", "Fishing mode - the macro fishes instead of the normal features"),
        "idle": ("enable_idle_mode", "Idle mode - pause scheduled game actions"),
        "potion": ("enable_potion_crafting", "Potion crafting - crafts potions on a schedule"),
        "reconnect": ("auto_reconnect", "Auto reconnect - rejoins the server after a disconnect"),
        "aura": ("enable_aura_detection", "Aura detection - announces every rolled aura"),
        "record": ("enable_aura_record", "Aura recording - saves rolled auras to a file"),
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
    }
    REMOTE_POP_BIOMES = {
        "autopop_glitched": "GLITCHED", "autopop_cyberspace": "CYBERSPACE", "autopop_dreamspace": "DREAMSPACE",
    }

    # command name -> (config key, panel label, minimum, maximum, decimal places)
    REMOTE_SETTINGS = {
        "jake_interval": ("jake_craft_interval_min", "Jake craft interval (minutes)", 1, 1440, 0),
        "idle_timeout": ("auto_start_idle_minutes", "Idle timeout (minutes)", 1, 1440, 0),
        "fishing_speed": ("fishing_playback_multiplier", "Fishing path multiplier", 1, 2, 2),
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
        pattern = r"[0-9]{1,4}(?:\.[0-9]{1,2})?" if digits else r"[0-9]{1,4}"
        if len(raw) > 8 or not re.fullmatch(pattern, raw):
            raise ValueError(f"{label} must be a {'number (up to two decimals)' if digits else 'whole number'} from {low} to {high}.")
        amount = float(raw) if digits else int(raw)
        if not low <= amount <= high:
            raise ValueError(f"{label} must be from {low} to {high}.")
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
        """The last lines of the macro log, newest last."""
        try:
            from .config import APPDATA_BASE
            path = os.path.join(APPDATA_BASE, "logs", "macro_logs.txt")
            if not os.path.exists(path):
                return []
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                return list(deque((redact_log(line.rstrip("\r\n")) for line in fh if line.strip()), maxlen=count))
        except Exception:
            try:
                log = list(getattr(self, "logs", []) or [])
                return [redact_log(ln) for ln in log[-count:]]
            except Exception:
                return []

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
                        out["Playtime"] = str(datetime.timedelta(seconds=int(value or 0)))
                    except Exception:
                        out["Playtime"] = str(value)
                    continue
                out[str(key).replace("_", " ").title()] = value
            return out
        except Exception:
            return {}

    def get_remote_bot_status(self):
        """Status for the React panel: running now / enabled in config."""
        return {
            "running": bool(getattr(self, "_remote_bot_running", False)
                            and getattr(self, "remote_bot_thread", None)
                            and self.remote_bot_thread.is_alive()),
            "enabled": bool((getattr(self, "config", {}) or {}).get("remote_access_enabled", False)),
        }

    def restart_remote_bot(self):
        """Explicit stop-then-start so the panel button gives a fresh session
        even when the old thread is stuck in a reconnect wait."""
        try:
            self.stop_remote_bot()
            thread = getattr(self, "remote_bot_thread", None)
            if thread and thread.is_alive():
                thread.join(timeout=6)
        except Exception:
            pass
        self.start_remote_bot()
        alive = bool(getattr(self, "remote_bot_thread", None) and self.remote_bot_thread.is_alive())
        return {"success": True, "running": alive}

    def _remote_access_toggle(self):
        self.save_config()
        if self.remote_access_var.get():
            try:
                token = self.remote_bot_token_var.get().strip()
                if token:
                    self.start_remote_bot()
            except Exception:
                pass
        else:
            try:
                self.stop_remote_bot()
            except Exception:
                pass

    def start_remote_bot(self):
        if getattr(self, "remote_bot_thread", None) and self.remote_bot_thread and self.remote_bot_thread.is_alive():
            return
        token = self.remote_bot_token_var.get().strip()
        if not token:
            try:
                messagebox.showwarning("Remote Access", "Please enter a bot token first.")
            except Exception:
                print("[Remote] No bot token provided.")
            return
        try:
            if not self.remote_allowed_user_id_var.get().strip():
                warn = ("[Remote] No allowed Discord user ID set - "
                        "ALL bot commands will be rejected until it is configured.")
                print(warn)
                self.append_log(warn)
        except Exception:
            pass
        self.remote_worker_running = True
        self._remote_stop_event = threading.Event()
        self.remote_bot_thread = threading.Thread(target=self._remote_bot_thread_func, daemon=True)
        self.remote_bot_thread.start()
        print("[Remote] Bot thread started.")
        self.save_config()


    def stop_remote_bot(self):
        try:
            self.remote_worker_running = False
            self._remote_bot_running = False
            event = getattr(self, "_remote_stop_event", None)
            if event is not None:
                event.set()
            if getattr(self, "remote_bot_obj", None):
                try:
                    import asyncio
                    bot_loop = getattr(self.remote_bot_obj, "loop", None)
                    if bot_loop and bot_loop.is_running():
                        # wait for the close, otherwise the loop is torn down
                        # with the task still pending ("Task was destroyed")
                        fut = asyncio.run_coroutine_threadsafe(self.remote_bot_obj.close(), bot_loop)
                        try:
                            fut.result(timeout=15)
                        except Exception:
                            pass
                    else:
                        loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(loop)
                        loop.run_until_complete(self.remote_bot_obj.close())
                        loop.close()
                except Exception:
                    pass
            self.remote_bot_obj = None
            try:
                self.remote_status_label.config(text="Bot: stopped")
            except Exception:
                pass
            # wait for the bot thread to finish its shutdown, otherwise it is
            # still alive while the panel already says "stopped"
            thread = getattr(self, "remote_bot_thread", None)
            if thread and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=6)
        except Exception:
            pass

    def _remote_bot_thread_func(self):
        try:
            token = self.remote_bot_token_var.get().strip()
            stop_event = self._remote_stop_event
            import asyncio
            import discord
            from discord import app_commands

            # Built for discord.py 2.x (app commands / Interaction API).
            # A thin Client subclass keeps the original slash-command surface
            # (/start, /stop, /status, ...) and syncs it with Discord once
            # per login. No message-content or member intents are needed.
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            intents = discord.Intents.default()

            class _RemoteBot(discord.Client):
                def __init__(self, intents):
                    super().__init__(intents=intents)
                    # Plain Client has no built-in command tree — create it
                    # explicitly (unlike commands.Bot, which auto-creates one).
                    self.tree = app_commands.CommandTree(self)

                async def setup_hook(self):
                    try:
                        # Commands are registered PER-GUILD in on_ready (they
                        # appear instantly there). A global tree.sync() here
                        # would ALSO publish the same commands globally, so
                        # every server would show each command TWICE (global +
                        # guild copy). Instead, purge any stale global
                        # commands that older versions registered, then keep
                        # the tree local-only.
                        try:
                            saved = list(self.tree.get_commands(guild=None))
                            # discord.py >= 2.7 made `guild` a REQUIRED
                            # keyword for clear_commands (omit it and the
                            # whole purge is skipped with a TypeError).
                            self.tree.clear_commands(guild=None)
                            await self.tree.sync()  # empty global set -> Discord deletes stale globals
                            for cmd in saved:
                                try:
                                    self.tree.add_command(cmd)
                                except Exception:
                                    pass
                            if saved:
                                purged_msg = (f"[Remote] Purged {len(saved)} stale global command(s); "
                                              f"commands are registered per-server from now on.")
                            else:
                                purged_msg = "[Remote] No stale global commands found — registration is per-server only."
                            print(purged_msg)
                            try:
                                self.append_log(purged_msg)
                            except Exception:
                                pass
                        except Exception as e:
                            cleanup_msg = f"[Remote] Global command cleanup skipped: {e}"
                            print(cleanup_msg)
                            try:
                                self.append_log(cleanup_msg)
                            except Exception:
                                pass
                        return True
                    except Exception as e:
                        print(f"[Remote] Failed to prepare command sync: {e}")
                        return False

            bot = _RemoteBot(intents=intents)
            self.remote_bot_obj = bot

            @bot.event
            async def on_ready():
                self._remote_bot_running = True
                # Global command sync (setup_hook) can take up to an hour to
                # propagate. Per-guild sync makes the commands appear
                # instantly in every server the bot is a member of.
                guild_count = 0
                try:
                    for guild in bot.guilds:
                        try:
                            bot.tree.copy_global_to(guild=guild)
                            await bot.tree.sync(guild=guild)
                            guild_count += 1
                        except Exception:
                            pass
                except Exception:
                    pass
                guild_note = (f"instant-synced in {guild_count} server(s)"
                              if guild_count
                              else "no guilds visible yet — if the bot is in your server, re-invite it with the 'applications.commands' scope")
                success_msg = f"[Remote] Bot online as {bot.user} — slash commands synced, {guild_note} (discord.py {discord.__version__})"
                self.append_log(success_msg)

            @bot.event
            async def on_disconnect():
                self._remote_bot_running = False

            @bot.event
            async def on_resumed():
                self._remote_bot_running = True

            def _check_auth(ctx):
                user = getattr(ctx, "user", None) or getattr(ctx, "author", None)
                user_id = getattr(user, "id", None)
                allowed_id = str(self.config.get("remote_allowed_user_id") or "").strip()
                return bool(user_id and str(user_id) == allowed_id)

            async def _safe_respond(ctx, content, ephemeral=False, embed=None):
                try:
                    if ctx.response.is_done():
                        await ctx.followup.send(content, embed=embed, ephemeral=ephemeral)
                    else:
                        await ctx.response.send_message(content, embed=embed, ephemeral=ephemeral)
                except Exception:
                    try:
                        await ctx.followup.send(content, embed=embed, ephemeral=ephemeral)
                    except Exception:
                        pass

            async def _notice(ctx, title, text, color=0x5865F2, ephemeral=False):
                """Everything the bot says goes out as an embed, plain text
                looks broken next to the rest."""
                embed = discord.Embed(title=title, description=str(text)[:4000], color=color)
                await _safe_respond(ctx, None, embed=embed, ephemeral=ephemeral)

            async def _submit(ctx, name, action, priority=3, *, coalesce=False, control=False):
                if not _check_auth(ctx):
                    await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                    return

                result_style = {
                    "done": ("Command completed", 0x2ECC71),
                    "requested": ("Request accepted", 0x00AAFF),
                    "error": ("Command failed", 0xE67E22),
                    "cancelled": ("Command not run", 0xE67E22),
                    "unknown": ("Command finished", 0x5865F2),
                    "pending": ("Command still pending", 0xE67E22),
                }

                offline = getattr(self, "_offline_watch_active", False)
                waiting = self.reconnecting_state or offline
                if control and (not self.detection_running or (name == "stop" and waiting)):
                    await ctx.response.defer(ephemeral=True)
                    try:
                        result = await asyncio.to_thread(action)
                        status, message = self._remote_command_result(name, result)
                    except Exception as exc:
                        self.error_logging(exc, f"Remote Control: {name}")
                        status, message = "error", "The command failed. See /logs for details."
                    title, color = result_style[status]
                    await _notice(ctx, title, message, color, ephemeral=True)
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
                        pass  # The bot was shut down while the macro was running.

                ok, message = self._schedule_remote_action(
                    name, action, priority=priority, coalesce=coalesce, requires_game=not control, on_result=deliver,
                )
                await _notice(ctx, "Command queued" if ok else "Command unavailable", message,
                              0x00AAFF if ok else 0xFFAA00, ephemeral=True)
                if not ok:
                    result_future.cancel()
                    return

                async def show_result():
                    try:
                        status, detail = await asyncio.wait_for(result_future, timeout=14 * 60)
                    except asyncio.TimeoutError:
                        status, detail = "pending", "No result yet. Check /logs for the eventual outcome."
                    if not _check_auth(ctx):
                        status, detail = "cancelled", "The remote owner changed before the result could be shown."
                    title, color = result_style[status]
                    embed = discord.Embed(title=title, description=f"/{name.replace(':', ' ')}: {detail}"[:4000], color=color)
                    try:
                        await ctx.edit_original_response(embed=embed)
                    except Exception:
                        self.append_log(f"[Remote] Could not update Discord with the result of {name}.")

                # The worker may finish immediately or only at a fishing boundary.
                # Keep the initial reply first and edit it from the Discord loop.
                asyncio.create_task(show_result())

            @bot.tree.command(name="start", description="Start the macro (biome detection)")
            async def start_macro(ctx: discord.Interaction):
                if self.detection_running:
                    if _check_auth(ctx):
                        await _notice(ctx, "Macro already running", "The macro is already running.", ephemeral=True)
                    else:
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                    return
                await _submit(ctx, "start", lambda: self._remote_control("start"), control=True)

            @bot.tree.command(name="stop", description="Stop the macro at the next action boundary")
            async def stop_macro(ctx: discord.Interaction):
                await _submit(ctx, "stop", lambda: self._remote_control("stop"), priority=0, coalesce=True, control=True)

            @bot.tree.command(name="status", description="Show current macro status")
            async def status_macro(ctx: discord.Interaction):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    
                    is_running = getattr(self, "detection_running", False)
                    status_text = "🟢 Running" if is_running else "🔴 Stopped"
                    current_biome = getattr(self, "current_biome", "Unknown") or "None"
                    
                    session_time = "0:00:00"
                    if is_running and getattr(self, "start_time", None):
                        import datetime as dt
                        now = dt.datetime.now()
                        elapsed = int((now - self.start_time).total_seconds()) + getattr(self, "saved_session", 0)
                        session_time = str(dt.timedelta(seconds=elapsed))
                    else:
                        import datetime as dt
                        session_time = str(dt.timedelta(seconds=getattr(self, "saved_session", 0))) if hasattr(self, "saved_session") else "0:00:00"

                    fishing_mode = "✅ On" if self.config.get("fishing_mode", False) else "❌ Off"
                    
                    embed = discord.Embed(title="== Macro Status ==", color=0x00AAFF)
                    embed.add_field(name="Status", value=status_text, inline=True)
                    embed.add_field(name="Current Biome", value=current_biome, inline=True)
                    embed.add_field(name="Session Time", value=session_time, inline=True)
                    embed.add_field(name="Fishing Mode", value=fishing_mode, inline=True)

                    biome_counts = getattr(self, "biome_counts", {})
                    valid_counts = {k: v for k, v in biome_counts.items() if v > 0}
                    if valid_counts:
                        items = sorted(valid_counts.items(), key=lambda x: x[1], reverse=True)
                        lines = []
                        for i in range(0, len(items), 2):
                            left_k, left_v = items[i]
                            left_str = f"{left_k.title():<11}: {left_v:<5}"
                            if i + 1 < len(items):
                                right_k, right_v = items[i+1]
                                right_str = f" |  {right_k.title():<11}: {right_v}"
                            else:
                                right_str = ""
                            lines.append(f"{left_str}{right_str}")
                        counts_str = "```yaml\n" + "\n".join(lines) + "\n```"
                        embed.add_field(name="Biome Counts", value=counts_str, inline=False)
                    else:
                        embed.add_field(name="Biome Counts", value="```\nNone yet.\n```", inline=False)
                    
                    try:
                        from biome_tracker.base_support import current_version
                        embed.set_footer(text=f"EndSol Macro {current_version}")
                    except Exception:
                        pass
                        
                    await ctx.response.send_message(embed=embed)
                except Exception:
                    pass

            @bot.tree.command(name="toggle", description="Turn a macro feature on or off (run without a name to see the list)")
            async def toggle_feature(ctx: discord.Interaction, feature: str = "", state: str = "toggle"):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    # No name -> show every switchable feature with its state.
                    if not str(feature or "").strip():
                        embed = discord.Embed(
                            title="== Switchable Features ==",
                            description=(
                                "Use `/toggle <name> [on|off]` to change one.\n"
                                "Without `on`/`off` the switch flips.\n\n"
                                + self.remote_feature_help()
                            ),
                            color=0x5865F2,
                        )
                        await ctx.response.send_message(embed=embed)
                        return
                    values = {
                        "toggle": None, "": None,
                        "on": True, "true": True, "1": True, "yes": True, "enable": True, "enabled": True,
                        "off": False, "false": False, "0": False, "no": False, "disable": False, "disabled": False,
                    }
                    key = str(feature).strip().lower()
                    requested = str(state).strip().lower()
                    if key not in self.REMOTE_TOGGLE_FEATURES or requested not in values:
                        await _notice(ctx, "Feature switch", "Use /toggle to list features, then choose on, off or toggle.",
                                      0xFFAA00, ephemeral=True)
                        return
                    await _submit(ctx, "toggle", lambda: self.remote_set_feature(key, values[requested]), control=True)
                except Exception:
                    pass

            @bot.tree.command(name="set", description="List, read or change supported macro settings")
            async def set_value(ctx: discord.Interaction, setting: str = "", value: str = ""):
                if not _check_auth(ctx):
                    await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                    return
                name = str(setting).strip().lower()
                raw = str(value).strip()
                if not name:
                    await _notice(ctx, "Macro settings",
                                  "Use `/set setting:<name> value:<number>` to change a setting.\n\n"
                                  + self.remote_settings_help(), ephemeral=True)
                    return
                try:
                    _, current = self.remote_setting_value(name, raw or None)
                except ValueError as exc:
                    await _notice(ctx, "Setting unavailable", str(exc), 0xFFAA00, ephemeral=True)
                    return
                if not raw:
                    await _notice(ctx, "Macro setting", f"{name}: {current}", ephemeral=True)
                    return
                await _submit(ctx, "set", lambda: self.remote_set_value(name, raw), control=True)

            @bot.tree.command(name="logs", description="Send the last lines of the macro log")
            async def show_logs(ctx: discord.Interaction, lines: str = str(REMOTE_LOG_DEFAULT_LINES)):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    try:
                        count = max(1, min(80, int(str(lines).strip() or REMOTE_LOG_DEFAULT_LINES)))
                    except (TypeError, ValueError):
                        count = REMOTE_LOG_DEFAULT_LINES
                    tail = self.remote_log_tail(count)
                    embed = discord.Embed(title=f"== Macro Log (last {len(tail)} lines) ==", color=0x5865F2)
                    body = "\n".join(tail) if tail else "The log is empty."
                    if len(body) > 3800:
                        embed.description = "The requested lines are attached."
                        file = discord.File(BytesIO(body.encode("utf-8")), filename="macro-log.txt")
                        await ctx.response.send_message(embed=embed, file=file, ephemeral=True)
                    else:
                        embed.description = "```\n" + body + "\n```"
                        await ctx.response.send_message(embed=embed, ephemeral=True)
                except Exception:
                    pass

            @bot.tree.command(name="biome", description="Show the current biome and what was rolled")
            async def biome_info(ctx: discord.Interaction):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    embed = discord.Embed(title="== Current Biome ==", color=0x00AAFF)
                    embed.add_field(name="Biome", value=str(getattr(self, "current_biome", "None") or "None"), inline=True)
                    last = getattr(self, "last_aura_found", "") or "None yet"
                    embed.add_field(name="Last Aura", value=str(last), inline=True)
                    running = getattr(self, "detection_running", False)
                    embed.add_field(name="Macro", value="Running" if running else "Stopped", inline=True)
                    counts = {k: v for k, v in (getattr(self, "biome_counts", {}) or {}).items() if v}
                    if counts:
                        rows = sorted(counts.items(), key=lambda x: x[1], reverse=True)
                        lines = [f"{k.title()}: {v}" for k, v in rows]
                        body = "\n".join(lines)
                        if len(body) > 1000:
                            body = body[:1000] + "…"
                        embed.add_field(
                            name=f"Biome Counts ({len(rows)})",
                            value=body,
                            inline=False,
                        )
                    await ctx.response.send_message(embed=embed)
                except Exception:
                    pass

            @bot.tree.command(name="stats", description="Show today's macro stats")
            async def stats_today(ctx: discord.Interaction):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    embed = discord.Embed(title="== Stats ==", color=0x00AAFF)
                    try:
                        stats = self.remote_daily_stats()
                    except Exception:
                        stats = {}
                    if stats:
                        for key, value in stats.items():
                            embed.add_field(name=str(key).replace("_", " ").title(), value=str(value), inline=True)
                    else:
                        embed.description = "No stats collected yet today."
                    await ctx.response.send_message(embed=embed)
                except Exception:
                    pass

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
                    await _notice(ctx, "Rejoin unavailable", "Enable Auto Reconnect first.", 0xFFAA00, ephemeral=True)
                    return
                await _submit(ctx, "rejoin", self._remote_request_rejoin, priority=1, coalesce=True)

            @bot.tree.command(name="help", description="Helping u out with remote access features")
            async def help_cmd(ctx: discord.Interaction, page: int = 1):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    cmds = [*getattr(self, "_help_command_list", []),
                            ("set", "[setting] [value]", "List, read or change supported numeric settings.")]
                    per = 6
                    total = (len(cmds) + per - 1) // per if cmds else 1
                    p = max(1, min(page, total))
                    start = (p - 1) * per
                    end = start + per
                    page_items = cmds[start:end]
                    
                    embed = discord.Embed(title="Remote Access Commands", color=0x5865F2)
                    for cmd in page_items:
                        name = cmd[0] if len(cmd) > 0 else ""
                        usage = cmd[1] if len(cmd) > 1 else ""
                        desc = cmd[2] if len(cmd) > 2 else ""
                        embed.add_field(name=f"/{name} {usage}", value=desc, inline=False)

                    # The switchable features belong to /toggle - listing them
                    # here means nobody has to guess a parameter name.
                    try:
                        chunks = self.remote_feature_chunks()
                        for i, chunk in enumerate(chunks, 1):
                            head = ("Switchable features (for /toggle)"
                                    if len(chunks) == 1 else
                                    f"Switchable features (for /toggle) {i}/{len(chunks)}")
                            embed.add_field(name=head, value=chunk, inline=False)
                    except Exception:
                        pass

                    embed.set_footer(text=f"Page {p}/{total}")
                    await ctx.response.send_message(embed=embed)
                except Exception:
                    pass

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
            ])
            async def screenshot(ctx: discord.Interaction, target: str = None):
                if target == "inventory":
                    await _submit(ctx, "screenshot:inventory", lambda: self._remote_storage_screenshot("inventory"), coalesce=True)
                elif target == "aura":
                    await _submit(ctx, "screenshot:aura", lambda: self._remote_storage_screenshot("aura"), priority=2, coalesce=True)
                else:
                    await _submit(ctx, "screenshot", self.remote_take_and_send_screenshot, priority=0, coalesce=True)

            @bot.tree.command(name="screenshot_all", description="Screenshot every Roblox window in Multi-Instances mode")
            async def screenshot_all(ctx: discord.Interaction):
                if _check_auth(ctx) and not self.config.get("multiple_instances_enabled"):
                    await _notice(ctx, "Multi-Instances disabled", "Enable Multiple-Instances to use /screenshot_all.", 0xFFAA00, ephemeral=True)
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
                await _submit(ctx, "reroll", lambda: self._remote_reroll_quest(quest), priority=6)

            try:
                self.set_title_threadsafe(f"EndSol Macro {current_ver} (Remote bot starting)")
            except Exception:
                pass
            try:
                self.remote_status_label.config(text="Bot: running")
            except Exception:
                pass
            # Resilient connection: transient network errors used to kill the
            # bot thread for good ("the bot turns itself off"). Now it
            # reconnects with a pause until the user turns Remote Access off,
            # or until the error is clearly fatal (bad token / missing intents).
            attempt = 0
            while getattr(self, "remote_worker_running", False):
                try:
                    loop.run_until_complete(bot.start(token))
                    break  # clean stop (close() was called)
                except asyncio.CancelledError:
                    # The user turned Remote Access off - the connection task
                    # gets cancelled. It is a clean stop, not a lost
                    # connection, so nothing is logged as an error.
                    self._remote_bot_running = False
                    break
                except discord.LoginFailure as e:
                    self._remote_bot_running = False
                    print(f"[Remote] Login failed - not retrying: {e}")
                    try:
                        self.error_logging(e, "Remote bot login failed (bad token?)")
                    except Exception:
                        pass
                    break
                except discord.PrivilegedIntentsRequired as e:
                    self._remote_bot_running = False
                    print(f"[Remote] Privileged intents missing - not retrying: {e}")
                    try:
                        self.error_logging(e, "Remote bot needs Message Content / Server Members intents")
                    except Exception:
                        pass
                    break
                except Exception as e:
                    attempt += 1
                    self._remote_bot_running = False
                    wait_s = min(60, 10 * attempt)
                    print(f"[Remote] bot connection lost (attempt {attempt}), retrying in {wait_s}s: {e}")
                    try:
                        self.error_logging(e, "Remote bot connection lost, will retry")
                    except Exception:
                        pass
                    stop_event.wait(wait_s)
            self._remote_bot_running = False
        except Exception as e:
            print(f"[Remote] _remote_bot_thread_func crashed: {e}")
            try:
                self.error_logging(e, "_remote_bot_thread_func crashed")
            except Exception:
                pass
        finally:
            try:
                self.remote_status_label.config(text="Bot: stopped")
            except Exception:
                pass
            self.remote_bot_obj = None
            self.remote_worker_running = False
            # drain what is left on the loop, a closed loop with pending
            # tasks prints "Task was destroyed but it is pending!"
            try:
                import asyncio
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            try:
                loop.close()
            except Exception:
                pass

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
            status = "requested" if name in {"rejoin", "use", "equip_aura", "reroll", "restart"} or name.startswith("screenshot") else "done"
            return status, detail or "The action ran."
        if name in {"start", "restart"}:
            return "requested", "The macro start was requested. Check /status to confirm it is running."
        return "unknown", detail or "The macro has returned from the command, but its result was not verified. See /logs."

    def _schedule_remote_action(self, name, action, *, priority=3, coalesce=False, requires_game=True, on_result=None):
        if not self.detection_running:
            return False, "Start the macro first."
        if (self.reconnecting_state or getattr(self, "_offline_watch_active", False)
                or getattr(self, "_reconnect_in_progress", False)
                or getattr(self, "_fishing_rejoin_requested", False) or getattr(self, "_remote_rejoin_requested", False)):
            return False, "The macro is already waiting for Roblox to reconnect."

        scheduler = self._action_scheduler
        bot_thread = self.remote_bot_thread
        owner_id = self.config.get("remote_allowed_user_id")
        reconnect_generation = getattr(self, "_reconnect_generation", 0)

        def report(status, message):
            if on_result is not None:
                on_result((status, message))

        def run():
            if (not self.remote_worker_running or self.remote_bot_thread is not bot_thread
                    or self.config.get("remote_allowed_user_id") != owner_id or not self.detection_running):
                report("cancelled", "The macro stopped or the remote session changed.")
                return False
            if name == "rejoin" and getattr(self, "_reconnect_generation", 0) != reconnect_generation:
                self.append_log("[Remote] Rejoin skipped: Roblox already went through a reconnect.")
                report("cancelled", "Roblox already reconnected before the queued command.")
                return False
            if requires_game and not self._game_ready_for_actions():
                self.append_log(f"[Remote] {name} skipped: Roblox is not in the game.")
                report("cancelled", "Roblox is not in the game.")
                return False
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

        if on_result is not None:
            run._on_action_discarded = lambda reason: report("cancelled", reason)
        if not scheduler.enqueue_action(run, name=f"remote:{name}", priority=priority, coalesce=coalesce):
            return False, "This action is unavailable in the current mode."
        if self.is_fishing_mode_enabled():
            return True, "Waiting until the catch result is closed or the sale is finished."
        return True, "Waiting for the current action to finish."

    def _remote_control(self, action):
        callback = getattr(self, f"on_remote_{action}", None)
        if not callable(callback):
            return False, "The macro core is not ready."
        result = callback()
        if result is None and action == "stop" and not self.detection_running:
            return True, "The macro stopped."
        return result

    def _remote_close_roblox(self):
        result = self._remote_control("stop")
        if (isinstance(result, tuple) and not result[0]) or (isinstance(result, dict) and result.get("success") is False):
            return result
        self.terminate_roblox_processes()

    def _remote_request_rejoin(self):
        if not self.config.get("auto_reconnect"):
            return False, "Auto Reconnect is disabled."
        if (self.reconnecting_state or getattr(self, "_reconnect_in_progress", False)
                or getattr(self, "_offline_watch_active", False)
                or getattr(self, "_fishing_rejoin_requested", False) or getattr(self, "_remote_rejoin_requested", False)):
            return False, "Roblox is already reconnecting."
        if not self._build_reconnect_deep_links(self.config.get("private_server_link")):
            return False, "Set a private server link before requesting a rejoin."
        self._remote_rejoin_requested = True
        return True, "Server rejoin requested."

    def _remote_check_merchant(self):
        previous = getattr(self, "_fishing_br_sc_override", False)
        fishing = self._action_scheduler.in_fishing_window()
        self._fishing_br_sc_override = previous or fishing
        try:
            self._merchant_teleporter_impl()
            if not getattr(self, "_last_merchant_sequence_ran", False):
                return False, "Merchant teleporter was not used."
            return True
        finally:
            self._fishing_br_sc_override = previous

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
        keys = ("inventory_menu", "items_tab", "search_bar") if target == "inventory" else ("aura_menu", "aura_search_bar")
        if not self._remote_calibration_ready(*keys, "inventory_close_button"):
            return False
        if target == "inventory":
            self.take_inventory_screenshot_now(force=True)
        else:
            self.take_aura_screenshot_now(force=True)

    def _remote_reroll_quest(self, quest):
        if quest not in ("1", "2", "3") or not self._remote_calibration_ready(
            "quest_menu", f"quest{quest}_button", "quest_reroll_button", "inventory_close_button",
        ):
            return False
        self.perform_quest_reroll(quest)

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
            return (self.detection_running and not self.reconnecting_state
                    and self.is_roblox_focused()
                    and (hwnd is None or win32gui.GetForegroundWindow() == hwnd))
        except Exception:
            return False

    def _remote_click(self, hwnd, point):
        return (self._remote_input_ready(hwnd) and self.Global_MouseClick(*point)
                and self._remote_input_ready(hwnd))

    def _remote_type_search(self, hwnd, point, value):
        if not self._remote_click(hwnd, point):
            return False
        if not select_field_text(autoit.send, lambda: self._remote_input_ready(hwnd)):
            return False
        if not self._remote_input_ready(hwnd):
            return False
        autoit.send(value, 1)
        return True

    def remote_use_item(self, item_name, amount):
        item_name = " ".join(str(item_name).split())
        if not item_name or len(item_name) > 150 or not isinstance(amount, int) or amount < 1:
            return False, "Enter an item name and an amount of at least 1."
        if (item_name.casefold() in {"merchant teleporter", "portable crack"}
                and getattr(self, "_jake_full_owns_game", lambda: False)()):
            return False, "This item moves the character away from Jake's Workshop."
        keys = ("inventory_menu", "items_tab", "search_bar", "first_item_inventory_slot_pos",
                "amount_box", "use_button", "inventory_close_button")
        hwnd = self._remote_begin_inventory_action(*keys)
        if not hwnd:
            return False, "Roblox did not take focus or calibration is missing."
        menu, items, search, slot, amount_box, use, close = (self.config[key] for key in keys)
        delay = max(0, int(self.config.get("inventory_click_delay") or 0)) / 1000
        if not self._remote_click(hwnd, menu):
            return False, "Inventory could not be opened safely."
        try:
            time.sleep(0.4 + delay)
            if not self._remote_input_ready(hwnd):
                return False, "Roblox lost focus."
            if not self._remote_click(hwnd, items):
                return False, "The Items tab could not be selected safely."
            time.sleep(0.4 + delay)
            if not self._remote_type_search(hwnd, search, item_name):
                return False, "Item search was interrupted."
            time.sleep(0.65 + delay)
            if not self._remote_input_ready(hwnd):
                return False, "Roblox lost focus."
            if not self._ocr_first_slot_matches(item_name, strict=True):
                self.append_log("[Remote] Item search could not be confirmed.")
                return False, "Item search could not be confirmed."
            if not self._remote_click(hwnd, slot):
                return False, "Item selection was interrupted."
            time.sleep(0.35 + delay)
            if not self._remote_type_search(hwnd, amount_box, str(amount)):
                return False, "Amount entry was interrupted."
            time.sleep(0.2 + delay)
            if not self._remote_click(hwnd, use):
                return False, "The Use action could not be sent safely."
            time.sleep(0.35)
            return True, "Use was sent to Roblox; consumption was not verified."
        finally:
            if self._remote_click(hwnd, close):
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

    def remote_take_and_send_screenshot(self):
        from .config import APPDATA_BASE
        from .coordinates import capture_roblox_client

        if not self.get_webhook_list():
            return False, "Configure a screenshot webhook first."
        hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
        if not hwnd:
            return False, "Roblox window unavailable."
        image = capture_roblox_client(hwnd)
        if image is None:
            return False, "Roblox window could not be captured."
        images = APPDATA_BASE / "images"
        images.mkdir(parents=True, exist_ok=True)
        path = images / f"remote_screenshot_{time.time_ns()}.png"
        image.save(path)
        self._send_remote_screenshots((str(path),))
        return True, "Screenshot captured and handed off to the webhook sender. Delivery was not verified."

    def _remote_take_all_screenshots(self):
        from . import multi_instance

        if not self.config.get("multiple_instances_enabled"):
            return False, "Multiple-Instances is disabled."
        if not self.get_webhook_list():
            return False, "Configure a screenshot webhook first."
        shots = multi_instance.screenshot_all_window_images()
        if not shots:
            return False, "No Roblox windows could be captured."
        self._send_remote_screenshots(tuple(shot["path"] for shot in shots))
        return True, f"Captured {len(shots)} window(s) and handed them off to the webhook sender. Delivery was not verified."

    def _send_remote_screenshots(self, paths):
        def send():
            for path in paths:
                self.send_screen_screenshot_webhook(path)

        threading.Thread(target=send, name="RemoteScreenshots", daemon=True).start()
