"""Rejoin via the player's existing desktop handler; no launcher or account control."""
import re
import time
from urllib.parse import parse_qsl, urlsplit

from biome_tracker.rejoin_schedule import valid_rejoin_destination

from .inputs import autoit
from .x11 import NotReady, bind_client, display, process_alive


def handler():
    from gi.repository import Gio
    app = Gio.AppInfo.get_default_for_uri_scheme("roblox")
    if not app or app.get_id() != "org.vinegarhq.Sober.desktop" or not app.supports_uris():
        raise NotReady("Select Sober as your desktop's roblox:// link handler for rejoining.")
    return app


def game_uri(link):
    # Rebuild from permitted fields. Never pass arbitrary query parameters to another app.
    raw = str(link or "").strip()
    if len(raw) > 2048 or not valid_rejoin_destination(raw):
        return None
    parsed = urlsplit(raw)
    values = {k.lower(): v for k, v in parse_qsl(parsed.query)}
    direct = re.fullmatch(r"roblox://placeID=15532962292&linkCode=([a-z0-9_-]+)", raw, re.I)
    if parsed.path.lower().rstrip("/") in ("/share", "/share_links"):
        code = values.get("code", "")
        if not re.fullmatch(r"[a-z0-9_-]+", code, re.I):
            return None
        return f"roblox://navigation/share_links?code={code}&type=Server"
    code = direct[1] if direct else values.get("privateserverlinkcode", "")
    if re.fullmatch(r"[a-z0-9_-]+", code, re.I):
        return f"roblox://placeID=15532962292&linkCode={code}"
    return None


class Reconnect:
    def _build_reconnect_deep_links(self, link):
        uri = game_uri(link)
        return [uri] if uri else []

    def _scheduled_rejoin_blocker(self):
        blocked = super()._scheduled_rejoin_blocker()
        if blocked:
            return blocked
        try:
            handler()
        except NotReady as error:
            return str(error)
        return ""

    def _watch_reconnect_player(self, since, *, mi_mode):
        if display().one().identity != self._expected_client:
            raise NotReady("The game changed during rejoin. No inputs sent to the replacement.")

    def _check_online(self):
        if not self._launcher_recovery_active():
            return False
        if not self._network_ready_for_reconnect():
            if self._launcher_recovery_active():
                self._enter_offline_mode("Waiting for a stable Roblox connection.")
            return False
        return self._launcher_recovery_active()

    def _wait_until_closed(self, old):
        deadline = time.monotonic() + 30
        while self._launcher_recovery_active() and time.monotonic() < deadline:
            clients = display().games()
            if not clients and not process_alive(old.identity):
                return self._sleep_reconnect_delay(self.RECONNECT_CLOSE_DELAY)
            if clients and (len(clients) != 1 or clients[0].identity != old.identity):
                raise NotReady("The active game changed. A second client was not launched.")
            time.sleep(0.5)
        if self._launcher_recovery_active():
            raise NotReady("The old game window is still open. Close it before trying again.")
        return False

    def _wait_for_session(self, launched):
        deadline = time.monotonic() + 180
        while self._launcher_recovery_active() and time.monotonic() < deadline:
            clients = display().games()
            if len(clients) > 1:
                raise NotReady("Two games are open. EndSol couldn't select a client safely.")
            if clients:
                game = clients[0]
                if game.started < launched - 1:
                    raise NotReady("The old client was reused. No game input sent.")
                if self._expected_client is None:
                    self._expected_client = game.identity
                    self._trace_reconnect(launched, "window", "New Sober window opened.")
                    deadline = max(deadline, time.monotonic() + 60)
                if self._expected_client != game.identity:
                    raise NotReady("The game changed while waiting for the session.")
                if game.visible and self.get_log_created_since(launched):
                    return True
            time.sleep(1)
        if self._launcher_recovery_active():
            if not self._check_online():
                return False
            raise NotReady("No new Sober window and matching game log. Check your private server link.")
        return False

    def _run_reconnect_cycle(self, current_attempt=1):
        from .session import snapshots

        if self._reconnect_in_progress or self._mode_reconnect_is_parked():
            return False
        self._reconnect_in_progress = True
        self._launcher_reconnect_blocked = False
        self.reconnecting_state = True
        try:
            uri = game_uri(self.config.get("private_server_link"))
            if not uri:
                raise NotReady("Set a valid Sol’s RNG private server link first.")
            app = handler()
            if not self._check_online():
                return False
            if self._cancel_changed_schedule():
                return True
            self._scheduled_launch_guard = None
            clients = display().games()
            if clients:
                old = display().one()
                if self._expected_client != old.identity:
                    raise NotReady("The old game window changed. No close request sent.")
                # Don't discard the current game if the destination changed during the network check.
                if game_uri(self.config.get("private_server_link")) != uri:
                    raise NotReady("The server link changed. Roblox was left open.")
                autoit.release_all()
                if not self._launcher_recovery_active():
                    return False
                display().close_game(old)
                if not self._wait_until_closed(old) or not self._check_online():
                    return False
            if display().games() or process_alive(self._expected_client):
                raise NotReady("The game is still running. No second launch sent.")
            self._before_launch = set(snapshots(self.logs_dir))
            self._expected_client = self._latest_log_cache = self._client_state_scan = None
            if not self._launcher_recovery_active():
                return False
            launched = time.time()
            if game_uri(self.config.get("private_server_link")) != uri:
                raise NotReady("The server link changed. No launch request sent.")
            if not app.launch_uris([uri], None):
                raise NotReady("Sober did not accept the private server link.")
            self._trace_reconnect(launched, "dispatch", "Desktop launch request accepted.")
            self.send_webhook_status_async("Rejoining your server.", color=0xffff00)
            if not self._wait_for_session(launched):
                return False
            if not self._launcher_recovery_active():
                return False
            bind_client(self._expected_client)
            if not self._ensure_roblox_window_ready():
                if self._mode_reconnect_is_parked():
                    return False
                raise NotReady("Restore the game window and check its display mode.")
            if not self.reconnect_check_start_button(new_log_since=launched):
                if getattr(self, "_offline_watch_active", False):
                    return False
                raise NotReady("Couldn't confirm Equipped. Check the game and Join Button point.")
            if not self._launcher_recovery_active():
                return False
            self._watch_reconnect_player(launched, mi_mode=False)
            if not self.reconnect_logs_state(new_log_since=launched):
                raise NotReady("Connection lost before rejoin finished.")
            self._resume_timer_after_reconnect()
            self._disconnect_handled = False
            return True
        except NotReady as error:
            if self._launcher_recovery_active():
                return self._stop_launcher_reconnect(str(error))
            return False
        except Exception as error:
            # Gio errors can include the private server link.
            if self._launcher_recovery_active():
                return self._stop_launcher_reconnect(
                    f"Couldn't complete desktop rejoin ({type(error).__name__}).")
            return False
        finally:
            self._join_pending = self._reconnect_in_progress = False
            self._reconnect_trace = None
