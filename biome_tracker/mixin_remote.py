from .base_support import *

class RemoteMixin:
    # Live state for the panel: True while the Discord gateway is connected.
    _remote_bot_running = False

    # name -> (config key, what it does), for the /toggle command
    REMOTE_TOGGLE_FEATURES = {
        "fishing": ("fishing_mode", "Fishing mode - the macro fishes instead of the normal features"),
        "idle": ("enable_idle_mode", "Idle mode - stays in the background, only acts on rare biomes"),
        "potion": ("enable_potion_crafting", "Potion crafting - crafts potions on a schedule"),
        "reconnect": ("auto_reconnect", "Auto reconnect - rejoins the server after a disconnect"),
        "aura": ("enable_aura_detection", "Aura detection - announces every rolled aura"),
        "record": ("enable_aura_record", "Aura recording - saves rolled auras to a file"),
        "obby": ("enable_obby_path", "Obby path - plays the obby route"),
        "snowman": ("enable_snowman_path", "Snowman path - claims the snowman event"),
        "autopop_glitched": ("auto_pop_glitched", "Auto-pop the buffs in Glitched"),
        "autopop_cyberspace": ("auto_pop_cyberspace", "Auto-pop the buffs in Cyberspace"),
        "autopop_dreamspace": ("auto_pop_dreamspace", "Auto-pop the buffs in Dreamspace"),
        "buff_glitched": ("enable_buff_glitched", "Use the luck buffs in Glitched"),
        "roll": ("auto_roll_biome_enabled", "Auto-roll - rolls on its own in the chosen biomes"),
        "failsafe": ("enable_ocr_failsafe", "OCR failsafe - recovers when the game gets stuck"),
        "idle_start": ("auto_start_on_idle", "Auto start - starts the macro after a long idle"),
        "fishing_rejoin": ("fishing_failsafe_rejoin", "Fishing failsafe - rejoins the game after a fishing error"),
        "nonvip": ("non_vip_movement_path", "Non-VIP walking speed - slows the recorded paths down"),
    }

    def remote_feature_list(self) -> list[tuple[str, str, bool]]:
        """(name, description, current state) of every switchable feature."""
        out = []
        for name, (key, desc) in self.REMOTE_TOGGLE_FEATURES.items():
            try:
                state = bool(self.config.get(key, False))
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
        try:
            current = bool(self.config.get(key, False))
        except Exception:
            current = False
        new = (not current) if state is None else bool(state)
        self.config[key] = new
        # Go through the panel's own save path: it applies the hot-swaps
        # (starting/stopping the fishing worker, the potion thread, ...) that a
        # plain config write would skip.
        saved = False
        hook = getattr(self, "on_remote_save_config", None)
        if callable(hook):
            try:
                hook({key: new})
                saved = True
            except Exception:
                saved = False
        if not saved:
            try:
                from .config import save_config as core_save_config
                core_save_config({key: new})
            except Exception:
                pass
        # Some features are read through a ConfigVar - keep it in step.
        var = getattr(self, f"{key}_var", None)
        if var is not None and hasattr(var, "set"):
            try:
                var.set(new)
            except Exception:
                pass
        return True, f"{wanted} is now {'ON' if new else 'OFF'}"

    def remote_log_tail(self, count=20):
        """The last lines of the macro log, newest last."""
        try:
            from .config import APPDATA_BASE
            path = os.path.join(APPDATA_BASE, "logs", "macro_logs.txt")
            if not os.path.exists(path):
                return []
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                lines = fh.read().splitlines()
            return [ln for ln in lines[-count:] if ln.strip()]
        except Exception:
            try:
                log = list(getattr(self, "logs", []) or [])
                return [str(ln) for ln in log[-count:]]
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
        self.remote_bot_thread = threading.Thread(target=self._remote_bot_thread_func, daemon=True)
        self.remote_bot_thread.start()
        print("[Remote] Bot thread started.")
        self.save_config()


    def stop_remote_bot(self):
        try:
            self.remote_worker_running = False
            self._remote_bot_running = False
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
            allowed_id = self.remote_allowed_user_id_var.get().strip()
            try:
                allowed_id_int = int(allowed_id) if allowed_id else None
            except Exception:
                allowed_id_int = None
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
                print(success_msg)
                try:
                    self.append_log(success_msg)
                except Exception:
                    pass

            def _check_auth(ctx):
                user = getattr(ctx, "user", None) or getattr(ctx, "author", None)
                user_id = getattr(user, "id", None)
                # Deny-all by default: without a configured owner ID the bot
                # must not accept commands from ANYONE (it may sit in servers
                # where every member could otherwise drive the macro).
                if not allowed_id_int:
                    return False
                return user_id == allowed_id_int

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

            @bot.tree.command(name="start", description="Start the macro (biome detection)")
            async def start_macro(ctx: discord.Interaction):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    if getattr(self, "on_remote_start", None):
                        self.on_remote_start()
                        embed = discord.Embed(title="Macro Started", description="Biome detection has been started.", color=0x00FF00)
                        await ctx.response.send_message(embed=embed)
                    else:
                        await _notice(ctx, "Not ready", "The macro core is not running yet.", 0xFF0000, ephemeral=True)
                except Exception:
                    pass

            @bot.tree.command(name="stop", description="Stop the macro")
            async def stop_macro(ctx: discord.Interaction):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    if getattr(self, "on_remote_stop", None):
                        self.on_remote_stop()
                        embed = discord.Embed(title="Macro Stopped", description="Biome detection has been stopped.", color=0xFF0000)
                        await ctx.response.send_message(embed=embed)
                    else:
                        await _notice(ctx, "Not ready", "The macro core is not running yet.", 0xFF0000, ephemeral=True)
                except Exception:
                    pass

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
                    want = None
                    low = str(state).strip().lower()
                    if low in ("on", "true", "1", "yes", "enable", "enabled"):
                        want = True
                    elif low in ("off", "false", "0", "no", "disable", "disabled"):
                        want = False
                    ok, message = self.remote_set_feature(feature, want)
                    if not ok:
                        embed = discord.Embed(title="Feature Switch", description=message, color=0xFF0000)
                    else:
                        embed = discord.Embed(
                            title="Feature Switch",
                            description=message,
                            color=0x00FF00 if "ON" in message else 0xFFAA00,
                        )
                    await ctx.response.send_message(embed=embed)
                except Exception:
                    pass

            @bot.tree.command(name="logs", description="Send the last lines of the macro log")
            async def show_logs(ctx: discord.Interaction, lines: str = "20"):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    try:
                        count = max(1, min(80, int(str(lines).strip() or 20)))
                    except (TypeError, ValueError):
                        count = 20
                    tail = self.remote_log_tail(count)
                    embed = discord.Embed(title=f"== Macro Log (last {len(tail)} lines) ==", color=0x5865F2)
                    body = "\n".join(tail) if tail else "The log is empty."
                    if len(body) > 3800:
                        body = "…\n" + body[-3800:]
                    embed.description = "```\n" + body + "\n```"
                    await ctx.response.send_message(embed=embed)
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

            @bot.tree.command(name="restart_macro", description="Stop and start the macro again")
            async def restart_macro(ctx: discord.Interaction):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    embed = discord.Embed(title="Restarting the macro", color=0xFFAA00)
                    await ctx.response.send_message(embed=embed)
                    if getattr(self, "on_remote_stop", None):
                        self.on_remote_stop()
                    import time as _time
                    _time.sleep(3.0)
                    if getattr(self, "on_remote_start", None):
                        self.on_remote_start()
                except Exception:
                    pass

            @bot.tree.command(name="close_roblox_and_stop_macro", description="Kill Roblox process AND stop the macro")
            async def close_roblox_and_stop_macro(ctx: discord.Interaction):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    embed = discord.Embed(title="🛑 Terminating Roblox", description="Stopping the macro and forcefully killing Roblox processes...", color=0xFF0000)
                    await ctx.response.send_message(embed=embed)
                    
                    self.remote_command_queue.put(("__close_roblox__", ""))
                    if getattr(self, "on_remote_stop", None):
                        self.on_remote_stop()
                except Exception:
                    pass

            @bot.tree.command(name="equip_aura", description="Search for and equip an aura by name")
            async def equip_aura(ctx: discord.Interaction, name: str):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                        
                    is_blocked = bool(self._macro_busy_reason(include_remote=False)) or (hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked())
                    if is_blocked:
                        embed = discord.Embed(title="Action Blocked", description=f"Cannot equip **{name}** while the macro is actively running an un-interruptible mode (e.g., Fishing Mode). Please wait for the macro to finish those action.", color=0xFF0000)
                        await ctx.response.send_message(embed=embed, ephemeral=True)
                        return
                        
                    self.remote_command_queue.put(("__equip_aura__", str(name)))
                    embed = discord.Embed(title="Equipping Aura", description=f"Attempting to search and equip **{name}**...", color=0xFFD700)
                    await ctx.response.send_message(embed=embed)
                except Exception:
                    pass

            @bot.tree.command(name="rejoin", description="Close Roblox to force rejoin (requires Auto Reconnect enabled)")
            async def rejoin(ctx: discord.Interaction):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    if not self.config.get("auto_reconnect"):
                        await _notice(ctx, "Rejoin is not available", "Auto Reconnect is disabled. Enable it in the panel to use /rejoin.", 0xFFAA00, ephemeral=True)
                        return
                    self.remote_command_queue.put(("__rejoin__", ""))
                    embed = discord.Embed(title="Rejoining", description="Closing Roblox and forcing a server rejoin...", color=0x00FF00)
                    await ctx.response.send_message(embed=embed)
                except Exception:
                    pass

            @bot.tree.command(name="help", description="Helping u out with remote access features")
            async def help_cmd(ctx: discord.Interaction, page: int = 1):
                try:
                    cmds = getattr(self, "_help_command_list", [])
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
            async def use(ctx: discord.Interaction, item: str, amount: int = 1):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                        
                    is_blocked = bool(self._macro_busy_reason(include_remote=False)) or (hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked())
                    if is_blocked:
                        embed = discord.Embed(title="Action Blocked", description=f"Cannot use items while the macro is actively running an un-interruptible mode (e.g., Fishing Mode). Please wait for the macro to finish those action.", color=0xFF0000)
                        await ctx.response.send_message(embed=embed, ephemeral=True)
                        return
                        
                    self.remote_command_queue.put((str(item), int(amount)))
                    embed = discord.Embed(title="Using Item", description=f"Using **{item}** x{amount}...", color=0x00FF00)
                    await ctx.response.send_message(embed=embed)
                except Exception:
                    try:
                        await _notice(ctx, "Failed", "Something went wrong.", 0xFF0000, ephemeral=True)
                    except Exception:
                        pass

            @bot.tree.command(name="check_merchant", description="Use merchant teleporter and check for merchant")
            async def check_merchant(ctx: discord.Interaction):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    uid = str(time.time()).replace(".", "")
                    self._remote_check_merchant_results[uid] = None
                    await _notice(ctx, "Checking the merchant", "Teleporting to the merchant and looking for it...", 0x00AAFF)
                    self.remote_command_queue.put(("__check_merchant__", uid))
                except Exception:
                    try:
                        await _notice(ctx, "Failed", "Something went wrong.", 0xFF0000, ephemeral=True)
                    except Exception:
                        pass

            @bot.tree.command(name="screenshot", description="Take current ingame screenshot and send to webhooks")
            @app_commands.describe(target="Type of screenshot to take")
            @app_commands.choices(target=[
                app_commands.Choice(name="Fullscreen", value="full"),
                app_commands.Choice(name="Inventory", value="inventory"),
                app_commands.Choice(name="Aura Storage", value="aura"),
            ])
            async def screenshot(ctx: discord.Interaction, target: str = None):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    t = (target or "").strip().lower()
                    if not t or t not in ("full", "inventory", "aura"):
                        t = "full"
                        
                    if t != "full":
                        is_blocked = bool(self._macro_busy_reason(include_remote=False)) or (hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked())
                        if is_blocked:
                            embed = discord.Embed(title="Action Blocked", description=f"Cannot take an **{t}** screenshot while the macro is actively running an un-interruptible mode (e.g., Fishing Mode). Please wait for the macro to finish those action, or request a **Fullscreen** screenshot instead.", color=0xFF0000)
                            await ctx.response.send_message(embed=embed, ephemeral=True)
                            return
                            
                    self.remote_command_queue.put(("__screenshot__", t))
                    labels = {"full": "full screen", "inventory": "inventory", "aura": "aura"}
                    embed = discord.Embed(title="Screenshot Requested", description=f"Taking a **{labels.get(t, t)}** screenshot and sending it to your webhooks...", color=0x00AAFF)
                    await ctx.response.send_message(embed=embed)
                except Exception:
                    try:
                        await _notice(ctx, "Failed", "Something went wrong.", 0xFF0000, ephemeral=True)
                    except Exception:
                        pass

            @bot.tree.command(name="screenshot_all", description="Fullscreen screenshot of EVERY Roblox window (multi-instance only)")
            async def screenshot_all(ctx: discord.Interaction):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    if not bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
                        embed = discord.Embed(
                            title="Multi-Instances Disabled",
                            description="This command requires **Multiple-Instances** mode to be enabled in the macro panel.",
                            color=0xFF0000,
                        )
                        await ctx.response.send_message(embed=embed, ephemeral=True)
                        return
                    self.remote_command_queue.put(("__screenshot_all__", ""))
                    embed = discord.Embed(
                        title="Screenshot Requested",
                        description="Taking a **fullscreen** screenshot of every Roblox window and sending it to your webhooks...",
                        color=0x00AAFF,
                    )
                    await ctx.response.send_message(embed=embed)
                except Exception:
                    try:
                        await _notice(ctx, "Failed", "Something went wrong.", 0xFF0000, ephemeral=True)
                    except Exception:
                        pass

            @bot.tree.command(name="reroll_quest", description="Reroll a selected daily quest")
            @app_commands.describe(quest="Quest to reroll")
            @app_commands.choices(quest=[
                app_commands.Choice(name="Quest 1", value="1"),
                app_commands.Choice(name="Quest 2", value="2"),
                app_commands.Choice(name="Quest 3", value="3"),
            ])
            async def reroll_quest(ctx: discord.Interaction, quest: str):
                try:
                    if not _check_auth(ctx):
                        await _notice(ctx, "Unauthorized", "This bot only answers the owner of the macro.", 0xFF0000, ephemeral=True)
                        return
                    quest_value = str(quest)
                    quest_name = {"1": "Quest 1", "2": "Quest 2", "3": "Quest 3"}.get(quest_value, f"Quest {quest_value}")
                    self.remote_command_queue.put(("__reroll__", quest_value))
                    await _notice(ctx, "Rerolling a quest", f"Rerolling **{quest_name}**...", 0x00AAFF)
                except Exception:
                    try:
                        await _notice(ctx, "Failed", "Something went wrong.", 0xFF0000, ephemeral=True)
                    except Exception:
                        pass

            try:
                self.set_title_threadsafe(f"EndSol Macro {current_ver} (Remote bot starting)")
            except Exception:
                pass
            try:
                self.remote_status_label.config(text="Bot: running")
            except Exception:
                pass
            worker = threading.Thread(target=self._remote_queue_worker, daemon=True)
            worker.start()
            # Resilient connection: transient network errors used to kill the
            # bot thread for good ("the bot turns itself off"). Now it
            # reconnects with a pause until the user turns Remote Access off,
            # or until the error is clearly fatal (bad token / missing intents).
            attempt = 0
            while getattr(self, "remote_worker_running", False):
                self._remote_bot_running = True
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
                    time.sleep(wait_s)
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

    def _remote_queue_worker(self):
        while getattr(self, "remote_worker_running", False):
            try:
                cmd = None
                try:
                    cmd = self.remote_command_queue.get(timeout=1)
                except Exception:
                    continue
                if cmd is None:
                    continue
                item_name, amount = cmd[0], cmd[1]
                if item_name == "__reroll__":
                    if not self.detection_running or self.reconnecting_state:
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                        continue

                    if getattr(self, "_br_sc_running", False) or getattr(self, "_mt_running", False) or getattr(self, "auto_pop_state", False) or getattr(self, "on_auto_merchant_state", False) or (hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked()):
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                        continue

                    def _reroll_action():
                        try:
                            self._remote_running = True
                            try:
                                self.remote_status_label.config(text=f"Bot: rerolling quest {amount}")
                            except Exception:
                                pass
                            try:
                                self.perform_quest_reroll(amount)
                            except Exception:
                                pass
                        finally:
                            self._remote_running = False
                            try:
                                self.remote_status_label.config(text="Bot: running")
                            except Exception:
                                pass

                    try:
                        self._action_scheduler.enqueue_action(_reroll_action, name=f"remote:reroll:{amount}", priority=6)
                    except Exception:
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                    continue

                if item_name == "__check_merchant__":
                    uid = (amount or "")
                    if not self.detection_running or self.reconnecting_state:
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, uid))
                        except Exception:
                            pass
                        continue

                    if getattr(self, "_br_sc_running", False) or getattr(self, "_mt_running", False) or getattr(self, "auto_pop_state", False) or getattr(self, "on_auto_merchant_state", False) or (hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked()):
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, uid))
                        except Exception:
                            pass
                        continue

                    def _check_merchant_action():
                        try:
                            self._remote_running = True
                            try:
                                self.remote_status_label.config(text="Bot: checking merchant")
                            except Exception:
                                pass
                            try:
                                snapshot = {}
                                try:
                                    snapshot = dict(self.last_merchant_sent) if hasattr(self, "last_merchant_sent") else {}
                                except Exception:
                                    snapshot = {}
                                try:
                                    if hasattr(self, "_merchant_teleporter_impl"):
                                        try:
                                            self._merchant_teleporter_impl()
                                        except Exception:
                                            try:
                                                self.use_merchant_teleporter()
                                            except Exception:
                                                pass
                                    else:
                                        try:
                                            self.use_merchant_teleporter()
                                        except Exception:
                                            pass
                                except Exception:
                                    pass
                                found = False
                                try:
                                    if hasattr(self, "last_merchant_sent"):
                                        for k, v in (self.last_merchant_sent.items() if isinstance(self.last_merchant_sent, dict) else []):
                                            if k not in snapshot or snapshot.get(k) != v:
                                                try:
                                                    if isinstance(k, tuple) and len(k) > 1 and k[1] == "ocr":
                                                        found = True
                                                        break
                                                except Exception:
                                                    pass
                                except Exception:
                                    found = False
                                try:
                                    self._remote_check_merchant_results[uid] = True if found else False
                                except Exception:
                                    pass
                            except Exception:
                                try:
                                    self._remote_check_merchant_results[uid] = False
                                except Exception:
                                    pass
                        finally:
                            self._remote_running = False
                            try:
                                self.remote_status_label.config(text="Bot: running")
                            except Exception:
                                pass

                    try:
                        self._action_scheduler.enqueue_action(_check_merchant_action, name=f"remote:check_merchant:{uid}", priority=3)
                    except Exception:
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, uid))
                        except Exception:
                            pass
                    continue

                if item_name == "__close_roblox__":
                    try:
                        if self.check_roblox_procs():
                            self.terminate_roblox_processes()
                    except Exception:
                        pass
                    continue

                if item_name == "__rejoin__":
                    if not self.detection_running or self.reconnecting_state:
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                        continue

                    if getattr(self, "_br_sc_running", False) or getattr(self, "_mt_running", False) or getattr(self, "auto_pop_state", False) or getattr(self, "on_auto_merchant_state", False) or (hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked()):
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                        continue

                    def remote_rejoin_action():
                        try:
                            self._remote_running = True
                            try:
                                self.remote_status_label.config(text="Bot: performing rejoin")
                            except Exception:
                                pass
                            try:
                                if self.check_roblox_procs():
                                    try:
                                        self.terminate_roblox_processes()
                                    except Exception:
                                        pass
                            except Exception:
                                pass
                        finally:
                            self._remote_running = False
                            try:
                                self.remote_status_label.config(text="Bot: running")
                            except Exception:
                                pass

                    try:
                        self._action_scheduler.enqueue_action(remote_rejoin_action, name="remote:rejoin", priority=1)
                    except Exception:
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                    continue

                if item_name == "__screenshot__":
                    if not self.detection_running or self.reconnecting_state:
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                        continue

                    requested = str(amount or "").lower()
                    if requested not in ("full", "inventory", "aura"):
                        requested = "full"

                    if getattr(self, "_br_sc_running", False) or getattr(self, "_mt_running", False) or getattr(self, "auto_pop_state", False) or getattr(self, "on_auto_merchant_state", False) or ((hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked()) and requested != "full"):
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                        continue

                    if requested == "full":
                        def _screenshot_action():
                            try:
                                self._remote_running = True
                                try:
                                    self.remote_status_label.config(text="Bot: taking screenshot")
                                except Exception:
                                    pass
                                try:
                                    self.remote_take_and_send_screenshot()
                                except Exception:
                                    pass
                            finally:
                                self._remote_running = False
                                try:
                                    self.remote_status_label.config(text="Bot: running")
                                except Exception:
                                    pass

                        try:
                            self._action_scheduler.enqueue_action(_screenshot_action, name="remote:screenshot", priority=0)
                        except Exception:
                            try:
                                time.sleep(0.35)
                                self.remote_command_queue.put((item_name, amount))
                            except Exception:
                                pass
                        continue

                    if requested == "inventory":
                        def _inv_action():
                            try:
                                self._remote_running = True
                                try:
                                    self.remote_status_label.config(text="Bot: taking inventory screenshot")
                                except Exception:
                                    pass
                                try:
                                    self.take_inventory_screenshot_now(force=True)
                                except Exception:
                                    pass
                            finally:
                                self._remote_running = False
                                try:
                                    self.remote_status_label.config(text="Bot: running")
                                except Exception:
                                    pass

                        try:
                            self._action_scheduler.enqueue_action(_inv_action, name="remote:screenshot:inventory", priority=3)
                        except Exception:
                            try:
                                time.sleep(0.35)
                                self.remote_command_queue.put((item_name, amount))
                            except Exception:
                                pass
                        continue

                    if requested == "aura":
                        def _aura_action():
                            try:
                                self._remote_running = True
                                try:
                                    self.remote_status_label.config(text="Bot: taking aura screenshot")
                                except Exception:
                                    pass
                                try:
                                    self.take_aura_screenshot_now(force=True)
                                except Exception:
                                    pass
                            finally:
                                self._remote_running = False
                                try:
                                    self.remote_status_label.config(text="Bot: running")
                                except Exception:
                                    pass

                        try:
                            self._action_scheduler.enqueue_action(_aura_action, name="remote:screenshot:aura", priority=2)
                        except Exception:
                            try:
                                time.sleep(0.35)
                                self.remote_command_queue.put((item_name, amount))
                            except Exception:
                                pass
                        continue
                if item_name == "__screenshot_all__":
                    if not bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
                        try:
                            self.send_webhook_status(
                                "Multi-Instances mode is disabled - /screenshot_all requires it to be enabled.",
                                color=0xFF0000,
                            )
                        except Exception:
                            pass
                        continue

                    def _screenshot_all_action():
                        try:
                            self._remote_running = True
                            try:
                                self.remote_status_label.config(text="Bot: multi-window screenshot")
                            except Exception:
                                pass
                            try:
                                from . import multi_instance
                                shots = multi_instance.screenshot_all_window_images()
                                if not shots:
                                    self.send_webhook_status(
                                        "No Roblox windows found for the multi-instance screenshot.",
                                        color=0xFF0000,
                                    )
                                for shot in shots:
                                    try:
                                        self.send_screen_screenshot_webhook(shot["path"])
                                    except Exception:
                                        pass
                                    time.sleep(0.4)
                            except Exception as e:
                                self.error_logging(e, "Error in multi-instance screenshot")
                        finally:
                            self._remote_running = False
                            try:
                                self.remote_status_label.config(text="Bot: running")
                            except Exception:
                                pass

                    try:
                        self._action_scheduler.enqueue_action(_screenshot_all_action, name="remote:screenshot:all", priority=1)
                    except Exception:
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                    continue

                if item_name == "__equip_aura__":
                    aura_name = str(amount)
                    if not self.detection_running or self.reconnecting_state:
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                        continue

                    if getattr(self, "_br_sc_running", False) or getattr(self, "_mt_running", False) or getattr(self, "auto_pop_state", False) or getattr(self, "on_auto_merchant_state", False) or (hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked()):
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                        continue

                    def _equip_aura_action():
                        try:
                            self._remote_running = True
                            try:
                                self.remote_status_label.config(text=f"Bot: equipping {aura_name}")
                            except Exception:
                                pass
                            try:
                                self.remote_equip_aura(aura_name)
                            except Exception:
                                pass
                        finally:
                            self._remote_running = False
                            try:
                                self.remote_status_label.config(text="Bot: running")
                            except Exception:
                                pass

                    try:
                        self._action_scheduler.enqueue_action(_equip_aura_action, name=f"remote:equip_aura:{aura_name}", priority=2)
                    except Exception:
                        try:
                            time.sleep(0.35)
                            self.remote_command_queue.put((item_name, amount))
                        except Exception:
                            pass
                    continue

                if not self.detection_running or self.reconnecting_state:
                    try:
                        time.sleep(0.35)
                        self.remote_command_queue.put((item_name, amount))
                    except Exception:
                        pass
                    continue

                if getattr(self, "_br_sc_running", False) or getattr(self, "_mt_running", False) or getattr(self, "auto_pop_state", False) or getattr(self, "on_auto_merchant_state", False) or (hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked()):
                    try:
                        time.sleep(0.35)
                        self.remote_command_queue.put((item_name, amount))
                    except Exception:
                        pass
                    continue

                def _remote_action():
                    try:
                        self._remote_running = True
                        try:
                            self.remote_status_label.config(text=f"Bot: executing {item_name} x{amount}")
                        except Exception:
                            pass
                        try:
                            self.remote_use_item(item_name, amount)
                        except Exception:
                            pass
                    finally:
                        self._remote_running = False
                        try:
                            self.remote_status_label.config(text="Bot: running")
                        except Exception:
                            pass

                try:
                    self._action_scheduler.enqueue_action(_remote_action, name=f"remote:{item_name}", priority=1)
                except Exception:
                    try:
                        time.sleep(0.35)
                        self.remote_command_queue.put((item_name, amount))
                    except Exception:
                        pass

            except Exception:
                time.sleep(0.2)
                continue

    def remote_use_item(self, item_name, amount):
        if not self.detection_running or self.reconnecting_state:
            return
        inventory_click_delay = int(self.config.get("inventory_click_delay", "0")) / 1000.0
        for _ in range(4):
            if not self.detection_running or self.reconnecting_state:
                return
            self.activate_roblox_window()
            time.sleep(0.35)
        time.sleep(0.57)
        inventory_menu = self.config.get("inventory_menu", [36, 535])
        inventory_close_button = self.config.get("inventory_close_button", [1418, 298])
        items_tab = self.config.get("items_tab", [1272, 329])
        
        self.Global_MouseClick(inventory_menu[0], inventory_menu[1])
        time.sleep(0.22 + inventory_click_delay)
        
        self.Global_MouseClick(items_tab[0], items_tab[1])
        time.sleep(0.23)
        self.Global_MouseClick(items_tab[0], items_tab[1])
        time.sleep(0.23)
        search_bar = self.config.get("search_bar", [855, 358])
        self.Global_MouseClick(search_bar[0], search_bar[1], click=2)
        time.sleep(0.23 + inventory_click_delay)
        try:
            autoit.send(item_name)
        except Exception:
            try:
                keyboard.write(item_name.lower())
            except Exception:
                pass
        time.sleep(0.22 + inventory_click_delay)
        first_item_slot = self.config.get("first_item_inventory_slot_pos", [845, 460])
        self.Global_MouseClick(first_item_slot[0], first_item_slot[1])
        time.sleep(0.27 + inventory_click_delay)
        amount_box = self.config.get("amount_box", [954, 429])
        self.Global_MouseClick(amount_box[0], amount_box[1], click=2)
        time.sleep(0.09 + inventory_click_delay)
        try:
            keyboard.send("ctrl+a")
            time.sleep(0.06 + inventory_click_delay)
            keyboard.send("backspace")
            time.sleep(0.06 + inventory_click_delay)
        except Exception:
            try:
                keyboard.send("backspace")
                time.sleep(0.06 + inventory_click_delay)
            except Exception:
                pass
        try:
            autoit.send(str(amount))
        except Exception:
            try:
                keyboard.write(str(amount))
            except Exception:
                pass
        time.sleep(0.12 + inventory_click_delay)
        use_button = self.config.get("use_button", [995, 498])
        self.Global_MouseClick(use_button[0], use_button[1])
        time.sleep(0.25)
        self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
        time.sleep(0.12)

    def remote_equip_aura(self, aura_name):
        if not self.detection_running or self.reconnecting_state:return
        inventory_click_delay = int(self.config.get("inventory_click_delay", "0")) / 1000.0
        step_delay = 0.67 + inventory_click_delay
        for _ in range(4):
            if not self.detection_running or self.reconnecting_state:return
            self.activate_roblox_window()
            time.sleep(0.35)
        time.sleep(0.57)
        aura_menu = self.config.get("aura_menu", [37, 387])
        if aura_menu and aura_menu[0] > 0: self.Global_MouseClick(aura_menu[0], aura_menu[1])
        time.sleep(step_delay)
        aura_search_bar = self.config.get("aura_search_bar", [834, 364])
        if aura_search_bar and aura_search_bar[0] > 0: self.Global_MouseClick(aura_search_bar[0], aura_search_bar[1])
        time.sleep(step_delay)
        try:
            autoit.send(str(aura_name))
        except Exception:
            try:
                keyboard.write(str(aura_name).lower())
            except Exception:
                pass
        time.sleep(step_delay)
        try:
            keyboard.send("enter")
        except Exception:
            pass
        time.sleep(step_delay)

        first_aura_slot = self.config.get("first_aura_slot_pos", [819, 420])
        if first_aura_slot and first_aura_slot[0] > 0:
            try:
                import pyautogui
                pyautogui.moveTo(first_aura_slot[0], first_aura_slot[1])
                time.sleep(step_delay)
                # Scroll up to ensure we see the first result
                try:
                    autoit.mouse_wheel("up", max(1, int(round(5000 / 120.0))))
                except Exception:
                    pass
                time.sleep(step_delay)
            except Exception:
                pass
            self.Global_MouseClick(first_aura_slot[0], first_aura_slot[1])
        time.sleep(step_delay)
        equip_btn = self.config.get("equip_aura_button", [0, 0])
        if equip_btn and equip_btn[0] > 0:
            self.Global_MouseClick(equip_btn[0], equip_btn[1])
        time.sleep(step_delay)
        inventory_close_button = self.config.get("inventory_close_button", [1418, 298])
        if inventory_close_button and inventory_close_button[0] > 0:
            self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
        time.sleep(0.12)

    def remote_take_and_send_screenshot(self):
        try:
            if not self.detection_running or self.reconnecting_state:
                return
            for _ in range(4):
                if not self.detection_running or self.reconnecting_state:
                    return
                self.activate_roblox_window()
                time.sleep(0.35)
            time.sleep(0.5)
            try:
                screenshot_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "EndSolMacro", "images")
                os.makedirs(screenshot_dir, exist_ok=True)
                filename = os.path.join(screenshot_dir, f"remote_screenshot_{int(time.time())}.png")
                img = pyautogui.screenshot()
                img.save(filename)
                self.send_screen_screenshot_webhook(filename)
            except Exception as e:
                self.error_logging(e, "Error taking/sending remote screenshot")
        except Exception:
            pass
