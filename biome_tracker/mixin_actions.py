import asyncio
from .windows_process import in_runtime_session
from .field_input import replace_field_text
from .base_support import *
from .defaults import DEFAULT_CONFIG, DEFAULT_GAME_LOAD_SECONDS, detailed_log_enabled, normalize_game_load_seconds
from .config import IMAGES_DIR
from .rejoin_schedule import rejoin_uri, schedule_key, valid_rejoin_destination
from .coordinates import get_client_rect_screen, screenshot_region, valid_client_point, valid_client_region
from .merchant import (
    MERCHANT_ALERT_COOLDOWN, advance_merchant_dialogue, exchange_progress, exchange_selection, merchant_arrivals, merchant_dialogue_name, merchant_item_name,
    merchant_item_title_region, merchant_point_configured, new_merchant_arrival, stock_title,
)
import math
import numpy as np
from PIL import Image

class ActionsMixin:
    def initialize_paths_and_files(self):
        try:
            paths_folder = os.path.join(os.getcwd(), "paths")
            os.makedirs(paths_folder, exist_ok=True)

            try:
                from biome_tracker.config import get_base_path
                import shutil
                source_paths = os.path.join(str(getattr(sys, "_MEIPASS", None) or get_base_path()), "paths")
            except Exception:
                source_paths = None

            from .config import GITHUB_RAW_BASE
            base_url = GITHUB_RAW_BASE + "/paths/"
            for filename in ["obby.json", "eden.json"]:
                file_path = os.path.join(paths_folder, filename)
                if not os.path.exists(file_path):
                    if source_paths and os.path.exists(os.path.join(source_paths, filename)):
                        try:
                            shutil.copy2(os.path.join(source_paths, filename), file_path)
                            self.append_log(f"Copied {filename} from local workspace")
                            continue
                        except Exception:
                            pass
                    try:
                        response = safe_get(base_url + filename, timeout=5)
                        response.raise_for_status()
                        open(file_path, "w", encoding="utf-8").write(response.text)
                        self.append_log(f"Downloaded {filename}")
                    except Exception as e:
                        self.error_logging(e, f"Failed to download {filename}")
        except Exception as e:
            self.error_logging(e, "Error in initialize_paths_and_files")

    def _safe_type_text(self, text, *, ready=None, whole=False):
        return send_game_text(text, paste=bool(self.config.get("azerty_mode")), ready=ready, whole=whole)

    def extract_text_winocr(self, region, *, screenshot=None, preserve_lines=False, language="en", failure="", scale=3):
        try:
            if screenshot is None:
                hwnd = win32gui.GetForegroundWindow()
                if not self.is_roblox_focused() or not valid_client_region(region, get_client_rect_screen(hwnd)):
                    return failure
                screenshot = screenshot_region(region)
                if hwnd != win32gui.GetForegroundWindow():
                    return failure
            pil_image = screenshot.convert("RGB")

            ocr_lock = getattr(self, "_easyocr_lock", None)
            if ocr_lock is None:
                ocr_lock = threading.Lock()
                self._easyocr_lock = ocr_lock

            with ocr_lock:
                try:
                    w, h = pil_image.size
                    image_ocr = pil_image.resize((w * scale, h * scale), Image.BICUBIC)
                    loop = asyncio.new_event_loop()
                    try:
                        result = loop.run_until_complete(winocr.recognize_pil(image_ocr, language))
                    finally:
                        loop.close()

                    if result and result.text:
                        raw = "\n".join(line.text for line in result.lines) if preserve_lines else result.text
                        return (raw if language != "en" else "".join(c for c in raw if ord(c) < 128)).strip()
                    return ""
                except ImportError:
                    if not getattr(self, "_winocr_missing_logged", False):
                        self._winocr_missing_logged = True
                        self.append_log("[WinOCR] winocr not installed.")
                except Exception as winocr_err:
                    if language == "en" and not getattr(self, "_winocr_error_logged", False):
                        self._winocr_error_logged = True
                        self.append_log(f"[WinOCR] Failed: {winocr_err}")

                return failure

        except Exception as e:
            try:
                self.error_logging(e, "Error extracting text with WinOCR")
            except (UnicodeEncodeError, UnicodeDecodeError):
                self.error_logging(e, "Error extracting text with WinOCR (unicode)")
            return failure

    def load_notice_tab(self):
        from .config import GITHUB_RAW_BASE
        url = GITHUB_RAW_BASE + "/assets/noticetabcontents.txt"
        data = ""
        try:
            r = safe_get(url, timeout=10)
            r.raise_for_status()
            data = r.text
        except Exception as e:
            print(f"Error loading noticetabcontents.txt from {url}: {e}")
            self.error_logging(e, f"Error loading noticetabcontents.txt from {url}")

        return data

    def _capture_game_for_notification(self):
        from .coordinates import capture_roblox_client

        window = self._preferred_main_hwnd(self._find_roblox_hwnds())
        image = capture_roblox_client(window)
        if image is None:
            raise RuntimeError("Roblox client could not be captured.")
        return image

    def is_roblox_focused(self):
        try:
            hwnd = win32gui.GetForegroundWindow()
            return (self._roblox_input_ready(hwnd)
                    and hwnd == self._preferred_main_hwnd(self._find_roblox_hwnds()))
        except Exception:
            return False

    def _owned_window_close_visible(self, point):
        from .coordinates import get_client_rect_screen, valid_client_point
        from .calibration_detection import button_probe_region

        hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
        if not hwnd or win32gui.GetForegroundWindow() != hwnd:
            return False
        rect = get_client_rect_screen(hwnd)
        if not valid_client_point(point, rect):
            return False
        x, y, w, h = button_probe_region("inventory_close_button", point)
        left, top = max(x, rect[0]), max(y, rect[1])
        right, bottom = min(x + w, rect[0] + rect[2]), min(y + h, rect[1] + rect[3])
        text = self.extract_text_winocr((left, top, right - left, bottom - top), preserve_lines=True, failure=None)
        if text is None:
            return None
        return (any(re.fullmatch(r"[\W_]*(?:x|close)[\W_]*", line, re.I) for line in text.splitlines())
                and win32gui.GetForegroundWindow() == hwnd)

    def _owns_fishing_callback(self):
        return bool(getattr(self, "_fishing_br_sc_override", False) and
                    getattr(self, "_fishing_input_owner", None) == threading.get_ident())

    def _fishing_item_allowed(self):
        check = getattr(self, "_fishing_input_active", None)
        return (not check or check()) and self.current_biome not in ("GLITCHED", "DREAMSPACE", "CYBERSPACE")

    def _is_fishing_blocked(self) -> bool:
        try:
            scheduler = getattr(self, "_action_scheduler", None)
            fishing_window = getattr(scheduler, "in_fishing_window", None)
            return (
                bool(self.is_fishing_mode_enabled())
                and not (callable(fishing_window) and fishing_window())
                and not self._owns_fishing_callback()
                and not bool(self.config.get("enable_idle_mode", False))
            ) or bool((getattr(self, "_eden_running", False) or getattr(self, "_potion_thread_active", False)))
        except Exception:
            return False

    def _sleep_with_cancel(self, seconds: float, poll: float = 0.05) -> bool:
        end = time.monotonic() + max(0.0, float(seconds))
        while time.monotonic() < end:
            if (not self.detection_running
                    or self._is_fishing_blocked()
                    or bool(getattr(self, "auto_pop_state", False))):
                return False
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(poll, remaining))
        return (self.detection_running
                and not self._is_fishing_blocked()
                and not bool(getattr(self, "auto_pop_state", False))
                and self.is_roblox_focused())

    def daily_event_check_loop(self):
        """Claim Sol's Daily Check-In right after the daily reset.

        The reset happens at 00:00 UTC (= 03:00 MSK). All waiting is
        computed in UTC so the schedule is correct on any PC; user-facing
        log lines show the local PC time instead of a hardcoded timezone.
        """
        while getattr(self, "detection_running", False):
            try:
                if self.config.get("enable_idle_mode", False) or not self.config.get("collect_daily_event_checkin", False):
                    time.sleep(10)
                    continue

                # Wait until 00:00 UTC (the game's daily reset)
                now_utc = datetime.now(timezone.utc)
                target = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
                if target <= now_utc:
                    # Already past 00:00 UTC today — check if already claimed
                    today = now_utc.strftime("%Y-%m-%d")
                    if self.config.get("daily_event_claimed_date", "") == today:
                        # Already claimed today, wait until tomorrow's reset
                        target = target + timedelta(days=1)
                    elif (now_utc - target).total_seconds() <= 3600:
                        # First hour after 03:00: claim now and retry every
                        # 10 minutes — one OCR miss (Sol's RNG font) must not
                        # lose the day, but retrying must not be endless.
                        # Retries are cheap (the OCR check returns before any
                        # click) and stop automatically once the claim
                        # succeeds (daily_event_claimed_date is set).
                        self._action_scheduler.enqueue_action(
                            self._claim_daily_event_checkin,
                            name="daily_event_checkin",
                            priority=3,
                            coalesce=True,
                        )
                        target = now_utc + timedelta(minutes=10)
                    else:
                        # More than an hour of retries — give up and wait for
                        # the next 00:00 UTC reset.
                        target = target + timedelta(days=1)

                wait_seconds = max(1, (target - now_utc).total_seconds())
                # Show the schedule in the PC's local time (no hardcoded MSK).
                target_local = target.astimezone()
                if wait_seconds < 3600:
                    print(f"[DailyEvent] Next check-in at {target_local.strftime('%H:%M')} (local PC time; reset at 00:00 UTC). Retrying in {max(1, int(wait_seconds / 60))} min...", flush=True)
                else:
                    print(f"[DailyEvent] Next check-in at {target_local.strftime('%H:%M')} (local PC time; reset at 00:00 UTC). Waiting {wait_seconds/3600:.1f}h...", flush=True)

                # Sleep in small chunks so we can stop quickly
                while wait_seconds > 0:
                    if not getattr(self, "detection_running", False):
                        return
                    chunk = min(wait_seconds, 30)
                    time.sleep(chunk)
                    wait_seconds -= chunk

                # It's 00:00 UTC (reset time) — check if already claimed
                today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                if self.config.get("daily_event_claimed_date", "") == today:
                    time.sleep(60)
                    continue

                # Queue the claim (does not interrupt active actions)
                self._action_scheduler.enqueue_action(
                    self._claim_daily_event_checkin,
                    name="daily_event_checkin",
                    priority=3,
                    coalesce=True,
                )
                # Give the claim time to finish, then let the loop schedule
                # the next 10-minute retry (retries are capped to the first
                # hour after 03:00 by the branch above).
                for _ in range(20):
                    if not getattr(self, "detection_running", False):
                        break
                    time.sleep(30)

            except Exception as e:
                self.error_logging(e, "Error in daily_event_check_loop")
                time.sleep(30)

    def _claim_daily_event_checkin(self, manual: bool = False):
        """Run one Daily Rewards claim attempt. Returns a result dict."""
        try:
            if not getattr(self, "detection_running", False):
                return {"success": False, "reason": "Macro is not started — press Start first."}
            if not manual:
                if not self.config.get("collect_daily_event_checkin", False):
                    return {"success": False, "reason": "Daily Rewards automation is disabled."}
                today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                if self.config.get("daily_event_claimed_date") == today:
                    return {"success": False, "reason": "Daily Rewards already claimed today."}
            # The claim clicks the popup and steals focus; on the loading
            # screen or the menu there is nothing to claim.
            if not self._game_ready_for_actions():
                return {"success": False, "reason": "The client is not in the game yet (loading screen or menu)."}
            check_btn = self.config.get("daily_event_check_button", [0, 0])
            close_btn = self.config.get("daily_event_close_button", [0, 0])
            popup_region = self.config.get("daily_event_popup_region", [0, 0, 0, 0])
            if not (isinstance(popup_region, (list, tuple)) and len(popup_region) == 4 and all(int(v) > 0 for v in popup_region[2:])):
                self.append_log("[Daily Check-In] Daily Rewards OCR region is not calibrated; skipping.")
                return {"success": False, "reason": "Daily Rewards OCR region is not calibrated (Macro Calibrations)."}
            if not self.activate_roblox_window():
                return {"success": False, "reason": "The Roblox window is not ready."}

            def _popup_visible():
                text = self.extract_text_winocr(tuple(int(v) for v in popup_region)).lower()
                normalized = " ".join(text.replace("\n", " ").split())
                # Sol's RNG renders this popup in its custom font: OCR reads
                # the title as e.g. "noily Rewords" - "Rewards" often becomes
                # "Rewords" (e->o). Accept both spellings ("reward" /
                # "reword"), which also covers "Daily Rewards" / bare
                # "Rewards".
                ok = "reward" in normalized or "reword" in normalized
                return ok, text

            visible, popup_text = _popup_visible()
            if not visible:
                self.append_log(f"[Daily Check-In] Rewards popup not detected; OCR='{popup_text}'")
                return {
                    "success": False,
                    "reason": ("Rewards popup not detected (already claimed today, wrong OCR region, "
                               "or the session stayed online through the reset - the game shows the "
                               "popup on join)."),
                    "ocr": popup_text[:200],
                }

            # Claim + verification loop. A sudden cutscene or a lag spike can
            # swallow the click, so after claiming, the popup region is OCR'd
            # AGAIN: if the Rewards text is still detected, the claim is
            # retried once (with a settle wait for the cutscene to pass). If
            # it is STILL detected after the retry, this attempt is skipped
            # with a log line - the scheduler retries in ~10 minutes instead
            # of marking the day as claimed.
            for attempt in (1, 2):
                if attempt == 2:
                    # A cutscene may still be playing over the popup - let it
                    # finish before clicking again. Plain sleep on purpose:
                    # once the popup is open nothing may cancel this flow
                    # between the claim and the close click.
                    time.sleep(4.0)
                    still_visible, popup_text = _popup_visible()
                    if not still_visible:
                        # The first claim landed late and the popup closed
                        # itself - that is a success, not a failure.
                        self.config["daily_event_claimed_date"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                        self.save_config()
                        self.append_log("[Daily Check-In] Daily Check-In claimed and popup closed.")
                        return {
                            "success": True,
                            "message": "Daily Rewards claimed and popup closed.",
                            "claimed_date": self.config["daily_event_claimed_date"],
                        }
                self.Global_MouseClick(check_btn[0], check_btn[1])
                # Claim -> close must be atomic: plain sleeps, no cancellable
                # gap. A cancellable gap here used to abort right after the
                # claim click (fishing / auto-pop / Eden flags) and leave the
                # popup open with the reward already collected.
                time.sleep(0.6)
                self.Global_MouseClick(close_btn[0], close_btn[1])
                time.sleep(2.0)
                still_visible, verify_text = _popup_visible()
                if not still_visible:
                    # Store the UTC date so the marker matches the reset
                    # window (00:00 UTC) used by daily_event_check_loop.
                    self.config["daily_event_claimed_date"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                    self.save_config()
                    self.append_log("[Daily Check-In] Daily Check-In claimed and popup closed."
                                    + (" (verified on retry)" if attempt == 2 else ""))
                    return {
                        "success": True,
                        "message": "Daily Rewards claimed and popup closed.",
                        "claimed_date": self.config["daily_event_claimed_date"],
                    }
                self.append_log(f"[Daily Check-In] Attempt {attempt}: popup still detected after claiming "
                                f"(OCR='{verify_text[:120]}')")

            # Both attempts failed - skip WITHOUT marking the day claimed.
            self.append_log("[Daily Check-In] Claim failed verification twice - skipping this attempt. "
                            "The macro will retry in ~10 minutes.")
            return {
                "success": False,
                "reason": "Rewards popup still detected after two claim attempts (cutscene or wrong calibration).",
                "ocr": popup_text[:200],
            }
        except Exception as e:
            self.error_logging(e, "Error claiming Daily Check-In")
            return {"success": False, "reason": f"Claim error: {e}"}

    def update_theme(self, theme_name):
        self.root.style.theme_use(theme_name)
        self.config["selected_theme"] = theme_name
        self.save_config()

    def _get_update_api_url(self):
        return os.environ.get("ENDSOL_UPDATE_API_URL", "")

    def _normalize_version(self, value):
        try:
            v = str(value or "").strip().lower()
            if v.startswith("v"):
                v = v[1:]
            return v
        except Exception:
            return ""

    def _is_same_version(self, a, b):
        return self._normalize_version(a) == self._normalize_version(b)

    @staticmethod
    def _release_order(tag):
        import re
        # A fix follows its base release; hotfix and fix are aliases.
        match = re.fullmatch(r"v?(\d{1,8})\.(\d{1,8})\.(\d{1,8})(?:-(?:hotfix|fix)(?:[-.]?(\d{1,8}))?)?",
                             str(tag or "").strip(), flags=re.IGNORECASE | re.ASCII)
        if not match:
            return None
        major, minor, patch, revision = match.groups()
        fixed = "-" in match.group()
        return int(major), int(minor), int(patch), fixed, int(revision or (1 if fixed else 0))

    def _can_offer_release(self, tag):
        candidate = self._release_order(tag)
        installed = [self._release_order(current_ver), self._release_order(current_release_tag)]
        if candidate is None or any(order is None for order in installed):
            return False
        # Earlier builds saved the tag before the new EXE even started.
        return candidate > max(installed)

    def _available_update(self):
        release = self._fetch_latest_release()
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            return None
        tag = str(release.get("tag_name") or "").strip()
        if not self._can_offer_release(tag):
            return None
        _, url = self._pick_update_exe_asset(release)
        return {"version": tag, "url": url} if url else None

    def _mark_release_applied(self, version):
        """Remember the release tag that was just installed."""
        if not version:
            return
        try:
            cfg = getattr(self, "config", None)
            if not isinstance(cfg, dict):
                return
            if self._normalize_version(cfg.get("last_applied_release")) == \
                    self._normalize_version(version):
                return
            cfg["last_applied_release"] = str(version)
            self.save_config()
        except Exception as e:
            print(f"Could not store the applied release tag: {e}")

    def _fetch_latest_release(self):
        try:
            from urllib.parse import urlparse

            url = self._get_update_api_url()
            if not url:
                return None
            endpoint = urlparse(url)
            if endpoint.scheme != "https" or not endpoint.hostname:
                raise ValueError("Update metadata requires HTTPS")
            response = safe_get(url, timeout=12, verify=True, allow_redirects=False)
            response.raise_for_status()
            if response.status_code != 200:
                return None
            payload = response.json()
            if isinstance(payload, dict):
                return payload
        except Exception as e:
            print(f"Failed to fetch latest release metadata: {e}")
        return None

    def _pick_update_exe_asset(self, release_payload):
        assets = release_payload.get("assets", []) if isinstance(release_payload, dict) else []
        if not isinstance(assets, list):
            return "", ""

        candidates = {}
        for asset in assets:
            if not isinstance(asset, dict) or asset.get("state", "uploaded") != "uploaded":
                continue
            name = str(asset.get("name") or "").strip()
            url = str(asset.get("browser_download_url") or "").strip()
            if name and url:
                candidates.setdefault(name.casefold(), []).append((name, url))

        for expected in ("endsolmacro.exe", "endsol macro.exe", "endsol_macro.exe", "endsol-macro.exe"):
            matches = candidates.get(expected, [])
            if len(matches) == 1:
                return matches[0]
            if matches:
                return "", ""
        return "", ""

    def _spawn_detached_exe(self, exe_path, extra_args=None):
        try:
            cmd = [os.path.abspath(exe_path)]
            if extra_args:
                cmd.extend([str(x) for x in extra_args])

            creationflags = 0
            creationflags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            creationflags |= getattr(subprocess, "DETACHED_PROCESS", 0)
            subprocess.Popen(
                cmd,
                creationflags=creationflags,
                close_fds=True,
                env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
            )
            return True
        except Exception as e:
            print(f"Failed to spawn detached EXE: {e}")
            return False

    def _validate_update_download_url(self, download_url):
        from urllib.parse import urlparse
        parsed = urlparse(str(download_url or "").strip())
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("Update downloads require an HTTPS URL")
        if not str(parsed.path).lower().endswith(".exe"):
            raise ValueError("Update asset must be an EXE")
        # Host allowlist: the downloaded EXE is executed on this machine, so
        # only GitHub's release CDN (or the host that serves the update
        # metadata itself, for a custom self-hosted update API) is accepted.
        host = (parsed.hostname or "").lower()
        allowed_hosts = {
            "github.com", "objects.githubusercontent.com",
            "raw.githubusercontent.com", "api.github.com",
            "release-assets.githubusercontent.com",
        }
        try:
            from urllib.parse import urlparse as _urlparse
            api_host = (_urlparse(self._get_update_api_url()).hostname or "").lower()
        except Exception:
            api_host = ""
        if api_host:
            allowed_hosts.add(api_host)
        if host not in allowed_hosts:
            raise ValueError(f"Update host not allowed: {host}")
        return parsed.geturl()

    def _expected_update_sha256(self, download_url):
        """Require a SHA-256 digest for the selected asset in the current release."""
        release = self._fetch_latest_release()
        if not isinstance(release, dict):
            raise RuntimeError("Could not verify update metadata. Try again when GitHub is reachable.")
        assets = release.get("assets", [])
        if not isinstance(assets, list) or not assets:
            raise RuntimeError("The current release does not list any update assets.")
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            if str(asset.get("browser_download_url", "")).strip() != str(download_url).strip():
                continue
            digest = str(asset.get("digest") or asset.get("sha256") or "").strip().lower()
            if digest.startswith("sha256:"):
                digest = digest.split(":", 1)[1]
            if digest and len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
                return digest
            raise RuntimeError("The current release does not publish a valid SHA-256 digest for this update.")
        raise RuntimeError("Update asset is not listed in the current release metadata")

    def _verify_download_sha256(self, file_path, expected_sha256):
        if not expected_sha256:
            raise RuntimeError("An update SHA-256 digest is required.")
        import hashlib
        hasher = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 256), b""):
                hasher.update(chunk)
        actual = hasher.hexdigest()
        if actual != str(expected_sha256).lower():
            try:
                os.remove(file_path)
            except Exception:
                pass
            raise RuntimeError("Downloaded update failed sha256 verification")

    def _download_and_stage_exe_update(self, download_url, asset_name="EndSolMacro.exe", version=""):
        download_url = self._validate_update_download_url(download_url)
        expected_sha256 = self._expected_update_sha256(download_url)
        if not getattr(sys, "frozen", False):
            return False

        current_dir = os.path.dirname(os.path.abspath(sys.executable))
        import tempfile
        with tempfile.NamedTemporaryFile(dir=current_dir, prefix="EndSolMacro-update-",
                                         suffix=".exe", delete=False) as staged:
            temp_exe = staged.name
        try:
            response = safe_get(download_url, timeout=120, stream=True, verify=True)
            try:
                response.raise_for_status()
                with open(temp_exe, "wb") as f:
                    for chunk in response.iter_content(chunk_size=1024 * 256):
                        if chunk:
                            f.write(chunk)
            finally:
                response.close()
            if os.path.getsize(temp_exe) <= 0:
                raise RuntimeError("Downloaded update file is empty")
            self._verify_download_sha256(temp_exe, expected_sha256)
            args = [
                "--endsol-finalize-update",
                "--endsol-target", os.path.join(current_dir, "EndSolMacro.exe"),
                "--endsol-old-pid", str(os.getpid()),
            ]
            if not self._spawn_detached_exe(temp_exe, args):
                raise RuntimeError("Failed to launch downloaded update executable")
            return True
        except Exception:
            try:
                os.remove(temp_exe)
            except OSError:
                pass
            raise

    def _is_pid_alive(self, pid):
        try:
            pid_i = int(pid)
            if pid_i <= 0:
                return False
            proc = psutil.Process(pid_i)
            return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
        except Exception:
            return False

    def maybe_self_rename_to_canonical_exe(self, canonical_target="EndSolMacro.exe", old_pid=None):
        import shutil
        import tempfile

        if not getattr(sys, "frozen", False) or not old_pid or old_pid <= 0 or old_pid == os.getpid():
            return False
        current = os.path.abspath(sys.executable)
        folder, name = os.path.split(current)
        target = os.path.join(folder, "EndSolMacro.exe")
        requested = os.path.abspath(os.path.join(folder, canonical_target))
        if os.path.normcase(requested) != os.path.normcase(target):
            return False
        # The previous updater always used EndSolMacro1.exe.
        if name.lower() != "endsolmacro1.exe" and not (
                name.lower().startswith("endsolmacro-update-") and name.lower().endswith(".exe")):
            return False

        deadline = time.monotonic() + 120.0
        backup_dir = backup = None
        try:
            while time.monotonic() < deadline:
                if self._is_pid_alive(old_pid):
                    time.sleep(0.2)
                    continue
                if backup is None and os.path.exists(target):
                    backup_dir = tempfile.mkdtemp(dir=folder, prefix=".endsol-")
                    backup = os.path.join(backup_dir, "previous.exe")
                    try:
                        os.link(target, backup)
                    except OSError:
                        shutil.copyfile(target, backup)
                try:
                    os.replace(current, target)
                    break
                except OSError:
                    time.sleep(0.25)
            else:
                print("Timed out replacing EndSolMacro.exe. The previous file was left in place.")
                return False

            if self._spawn_detached_exe(target, ["--endsol-old-pid", str(os.getpid())]):
                return True
            if backup:
                try:
                    os.replace(target, current)
                    os.replace(backup, target)
                except OSError:
                    print(f"Could not restore the previous EXE. Saved at {backup}")
                    backup_dir = None
                    raise
            return False
        except Exception as e:
            print(f"Failed to finalize update: {e}")
            return False
        finally:
            if backup_dir:
                shutil.rmtree(backup_dir, ignore_errors=True)

    def _download_exe_to_folder(self, download_url, target_dir, asset_name="EndSolMacro.exe"):
        download_url = self._validate_update_download_url(download_url)
        expected_sha256 = self._expected_update_sha256(download_url)
        os.makedirs(target_dir, exist_ok=True)

        base_name = os.path.basename(str(asset_name or "").strip()) or "EndSolMacro.exe"
        if not base_name.lower().endswith(".exe"):
            base_name += ".exe"

        target_path = os.path.join(target_dir, base_name)
        if os.path.exists(target_path):
            stem, ext = os.path.splitext(base_name)
            target_path = os.path.join(target_dir, f"{stem}_downloaded{ext}")

        response = safe_get(download_url, timeout=120, stream=True, verify=True)
        response.raise_for_status()

        with open(target_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)

        if not os.path.exists(target_path) or os.path.getsize(target_path) <= 0:
            raise RuntimeError("Downloaded update file is empty")

        self._verify_download_sha256(target_path, expected_sha256)

        return target_path

    def apply_startup_auto_update(self):
        try:
            if not getattr(sys, "frozen", False):
                return False

            update = self._available_update()
            if not update:
                return False
            print("Downloading EndSol Macro update...")
            if self._download_and_stage_exe_update(update["url"], version=update["version"]):
                print(f"Update {update['version']} downloaded. Restarting into the new executable...")
                return True
            return False
        except Exception as e:
            print(f"Startup auto-update failed: {e}")
            return False

    def check_for_updates(self):
        try:
            update = self._available_update()
            callback = getattr(self, "on_update_available", None)
            if update and callable(callback):
                callback(update["version"], update["url"])
        except Exception as e:
            print(f"Failed to check for updates: {e}")

    def download_and_apply_update(self, download_url, version=""):
        try:
            # Recheck the selected release when the confirmation button is pressed.
            update = self._available_update()
            if not update or update["url"] != download_url or not self._is_same_version(update["version"], version):
                if hasattr(self, "on_update_status") and callable(self.on_update_status):
                    self.on_update_status("failed")
                return False

            if hasattr(self, "on_update_status") and callable(self.on_update_status):
                self.on_update_status("downloading")

            guessed_name = os.path.basename(str(download_url).split("?", 1)[0]) or "EndSolMacro.exe"
            if getattr(sys, "frozen", False):
                if not self._download_and_stage_exe_update(download_url, asset_name=guessed_name,
                                                           version=version):
                    raise RuntimeError("The update could not be staged")

                if hasattr(self, "on_update_status") and callable(self.on_update_status):
                    self.on_update_status("done|restarting")

                # allow status callback to flush before terminating process
                time.sleep(0.25)
                os._exit(0)
            else:
                try:
                    base_dir = os.path.dirname(os.path.abspath(__file__))
                    project_root = os.path.dirname(base_dir)
                except Exception:
                    project_root = os.getcwd()

                downloaded_path = self._download_exe_to_folder(
                    download_url,
                    project_root,
                    asset_name=guessed_name,
                )

                if hasattr(self, "on_update_status") and callable(self.on_update_status):
                    self.on_update_status(f"done|{os.path.basename(downloaded_path)}")
                return True
        except Exception as e:
            print(f"Failed to download/apply update: {e}")
            if hasattr(self, "on_update_status") and callable(self.on_update_status):
                self.on_update_status("failed")
            return False


    def take_inventory_screenshot_now(self, force=False):
        try:
            # force=True is used by the remote /screenshot command so the
            # screenshot works even when the periodic inventory screenshot
            # toggle is disabled in settings.
            if not force:
                if not getattr(self, "periodical_inventory_var", None) or not self.periodical_inventory_var.get():
                    return
                if self.config.get("enable_idle_mode", False):
                    return
            if not self.check_roblox_procs():
                return
            if self._macro_busy_reason(include_scheduler=False, exclude="remote action"):
                return

            if not self.activate_roblox_window():
                return
            time.sleep(1.4)
            if not self.is_roblox_focused():
                return

            search_bar = self.config.get("search_bar", DEFAULT_CONFIG["search_bar"])
            inventory_menu = self.config.get("inventory_menu", DEFAULT_CONFIG["inventory_menu"])
            items_tab = self.config.get("items_tab", DEFAULT_CONFIG["items_tab"])
            inventory_close_button = self.config.get("inventory_close_button", DEFAULT_CONFIG["inventory_close_button"])
            if inventory_menu and inventory_menu[0]:
                try:
                    autoit.mouse_click("left", inventory_menu[0], inventory_menu[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(inventory_menu[0], inventory_menu[1])
                    except Exception:
                        pass
                time.sleep(0.35)
            if items_tab and items_tab[0]:
                try:
                    autoit.mouse_click("left", items_tab[0], items_tab[1], 1, speed=3)
                    time.sleep(1)
                    autoit.mouse_click("left", search_bar[0], search_bar[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(items_tab[0], items_tab[1])
                    except Exception:
                        pass
                time.sleep(0.35)
            try:
                screenshot_dir = str(IMAGES_DIR)
                os.makedirs(screenshot_dir, exist_ok=True)
                filename = os.path.join(screenshot_dir, f"inventory_screenshot_{int(time.time())}.png")
                img = self._capture_game_for_notification()
                img.save(filename)
                if force:
                    threading.Thread(target=self.send_inventory_screenshot_webhook, args=(filename,), daemon=True).start()
                else:
                    self.send_inventory_screenshot_webhook(filename)
                self.last_inventory_screenshot_time = datetime.now()
            except Exception as e:
                self.error_logging(e, "Error taking/sending forced inventory screenshot")
            try:
                if inventory_close_button and inventory_close_button[0]:
                    try:
                        autoit.mouse_click("left", inventory_close_button[0], inventory_close_button[1], 1, speed=3)
                    except Exception:
                        try:
                            self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
                        except Exception:
                            pass
                    time.sleep(0.22)
            except Exception as e:
                self.error_logging(e, "Error while closing inventory after forced screenshot")
        except Exception as e:
            self.error_logging(e, "Error in take_inventory_screenshot_now")
            
    def perform_glitched_enable_buff(self):
        try:
            if not self.config.get("enable_buff_glitched", False):
                return
            if self.config.get("enable_idle_mode", False):
                return
            if getattr(self, "enable_potion_crafting_var", None) and self.enable_potion_crafting_var.get(): return
            menu = self.config.get("glitched_menu_button", [0, 0])
            buff_enable = self.config.get("glitched_buff_enable_button", [0, 0])
            settings = self.config.get("glitched_settings_button", [0, 0])
            for _ in range(4):
                if not self.detection_running or self.reconnecting_state:
                    return
                self.activate_roblox_window()
                time.sleep(0.15)
            if menu and menu[0]:
                self.Global_MouseClick(menu[0], menu[1])
                time.sleep(0.67)
            if settings and settings[0]:
                self.Global_MouseClick(settings[0], settings[1])
                time.sleep(0.67)
            if buff_enable and buff_enable[0]:
                self.Global_MouseClick(buff_enable[0], buff_enable[1])
                time.sleep(0.67)
        except Exception as e:
            self.error_logging(e, "Error in perform_glitched_enable_buff")

    def _reset_on_rare_impl(self, target_biome=None):
        try:
            if self.config.get("enable_idle_mode", False):
                return
            if target_biome is not None and self.current_biome != target_biome:
                return
            if not self.detection_running or self.reconnecting_state:
                return
            # Esc / R / Enter reset the CHARACTER, so it must be in the game;
            # on the menu the same keys do nothing useful.
            if not self._game_ready_for_actions():
                return
            if getattr(self, "_potion_thread_active", False): return
            for _ in range(4):
                if not self.detection_running or (target_biome is not None and self.current_biome != target_biome):
                    return
                self.activate_roblox_window()
                time.sleep(0.15)
            # A rare-biome reset MUST land on a properly sized, focused
            # client: if Roblox restarted small / minimized / in the wrong
            # window mode, fix it before sending Esc / R / Enter.
            if not self.ensure_roblox_window_state(reason="rare biome reset"):
                return False
            if target_biome is not None and self.current_biome != target_biome:
                return
            # Extra settle between the reset keys: on low-FPS clients the
            # Esc menu / reset prompt renders late and a fast R / Enter
            # lands on nothing.
            keyboard.press_and_release('esc')
            time.sleep(0.6)
            if not self.is_roblox_focused():
                return False
            keyboard.press_and_release('r')
            time.sleep(0.6)
            if not self.is_roblox_focused():
                return False
            keyboard.press_and_release('enter')
            return True
        except Exception as e:
            self.error_logging(e, "Error resetting for a rare biome")
        return False

    def _send_embeds_to_all(self, embeds):
        urls = self.get_webhook_list()
        if not urls:
            return
        payload = {"embeds": embeds}
        for url in urls:
            try:
                safe_post(url, json=payload, timeout=5)
            except Exception:
                pass


    def _perform_quest_claim_sequence_impl(self):
        opened = False
        key = None
        generation = None
        close = None

        def bound():
            return (bool(key) and self.detection_running and not self.reconnecting_state
                    and self._game_ready_for_actions() and self._input_session_key() == key
                    and generation == (getattr(self, "_detection_gen", None), getattr(self, "_reconnect_generation", None)))

        def active():
            return (bound() and not self.config.get("enable_idle_mode", False)
                    and self.auto_claim_quests_var.get() and not self._biome_action_pending())

        def click(point):
            return active() and self.Global_MouseClick(*point, expected_hwnd=key[0], before_click=active)

        def wait(seconds):
            return self._merchant_wait(seconds, lambda: not active()) and active()

        try:
            if not self.detection_running or self.config.get("enable_idle_mode", False):
                return
            if self._is_fishing_blocked() or self._macro_busy_reason(include_scheduler=False):
                return
            if not getattr(self, "auto_claim_quests_var", None) or not self.auto_claim_quests_var.get():
                return
            if self._potion_owns_game() or not self.check_roblox_procs() or not self._game_ready_for_actions():
                return
            if not self.activate_roblox_window():
                return
            key = self._input_session_key()
            if not key:
                return
            generation = (getattr(self, "_detection_gen", None), getattr(self, "_reconnect_generation", None))
            points = [self.config.get(k, DEFAULT_CONFIG[k]) for k in (
                "quest_menu", "quest1_button", "quest2_button", "quest3_button",
                "claim_quest_button", "inventory_close_button")]
            if not all(valid_client_point(point, key[3]) for point in points):
                return
            menu, q1, q2, q3, claim_btn, close = points
            if not click(menu):
                return
            opened = True
            if self.is_fishing_mode_enabled():
                ActionsMixin._remember_fishing_panel(self, close, key)
            if not wait(1.0):
                return

            try:
                screenshot_dir = str(IMAGES_DIR)
                os.makedirs(screenshot_dir, exist_ok=True)
                filename = os.path.join(screenshot_dir, f"quest_screenshot_{int(time.time())}.png")
                img = self._capture_game_for_notification()
                if active() and img is not None:
                    img.save(filename)
                    threading.Thread(target=self.send_quest_screenshot_webhook,
                                     args=(filename,), daemon=True).start()
            except Exception as e:
                self.error_logging(e, "Error taking/sending quest screenshot")

            if not wait(0.5):
                return
            for quest in (q1, q2, q3):
                if not click(quest) or not wait(0.5) or not click(claim_btn) or not wait(0.5):
                    return
            return True

        except Exception as e:
            self.error_logging(e, "Error in _perform_quest_claim_sequence_impl")
        finally:
            if opened and bound() and self.Global_MouseClick(*close, expected_hwnd=key[0], before_click=bound):
                if tuple(getattr(self, "_fishing_panel_pending", ()) or ()) == tuple(close):
                    self._fishing_panel_pending = self._fishing_panel_owner = None
                self._merchant_wait(0.3, lambda: not bound())

    def obby_path_loop(self):
        ensure_english_layout_silent()
        try:
            if self.config.get("enable_idle_mode", False):
                return
            if getattr(self, "enable_potion_crafting_var", None) and self.enable_potion_crafting_var.get(): return
        except Exception as e:
            self.error_logging(e, "Error in obby_path_loop")

        while self.detection_running:
            try:
                if self.is_fishing_mode_enabled():
                    time.sleep(2)
                    continue
                if not getattr(self, "enable_obby_var", None) or not self.enable_obby_var.get():
                    time.sleep(2)
                    continue

                try:
                    interval_min = float(self.obby_claim_interval_var.get())
                except Exception:
                    interval_min = 15.0

                if (datetime.now() - self.last_obby_claim) < timedelta(minutes=interval_min):
                    time.sleep(2)
                    continue

                if ((getattr(self, "_eden_running", False) or getattr(self, "_potion_thread_active", False)) or
                    getattr(self, "_br_sc_running", False) or
                    getattr(self, "_mt_running", False) or
                    getattr(self, "auto_pop_state", False) or
                    getattr(self, "on_auto_merchant_state", False) or
                    getattr(self, "config", {}).get("enable_potion_crafting", False) or
                    self._macro_busy_reason(for_queue=True)):
                    time.sleep(2)
                    continue

                # The obby starts with movement input from the island; on the
                # loading screen or the menu it would walk into nothing.
                if not self._game_ready_for_actions():
                    time.sleep(2)
                    continue

                self._action_scheduler.enqueue_action(
                    self._perform_obby_path_sequence_impl,
                    name="obby_path",
                    priority=0
                )

                self.last_obby_claim = datetime.now()

            except Exception as e:
                self.error_logging(e, "Error in obby_path_loop")
            time.sleep(1)

    def _perform_obby_path_sequence_impl(self):
        try:
            if self._is_fishing_blocked():
                return
            if not getattr(self, "enable_obby_var", None) or not self.enable_obby_var.get():
                return
            if not self.check_roblox_procs():
                return
            if not self._game_ready_for_actions():
                return

            self._obby_running = True

            print("[Obby] Activating Roblox...")

            for _ in range(4):
                if not self.detection_running or self._is_fishing_blocked() or self.auto_pop_state:
                    self._obby_running = False
                    return
                self.activate_roblox_window()
                if not self._sleep_with_cancel(0.15):
                    self._obby_running = False
                    return

            # 2. Reset Character
            print("[Obby] Resetting Character...")
            keyboard.press_and_release('esc')
            if not self._sleep_with_cancel(0.6):
                return
            keyboard.press_and_release('r')
            if not self._sleep_with_cancel(0.6):
                return
            keyboard.press_and_release('enter')
            if not self._sleep_with_cancel(6):
                return

            if not self.detection_running or self._is_fishing_blocked() or self.auto_pop_state:
                return

            # 3. Close chat and then click Collection Buttons
            self.close_chat_if_open()

            if not self._sleep_with_cancel(0.2): return
            collections_button = self.config.get("collections_button", [0, 0])
            if collections_button and collections_button[0]:
                try:
                    autoit.mouse_click("left", collections_button[0], collections_button[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(collections_button[0], collections_button[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.3):
                    return

            exit_collections_button = self.config.get("exit_collections_button", [0, 0])
            if exit_collections_button and exit_collections_button[0]:
                try:
                    autoit.mouse_click("left", exit_collections_button[0], exit_collections_button[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(exit_collections_button[0], exit_collections_button[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.3):
                    return

            if not self.detection_running or self._is_fishing_blocked() or self.auto_pop_state:
                return

            # 4. Camera Adjustment
            if not self._drag_roblox_camera(exit_collections_button, self._sleep_with_cancel, 0.1):
                return
            try:
                autoit.send("{I down}")
            except Exception:
                pass
            if not self._sleep_with_cancel(4.0):
                try: autoit.send("{I up}")
                except: pass
                return
            try:
                autoit.send("{I up}")
            except Exception:
                pass
            if not self._sleep_with_cancel(0.3):
                return

            try:
                autoit.send("{O down}")
            except Exception:
                pass
            if not self._sleep_with_cancel(0.85):
                try: autoit.send("{O up}")
                except: pass
                return
            try:
                autoit.send("{O up}")
            except Exception:
                pass
            if not self._sleep_with_cancel(0.3):
                return

            # 4.5 Equip Float Aura if enabled
            use_float_aura = self.config.get("use_float_aura", False)
            if use_float_aura:
                aura_name = self.config.get("float_aura_name", "").strip()
                if aura_name:
                    # Check if already equipped to avoid unequip loop
                    current_aura = getattr(self, "last_aura_found", None)
                    if current_aura and current_aura == aura_name:
                        print(f"[Obby] Float Aura '{aura_name}' already equipped. Skipping.")
                    else:
                        print(f"[Obby] Equipping Float Aura: {aura_name}")
                        inventory_click_delay = int(self.config.get("inventory_click_delay", "0")) / 1000.0
                        aura_menu = self.config.get("aura_menu", [0, 0])
                        search_bar = self.config.get(
                            "aura_search_bar",
                            self.config.get("search_bar", [0, 0]),
                        )
                        close_btn = self.config.get("inventory_close_button", [0, 0])

                        if aura_menu and any(aura_menu):
                            hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())

                            def aura_input_ready():
                                return (self.detection_running and not self.reconnecting_state
                                        and not self.auto_pop_state and not self._is_fishing_blocked())

                            if not self._ensure_chat_closed_for_aura(hwnd=hwnd, can_input=aura_input_ready):
                                return
                            if not self.Global_MouseClick(*aura_menu, before_click=aura_input_ready, expected_hwnd=hwnd):
                                return
                            if not self._sleep_with_cancel(0.7 + inventory_click_delay):
                                return

                            if search_bar and any(search_bar) and self.Global_MouseClick(search_bar[0], search_bar[1]):
                                if not self._sleep_with_cancel(0.5 + inventory_click_delay):
                                    return
                                try:
                                    self._safe_type_text(aura_name)
                                except Exception:
                                    try:
                                        self._safe_type_text(aura_name.lower())
                                    except Exception:
                                        pass
                                if not self._sleep_with_cancel(0.8 + inventory_click_delay):
                                    return

                                first_aura_slot = self.config.get("first_aura_slot_pos", [0, 0])
                                if first_aura_slot and any(first_aura_slot):
                                    self.Global_MouseClick(first_aura_slot[0], first_aura_slot[1])
                                    if not self._sleep_with_cancel(0.5 + inventory_click_delay):
                                        return

                                    # Click "Equip" button
                                    equip_btn = self.config.get("equip_aura_button", [0, 0])
                                    if equip_btn and any(equip_btn):
                                        self.Global_MouseClick(equip_btn[0], equip_btn[1])
                                        if not self._sleep_with_cancel(0.3 + inventory_click_delay):
                                            return

                            if close_btn and any(close_btn):
                                self.Global_MouseClick(close_btn[0], close_btn[1])
                                if not self._sleep_with_cancel(0.5 + inventory_click_delay):
                                    return

            if not self.detection_running or self._is_fishing_blocked() or self.auto_pop_state:
                return

            # 5. Run Obby recording file (custom path takes priority)
            obby_file = None
            try:
                from .custom_path_manager import load_path_for_feature_meta, resolve_walk_multiplier
                custom_events, custom_meta = load_path_for_feature_meta("obby")
                if custom_events:
                    print("[Obby] Using custom path for obby.")
                    non_vip_now = bool(self.config.get("non_vip_movement_path", False))
                    eff = resolve_walk_multiplier(custom_meta, non_vip_now)
                    # Legacy paths (no walk-speed stamp) keep the old
                    # behavior: stretch when Non-VIP mode is on.
                    walk_mult = eff if eff is not None else (1.22 if non_vip_now else 1.0)
                    self._run_obby_events(custom_events, walk_mult=walk_mult)
                    return
            except Exception:
                pass
            obby_file = os.path.join(os.getcwd(), "paths", "obby.json")
            if os.path.exists(obby_file):
                print("[Obby] Starting obby macro playback...")
                self._run_obby_macro(obby_file)
            else:
                print("[Obby] Macro file not found: " + obby_file)

        except Exception as e:
            self.error_logging(e, "Error in _perform_obby_path_sequence_impl")
        finally:
            self._obby_running = False

    def _macro_busy_reason(self, include_scheduler: bool = True, include_remote: bool = True,
                           exclude: str = "", *, for_queue: bool = False) -> str:
        """Name of the feature currently driving the game's mouse/keyboard,
        or "" when the macro is free. Single source of truth used by the
        direct-run loops (potion crafting, Eden, Obby, auto-pop, items,
        remote commands) and by the scheduler-run sessions (Memory Match,
        Quest Board) so their click sequences never overlap.

        include_scheduler=False is for code that ALREADY runs inside a
        scheduled action (its own _action_active bit would otherwise match).
        include_remote=False lets remote commands QUEUE behind a running
        remote action instead of being rejected by it.
        """
        jake_crafting = getattr(self, "_jake_crafting", False)
        if for_queue and jake_crafting:
            include_scheduler = False
        mm_hold_active = getattr(self, "_mm_hold_active", None)
        mm_hold = bool(callable(mm_hold_active) and mm_hold_active())
        checks = (
            ("application restarting", getattr(self, "_app_restart_committed", False)),
            ("reconnecting", getattr(self, "reconnecting_state", False)),
            ("auto-pop", getattr(self, "auto_pop_state", False)),
            ("auto merchant", getattr(self, "on_auto_merchant_state", False)),
            ("Eden", getattr(self, "_eden_running", False)),
            ("potion crafting", getattr(self, "_potion_thread_active", False)),
            ("Jake crafting", jake_crafting and not for_queue),
            ("obby path", getattr(self, "_obby_running", False)),
            ("BR/SC sequence", getattr(self, "_br_sc_running", False)),
            ("merchant teleporter", getattr(self, "_mt_running", False)),
            ("portable crack", getattr(self, "_portable_crack_running", False)),
            ("remote action", getattr(self, "_remote_running", False)),
            ("Memory Match", getattr(self, "_mm_session_active", False)),
            ("Memory Match pending", mm_hold and not for_queue),
            ("custom path", getattr(self, "_custom_path_running", False)),
        )
        for name, busy in checks:
            if busy:
                if name == exclude:
                    continue
                if name == "remote action" and not include_remote:
                    continue
                return name
        if include_scheduler:
            scheduler = getattr(self, "_action_scheduler", None)
            if scheduler is not None:
                try:
                    if scheduler._action_active.is_set():
                        return "scheduled action"
                    if scheduler.biome_action_pending():
                        return "biome action pending"
                except Exception:
                    pass
        return ""

    def _biome_action_pending(self):
        scheduler = getattr(self, "_action_scheduler", None)
        return bool(scheduler and scheduler.biome_action_pending())

    def _potion_yield_pending(self):
        scheduler = getattr(self, "_action_scheduler", None)
        return bool(self.config.get("enable_idle_mode", False)
                    or getattr(self, "_app_restart_requested", False)
                    or getattr(self, "_scheduled_rejoin_requested", False)
                    or getattr(self, "_remote_rejoin_requested", False)
                    or (scheduler and (scheduler.biome_action_pending()
                                  or (self.config.get("potion_occupancy") != "partial"
                                      and scheduler.action_queued("secondary_antiafk")))))

    def _queue_due_custom_paths(self, *, fishing=False):
        from .custom_path_manager import list_triggered_paths

        if self.is_fishing_mode_enabled() != fishing or not self.detection_running:
            return
        now = time.monotonic()
        started = getattr(self, "_cp_started_at", now)
        last_run = self.__dict__.setdefault("_cp_last_run", {})
        fired = self.__dict__.setdefault("_cp_biome_fired", {})
        biome = canonical_biome_name(getattr(self, "current_biome", ""))
        for path in list_triggered_paths():
            path_id = path["id"]
            interval = path["interval_min"]
            target = canonical_biome_name(path["biome"])
            due = interval > 0 and now - last_run.get(path_id, started) >= interval * 60
            if target != biome:
                fired.pop(path_id, None)
            if fishing:
                if not (path["during_fishing"] and due):
                    continue
            elif not due and (not target or target != biome or fired.get(path_id) == biome):
                continue
            self._action_scheduler.enqueue_action(
                lambda pid=path_id: self._run_custom_path(pid, scheduled=True),
                name=f"custom_path_{path_id}", priority=8, coalesce=True,
            )

    def custom_paths_loop(self):
        self._cp_started_at = time.monotonic()
        self._cp_last_run = {}
        self._cp_biome_fired = {}
        while self.detection_running:
            try:
                if (not self.is_fishing_mode_enabled() and not self._macro_busy_reason(for_queue=True)
                        and not self.config.get("enable_potion_crafting", False)):
                    self._queue_due_custom_paths()
            except Exception as e:
                self.error_logging(e, "Error in custom_paths_loop")
            time.sleep(3)

    def _run_custom_path(self, path_id, *, scheduled=False):
        from .custom_path_manager import get_custom_path, refit_path_events, resolve_walk_multiplier

        data = get_custom_path(path_id, refit=False)
        if not data or not data["events"]:
            return
        meta = data.get("meta") or {}
        if not meta.get("enabled", True) or self._is_fishing_blocked():
            return
        if self._macro_busy_reason(include_scheduler=False) or not self._game_ready_for_actions():
            return
        now = time.monotonic()
        biome = canonical_biome_name(getattr(self, "current_biome", ""))
        trigger = meta.get("trigger") or {}
        last_run = self.__dict__.setdefault("_cp_last_run", {})
        fired = self.__dict__.setdefault("_cp_biome_fired", {})
        target = canonical_biome_name(trigger.get("biome") or "")
        if scheduled:
            if meta.get("feature") or not trigger.get("enabled"):
                return
            interval = float(trigger.get("interval_min") or 0)
            start = getattr(self, "_cp_started_at", now)
            due = interval > 0 and now - last_run.get(path_id, start) >= interval * 60
            if self.is_fishing_mode_enabled():
                if not trigger.get("during_fishing") or not due:
                    return
            elif not due and (not target or target != biome or fired.get(path_id) == biome):
                return

        if not self.activate_roblox_window():
            return
        hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
        rect = get_client_rect_screen(hwnd) if hwnd else None
        if not rect or win32gui.GetForegroundWindow() != hwnd:
            return

        self._custom_path_running = True
        if scheduled:
            last_run[path_id] = now
            if target and target == biome:
                fired[path_id] = biome
        try:
            nonvip = bool(self.config.get("non_vip_movement_path", False))
            walk = resolve_walk_multiplier(meta, nonvip) or (1.22 if nonvip else 1.0)
            events = refit_path_events(data["events"], meta, current=rect)
            worked = self._replay_focused_path(events, hwnd, rect, walk)
            label = meta.get("label") or path_id
            self.append_log(f"[CustomFunctions] {label}: {'finished' if worked else 'stopped'}.")
        finally:
            self._custom_path_running = False

    def _replay_focused_path(self, events, hwnd, rect, walk_multiplier):
        from .custom_path_manager import replay_custom_events

        def can_run():
            return (self.detection_running and not self.reconnecting_state
                    and self._roblox_input_ready(hwnd)
                    and get_client_rect_screen(hwnd) == rect)

        return can_run() and replay_custom_events(events, rect, can_run, walk_multiplier)

    def _run_obby_macro(self, json_file_path):
        try:
            with open(json_file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            self.error_logging(e, f"Failed to load obby macro from {json_file_path}")
            return

        if isinstance(data, dict) and "events" in data:
            all_events = data["events"]
        elif isinstance(data, list):
            all_events = data
        else:
            print("[Obby] obby.json has unexpected format. Skipping.")
            return

        _ALLOWED_KEYS = {"w", "a", "s", "d", "space"}
        events = [
            e for e in all_events
            if e.get("type") in ("key_down", "key_up") and e.get("key", "").lower() in _ALLOWED_KEYS
        ]
        if not events:
            print("[Obby] No movement events found in obby.json.")
            return

        events.sort(key=lambda ev: ev.get("t", 0.0))
        _KEY_MAP = {"space": "SPACE", "enter": "ENTER", "esc": "ESC", "shift": "SHIFT"}

        def _to_autoit(k):
            norm = k.strip().lower()
            mapped = _KEY_MAP.get(norm)
            if mapped:
                return mapped
            if len(norm) == 1 and norm.isalpha():
                return norm.upper()
            return norm.upper()

        def _key_down(k):
            token = _to_autoit(k)
            if token:
                autoit.send(f"{{{token} down}}")

        def _key_up(k):
            token = _to_autoit(k)
            if token:
                autoit.send(f"{{{token} up}}")

        non_vip = bool(self.config.get("non_vip_movement_path", False))
        speed_multiplier = 1.22 if non_vip else 1.0

        def _cancelled():
            return (
                not self.detection_running
                or not getattr(self, "enable_obby_var", None)
                or not self.enable_obby_var.get()
                or self._is_fishing_blocked()
                or self.reconnecting_state
                or self.auto_pop_state
            )

        pressed_keys = set()
        base_t = events[0].get("t", 0.0)
        start_wall = time.perf_counter()

        print(f"[Obby] Playback ({len(events)} events, speed_mult={speed_multiplier:.2f})...")

        try:
            for ev in events:
                if _cancelled():
                    print("[Obby] Cancelled during playback.")
                    return

                ev_t = float(ev.get("t", base_t)) - base_t
                if speed_multiplier != 1.0:
                    ev_t *= speed_multiplier
                target_wall = start_wall + ev_t

                while True:
                    now = time.perf_counter()
                    if now >= target_wall:
                        break
                    remaining = target_wall - now
                    if _cancelled():
                        print("[Obby] Cancelled during wait.")
                        return
                    if remaining > 0.002:
                        time.sleep(min(remaining * 0.5, 0.005))

                typ = str(ev.get("type", ""))
                k = str(ev.get("key", "")).lower().strip()
                try:
                    if typ == "key_down" and k:
                        _key_down(k)
                        pressed_keys.add(k)
                    elif typ == "key_up" and k:
                        _key_up(k)
                        pressed_keys.discard(k)
                except Exception:
                    pass

            print("[Obby] Route complete.")
        finally:
            for key_name in list(pressed_keys):
                try:
                    _key_up(key_name)
                except Exception:
                    pass
            for k in ("w", "a", "s", "d", "space"):
                try:
                    _key_up(k)
                except Exception:
                    pass
                time.sleep(0.02)

    def _run_obby_events(self, all_events, walk_mult: float | None = None):
        """Run obby playback from a list of events (used by custom paths)."""
        _ALLOWED_KEYS = {"w", "a", "s", "d", "space"}
        events = [
            e for e in all_events
            if e.get("type") in ("key_down", "key_up") and e.get("key", "").lower() in _ALLOWED_KEYS
        ]
        if not events:
            print("[Obby] No movement events in custom path.")
            return
        events.sort(key=lambda ev: ev.get("t", 0.0))
        _KEY_MAP = {"space": "SPACE", "enter": "ENTER", "esc": "ESC", "shift": "SHIFT"}

        def _to_autoit(k):
            norm = k.strip().lower()
            mapped = _KEY_MAP.get(norm)
            if mapped:
                return mapped
            if len(norm) == 1 and norm.isalpha():
                return norm.upper()
            return norm.upper()

        def _key_down(k):
            token = _to_autoit(k)
            if token:
                autoit.send(f"{{{token} down}}")

        def _key_up(k):
            token = _to_autoit(k)
            if token:
                autoit.send(f"{{{token} up}}")

        if walk_mult is None:
            # Built-in default obby.json was recorded on a VIP account.
            non_vip = bool(self.config.get("non_vip_movement_path", False))
            speed_multiplier = 1.22 if non_vip else 1.0
        else:
            speed_multiplier = float(walk_mult)

        def _cancelled():
            return (
                not self.detection_running
                or not getattr(self, "enable_obby_var", None)
                or not self.enable_obby_var.get()
                or self._is_fishing_blocked()
                or self.reconnecting_state
                or self.auto_pop_state
            )

        pressed_keys = set()
        base_t = events[0].get("t", 0.0)
        start_wall = time.perf_counter()
        print(f"[Obby] Custom path playback ({len(events)} events, speed_mult={speed_multiplier:.2f})...")

        try:
            for ev in events:
                if _cancelled():
                    print("[Obby] Cancelled during playback.")
                    return
                ev_t = float(ev.get("t", base_t)) - base_t
                if speed_multiplier != 1.0:
                    ev_t *= speed_multiplier
                target_wall = start_wall + ev_t
                while True:
                    now = time.perf_counter()
                    if now >= target_wall:
                        break
                    remaining = target_wall - now
                    if _cancelled():
                        return
                    if remaining > 0.002:
                        time.sleep(min(remaining * 0.5, 0.005))
                typ = str(ev.get("type", ""))
                k = str(ev.get("key", "")).lower().strip()
                try:
                    if typ == "key_down" and k:
                        _key_down(k)
                        pressed_keys.add(k)
                    elif typ == "key_up" and k:
                        _key_up(k)
                        pressed_keys.discard(k)
                except Exception:
                    pass
            print("[Obby] Custom path finished.")
        finally:
            for key_name in list(pressed_keys):
                try:
                    _key_up(key_name)
                except Exception:
                    pass
            for k in ("w", "a", "s", "d", "space"):
                try:
                    _key_up(k)
                except Exception:
                    pass
                time.sleep(0.02)

    def _run_eden_macro(self, json_file_path, custom_events=None, walk_mult=None):
        from .custom_path_manager import refit_path_events

        hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
        rect = get_client_rect_screen(hwnd) if hwnd else None
        if not rect or win32gui.GetForegroundWindow() != hwnd:
            return False
        events = custom_events
        if events is None:
            try:
                with open(json_file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception as e:
                self.error_logging(e, f"Failed to load eden macro from {json_file_path}")
                return False
            events = data
            if isinstance(data, dict):
                events = refit_path_events(data.get("events"), data.get("meta"), current=rect)
        if not isinstance(events, list) or not events:
            print("[Eden] No route events found.")
            return False
        if walk_mult is None:
            walk_mult = 1.22 if self.config.get("non_vip_movement_path", False) else 1.0
        print(f"[Eden] Playback ({len(events)} events, speed_mult={walk_mult:.2f})...")
        completed = self._replay_focused_path(events, hwnd, rect, walk_mult)
        print(f"[Eden] Route {'finished' if completed else 'stopped'}.")
        return completed

    # ── Easter Egg Collection ─────────────────────────────────────────
    def eden_ocr_check_loop(self):
        last_check = time.monotonic()
        while self.detection_running:
            try:
                if not self.config.get("eden_detection", False):
                    time.sleep(2)
                    continue

                try:
                    interval_min = float(self.config.get("eden_check_interval", "5"))
                except Exception:
                    interval_min = 5.0

                interval_sec = max(60.0, interval_min * 60.0)

                if (time.monotonic() - last_check) < interval_sec:
                    time.sleep(2)
                    continue

                if getattr(self, "_eden_checking_pending", False) or getattr(self, "_eden_checking", False):
                    time.sleep(2)
                    continue

                try:
                    pending_high_priority = False
                    for item in list(self._action_scheduler._pq.queue):
                        qname = str(item[2]).lower()
                        if "br" in qname or "sc" in qname or "merchant" in qname or "portable" in qname:
                            pending_high_priority = True
                            break
                    if pending_high_priority:
                        time.sleep(2)
                        continue
                except Exception:
                    pass

                if (self._macro_busy_reason(for_queue=True) or
                    getattr(self, "_auto_merchant_running", False) or
                    getattr(self, "_fishing_busy", False) or
                    self._is_fishing_blocked()):
                    time.sleep(2)
                    continue

                current_biome = str(getattr(self, "current_biome", "") or "").upper().strip()
                if current_biome in ("GLITCHED", "DREAMSPACE", "CYBERSPACE"):
                    time.sleep(2)
                    continue

                if (getattr(self, "enable_potion_crafting_var", None)
                    and self.enable_potion_crafting_var.get()):
                    time.sleep(2)
                    continue

                if not self.check_roblox_procs():
                    time.sleep(2)
                    continue

                self._eden_checking_pending = True
                last_check = time.monotonic()
                try:
                    self._action_scheduler.enqueue_action(self._scheduled_eden_ocr_check, name="eden_ocr", priority=4)
                    while getattr(self, "_eden_checking_pending", False) and self.detection_running:
                        time.sleep(1)
                except Exception as e:
                    self._eden_checking_pending = False
                    self._eden_checking = False
                    self.error_logging(e, "Error enqueueing eden ocr")

            except Exception as e:
                self.error_logging(e, "Error in eden_ocr_check_loop")
            time.sleep(1)

    def _chat_tab_targets(self, chat_box_region, chat_tab_region):
        tab_x, tab_y, tab_width, tab_height = chat_tab_region
        left = min(chat_box_region[0], tab_x)
        right = tab_x + tab_width
        here = self.config.get("chat_here_tab_pos")
        if not merchant_point_configured(here):
            here = (left + max(6, tab_height * 2 // 5), tab_y + tab_height // 2)
        if not (left <= here[0] < right and tab_y <= here[1] < tab_y + tab_height):
            self.append_log("[Chat OCR] The Here tab point is outside the chat tab strip.")
            return None
        return (left, tab_y, right - left, tab_height), here

    def _scheduled_eden_ocr_check(self):
        chat_was_open = False
        chat_toggled_by_us = False
        try:
            # The check opens the chat with calibrated clicks - only valid in
            # a live game session.
            if not self._game_ready_for_actions():
                return
            self._eden_checking = True
            print("[Eden ocr] Starting eden ocr check")
            chat_box_region = self.config.get("chat_box_ocr_pos", [0, 0, 0, 0])
            if not chat_box_region or len(chat_box_region) < 4:
                self.append_log("[EdenOCR] Chat OCR region is not calibrated (Macro Calibrations) — skipping Eden OCR check.")
                return
            if chat_box_region[2] <= 0 or chat_box_region[3] <= 0:
                self.append_log("[EdenOCR] Chat OCR region is not calibrated (Macro Calibrations) — skipping Eden OCR check.")
                return

            chat_hover = self.config.get("chat_hover_pos", DEFAULT_CONFIG["chat_hover_pos"])
            chat_ocr_region = self.config.get("chat_tab_ocr_pos", DEFAULT_CONFIG["chat_tab_ocr_pos"])
            chat_close = self.config.get("chat_close_button", DEFAULT_CONFIG["chat_close_button"])
            if not chat_ocr_region or len(chat_ocr_region) != 4 or min(chat_ocr_region[2:]) <= 0:
                return
            targets = self._chat_tab_targets(chat_box_region, chat_ocr_region)
            if not targets:
                return
            tab_strip, here = targets

            if not all(merchant_point_configured(point) for point in (chat_hover, chat_close)):
                self.append_log("[EdenOCR] Chat positions are not calibrated (chat hover / chat button) — skipping Eden OCR check.")
                return

            for _ in range(3):
                self.activate_roblox_window()
                time.sleep(0.15)

            if not self._park_mouse_in_roblox():
                return
            time.sleep(0.6)

            def _tab_says_open() -> bool:
                try:
                    if not self.is_roblox_focused():
                        return False
                    tab_text = self.extract_text_winocr(tab_strip).lower()
                except Exception:
                    return False
                return fuzzy_match_any(tab_text, ("here", "general", "friends", "server message"), threshold=0.8)

            def _hover_chat():
                autoit.mouse_move(chat_hover[0], chat_hover[1], speed=3)
                time.sleep(0.6)

            # 1. Hover the chat box first — the tabs are only readable then.
            _hover_chat()

            # 2. Strict tab OCR check: "Server Message" / "Here" / "General"
            #    present -> the chat is open.
            chat_is_open = False
            for attempt in range(1, 3):
                if _tab_says_open():
                    chat_is_open = True
                    break
                if attempt < 2:
                    time.sleep(0.4)
            chat_was_open = chat_is_open

            # 3. Chat is closed -> open it via the calibrated chat button,
            #    then STRICTLY re-verify the tabs (no blind checks).
            if not chat_is_open:
                if not self.is_roblox_focused():
                    return
                autoit.mouse_click("left", chat_close[0], chat_close[1], 1, speed=3)
                time.sleep(0.8)
                chat_toggled_by_us = True
                _hover_chat()
                for attempt in range(1, 3):
                    if _tab_says_open():
                        chat_is_open = True
                        break
                    if attempt < 2:
                        time.sleep(0.4)
                chat_was_open = chat_was_open or chat_is_open

            if not chat_is_open:
                # Strict: without a confirmed open chat the check is skipped.
                self.append_log("[EdenOCR] Chat tabs not detected — chat is closed. Skipping OCR check.")
                return

            if not self.is_roblox_focused() or not self.detection_running:
                return
            autoit.mouse_click("left", *here, speed=3)
            time.sleep(0.65)
            if not self.is_roblox_focused() or not self.detection_running:
                return
            from .profile_world import _label as eden_announcement
            text = self.extract_text_winocr(tuple(chat_box_region), preserve_lines=True)
            if not eden_announcement(text):
                return

            # Skip if eden recently found to prevent spam
            _EDEN_OCR_COOLDOWN_SEC = 2400 # 40 mins
            last_eden_time = getattr(self, "_last_eden_ocr_found_time", 0)
            now = time.monotonic()
            if (now - last_eden_time) < _EDEN_OCR_COOLDOWN_SEC: return
            self._last_eden_ocr_found_time = now

            print(f"[EdenOCR] Eden spawn detected!")
            self.append_log(f"[EdenOCR] Eden spawn detected!")

            should_ping = self.config.get("ping_eden", False)
            discord_user_id = str(self.config.get("eden_user_id", "")).strip() if should_ping else ""
            screenshot_path = None
            
            try:
                if self.is_roblox_focused():
                    x, y, w, h = map(int, chat_box_region)
                    img = screenshot_region((x, y, w, h))
                    screenshot_dir = str(IMAGES_DIR)
                    os.makedirs(screenshot_dir, exist_ok=True)
                    screenshot_path = os.path.join(screenshot_dir, f"eden_ocr_{int(time.time())}.png")
                    img.save(screenshot_path)
            except Exception as e:
                print(f"[EdenOCR] Failed to take chat screenshot: {e}")
                screenshot_path = None

            try:
                self.send_eden_ocr_webhook(discord_user_id, screenshot_path=screenshot_path)
            except Exception as e:
                print(f"[EdenOCR] Failed to send webhook: {e}")

        except Exception as e:
            self.error_logging(e, "Error in _scheduled_eden_ocr_check")
        finally:
            # Close the chat again via the calibrated chat button click.
            # Only when the chat was (or could have been) opened, so we never
            # blind-click the toggle for a chat that stayed closed.
            try:
                if (chat_was_open or chat_toggled_by_us) and self.is_roblox_focused():
                    chat_close = self.config.get("chat_close_button", DEFAULT_CONFIG["chat_close_button"])
                    if merchant_point_configured(chat_close):
                        autoit.mouse_click("left", chat_close[0], chat_close[1], 1, speed=3)
                        time.sleep(0.4)
            except Exception:
                pass
            self._eden_checking = False
            self._eden_checking_pending = False


    def merchant_ocr_check_loop(self):
        last_check = time.monotonic()
        cache_hint = None
        while self.detection_running:
            try:
                if not self.config.get("merchant_ocr", False):
                    time.sleep(2)
                    continue

                try:
                    interval_sec = float(self.config.get("merchant_ocr_interval", "60"))
                except Exception:
                    interval_sec = 60.0

                interval_sec = max(2.0, interval_sec)

                due = (time.monotonic() - last_check) >= interval_sec
                if sys.platform == "win32" and self.config.get("merchant_cache_hint") is True:
                    if cache_hint is None:
                        from .merchant_cache_hint import MerchantCacheHint

                        cache_hint = MerchantCacheHint()
                    # Cache reads carry no identity or purchase authority.
                    # They only bring forward the existing chat verification.
                    due = cache_hint.poll() or due
                else:
                    cache_hint = None
                if not due:
                    time.sleep(2)
                    continue

                if getattr(self, "_merchant_checking_pending", False) or getattr(self, "_merchant_checking", False):
                    time.sleep(2)
                    continue

                try:
                    pending_high_priority = False
                    for item in list(self._action_scheduler._pq.queue):
                        qname = str(item[2]).lower()
                        if "br" in qname or "sc" in qname or "merchant" in qname or "portable" in qname or "eden_ocr" in qname:
                            pending_high_priority = True
                            break
                    if pending_high_priority:
                        time.sleep(2)
                        continue
                except Exception:
                    pass

                if (self._macro_busy_reason(for_queue=True) or
                    getattr(self, "_auto_merchant_running", False) or
                    getattr(self, "_fishing_busy", False) or
                    self._is_fishing_blocked()):
                    time.sleep(2)
                    continue

                current_biome = str(getattr(self, "current_biome", "") or "").upper().strip()
                if current_biome in ("GLITCHED", "CYBERSPACE", "DREAMSPACE"):
                    time.sleep(2)
                    continue
                    
                if (getattr(self, "enable_potion_crafting_var", None)
                    and self.enable_potion_crafting_var.get()):
                    time.sleep(2)
                    continue

                if not self.check_roblox_procs():
                    time.sleep(2)
                    continue

                self._merchant_checking_pending = True
                last_check = time.monotonic()
                try:
                    self._action_scheduler.enqueue_action(self._scheduled_merchant_ocr_check, name="merchant_ocr", priority=4)
                    while getattr(self, "_merchant_checking_pending", False) and self.detection_running:
                        time.sleep(1)
                except Exception as e:
                    self._merchant_checking_pending = False
                    self._merchant_checking = False
                    self.error_logging(e, "Error enqueueing merchant ocr")

            except Exception as e:
                self.error_logging(e, "Error in merchant_ocr_check_loop")
            time.sleep(1)

    def _notify_merchant_arrival(self, name, screenshot=None, *, source="ocr"):
        last_sent = getattr(self, "last_merchant_sent", {})
        self.last_merchant_sent = last_sent
        now = time.time()
        key = (name, "ocr")
        if key in last_sent and now - last_sent[key] < MERCHANT_ALERT_COOLDOWN:
            return False
        last_sent[key] = now
        if hasattr(self, "_daily_bump"):
            self._daily_bump("merchants", name=name, at=datetime.fromtimestamp(now, timezone.utc))
        threading.Thread(
            target=self.send_merchant_webhook, args=(name,),
            kwargs={"screenshot": screenshot, "source": source}, daemon=True,
        ).start()
        return True

    def _scheduled_merchant_ocr_check(self, *, fishing=False):
        opened_chat = False
        chat_is_open = False
        can_use_chat = lambda: self.detection_running and not self.reconnecting_state

        def wait(seconds):
            deadline = time.monotonic() + seconds
            while can_use_chat() and time.monotonic() < deadline:
                time.sleep(0.05)
            return can_use_chat()

        try:
            if self.is_fishing_mode_enabled() and not fishing:
                return False
            # Chat/maneuver clicks: never start the check on the loading
            # screen or the place menu.
            if not can_use_chat() or not self._game_ready_for_actions():
                return
            self._merchant_checking = True
            chat_box_region = self.config.get("chat_box_ocr_pos", [0, 0, 0, 0])
            chat_ocr_region = self.config.get("chat_tab_ocr_pos", [0, 0, 0, 0])
            chat_hover = self.config.get("chat_hover_pos", [0, 0])
            chat_close = self.config.get("chat_close_button", [0, 0])
            if not all(isinstance(region, (list, tuple)) and len(region) == 4 and min(region[2:]) > 0
                       for region in (chat_box_region, chat_ocr_region)):
                return False
            if not all(merchant_point_configured(point) for point in (chat_hover, chat_close)):
                return False

            targets = self._chat_tab_targets(chat_box_region, chat_ocr_region)
            if not targets:
                return False
            tab_strip, here = targets

            def tabs_visible():
                for _ in range(2):
                    if not can_use_chat() or not self.is_roblox_focused():
                        return False
                    text = self.extract_text_winocr(tab_strip)
                    if fuzzy_match_any(text, ("here", "general", "friends", "server message"), threshold=0.8):
                        return True
                    if not wait(0.25):
                        return False
                return False

            self.activate_roblox_window()
            if not self.is_roblox_focused() or not can_use_chat():
                return False
            autoit.mouse_move(*chat_hover, speed=3)
            if not wait(0.55):
                return False
            chat_is_open = tabs_visible()
            if not chat_is_open:
                if not can_use_chat() or not self.is_roblox_focused():
                    return False
                autoit.mouse_click("left", *chat_close, speed=3)
                opened_chat = True
                if not wait(0.65) or not self.is_roblox_focused():
                    return False
                autoit.mouse_move(*chat_hover, speed=3)
                if not wait(0.5):
                    return False
                chat_is_open = tabs_visible()

            if not chat_is_open or not self.is_roblox_focused():
                self.append_log("[Merchant OCR] Could not confirm chat is open.")
                return False
            autoit.mouse_click("left", *here, speed=3)
            if not wait(0.65) or not self.is_roblox_focused():
                return False
            screenshot = screenshot_region(chat_box_region)
            text = self.extract_text_winocr(chat_box_region, screenshot=screenshot, preserve_lines=True)
            current = merchant_arrivals(text)
            previous = getattr(self, "_merchant_ocr_arrivals", ())
            found_merchant = new_merchant_arrival(previous, current)
            empty_scans = getattr(self, "_merchant_empty_chat_scans", 0)
            self._merchant_empty_chat_scans = empty_scans + 1 if not current and len(text.splitlines()) >= 2 else 0
            if found_merchant:
                self._merchant_ocr_arrivals = current
                if self._notify_merchant_arrival(found_merchant):
                    self.append_log(f"[Merchant OCR] {found_merchant} spawn detected.")
            elif self._merchant_empty_chat_scans >= 2:
                self._merchant_ocr_arrivals = ()
            return True

        except Exception as e:
            self.error_logging(e, "Error in _scheduled_merchant_ocr_check")
        finally:
            try:
                if opened_chat and chat_is_open and can_use_chat() and self.is_roblox_focused():
                    autoit.mouse_click("left", *chat_close, speed=3)
            except Exception:
                pass
            self._merchant_checking = False
            self._merchant_checking_pending = False


    def perform_quest_reroll(self, quest_index):
        if not self.detection_running or not self._game_ready_for_actions():
            return False, "Roblox is not in the game."
        return self._remote_reroll_quest(str(quest_index))

    def quest_claim_loop(self):
        last_claim_time = datetime.min
        last_screenshots = datetime.min
        pending = threading.Event()
        generation = getattr(self, "_detection_gen", 0)

        def claim():
            nonlocal last_claim_time
            try:
                if getattr(self, "_detection_gen", 0) == generation and self._perform_quest_claim_sequence_impl():
                    last_claim_time = datetime.now()
            finally:
                pending.clear()

        claim._on_action_discarded = lambda _reason: pending.clear()
        while self.detection_running:
            try:
                if pending.is_set() or self.config.get("enable_idle_mode") or self._potion_owns_game():
                    time.sleep(2)
                    continue
                if not getattr(self, "auto_claim_quests_var", None) or not self.auto_claim_quests_var.get():
                    time.sleep(2)
                    continue
                try:
                    interval_min = float(self.auto_claim_interval_var.get())
                except Exception:
                    interval_min = 30.0
                if (datetime.now() - last_claim_time) < timedelta(minutes=interval_min):
                    time.sleep(2)
                    continue
                # Do not consume the interval while the client is on the
                # loading screen or the menu - the queued clicks would be lost
                # and the next attempt would only come after a full interval.
                if not self._game_ready_for_actions():
                    time.sleep(2)
                    continue
                scheduler = self._action_scheduler
                if not self.is_fishing_mode_enabled() and datetime.now() - last_screenshots >= timedelta(minutes=interval_min):
                    scheduler.enqueue_action(self.perform_periodic_aura_screenshot_sync, name="periodical:aura", priority=2)
                    scheduler.enqueue_action(self.perform_periodic_inventory_screenshot_sync, name="periodical:inventory", priority=3)
                    last_screenshots = datetime.now()
                # The fishing worker drains this queue only after a catch or sale.
                pending.set()
                if not scheduler.enqueue_action(claim, name="quest_claim", priority=5, coalesce=True):
                    pending.clear()
            except Exception as e:
                pending.clear()
                self.error_logging(e, "Error in quest_claim_loop")
            time.sleep(1)

    def perform_eden_path_sync(self):
        if not self.detection_running:
            print("[Eden Pathing] Aborted: detection not running")
            return
        # The path starts with clicks and key presses from the main place;
        # on the loading screen or the place menu they go into the menu.
        if not self._game_ready_for_actions():
            print("[Eden Pathing] Aborted: client is not in the game yet")
            return
        # Defensive: re-assert English layout right before any keypresses
        ensure_english_layout_silent()
        self._eden_running = True

        def _eden_sleep(seconds):
            end = time.monotonic() + max(0.0, float(seconds))
            while time.monotonic() < end:
                if not self.detection_running: return False
                remaining = end - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(0.05, remaining))
            return self.detection_running and self.is_roblox_focused()

        try:
            # 1. Activate Roblox
            print("[Eden Pathing] Activating Roblox...")
            if not self.check_roblox_procs():
                print("[Eden Pathing] No Roblox process found, aborting")
                return
            for _ in range(4):
                if not self.detection_running:
                    print("[Eden Pathing] Aborted during activation: detection stopped")
                    return
                if not self.activate_roblox_window():
                    return
                time.sleep(0.15)

            if not self.is_roblox_focused():
                return
            # 2. Reset Character
            print("[Eden Pathing] Resetting Character...")
            keyboard.press_and_release('esc')
            if not _eden_sleep(1.25): return
            keyboard.press_and_release('r')
            if not _eden_sleep(1.25): return
            keyboard.press_and_release('enter')
            if not _eden_sleep(5): return

            if not self.detection_running:
                return

            # 3. Close chat and then click Collection Buttons
            self.close_chat_if_open()

            if not _eden_sleep(0.2): return
            collections_button = self.config.get("collections_button", [0, 0])
            if collections_button and collections_button[0]:
                try:
                    autoit.mouse_click("left", collections_button[0], collections_button[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(collections_button[0], collections_button[1])
                    except Exception:
                        pass
                if not _eden_sleep(0.65): return

            exit_collections_button = self.config.get("exit_collections_button", [0, 0])
            if exit_collections_button and exit_collections_button[0]:
                try:
                    autoit.mouse_click("left", exit_collections_button[0], exit_collections_button[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(exit_collections_button[0], exit_collections_button[1])
                    except Exception:
                        pass
                if not _eden_sleep(0.65): return

            if not self.detection_running:
                return

            # 4. Camera Adjustment
            if not self._drag_roblox_camera(exit_collections_button, _eden_sleep, 0.45):
                return
            try:
                autoit.send("{I down}")
            except Exception:
                pass
            if not _eden_sleep(4.0):
                try: autoit.send("{I up}")
                except: pass
                return
            try:
                autoit.send("{I up}")
            except Exception:
                pass
            if not _eden_sleep(0.3): return

            try:
                autoit.send("{O down}")
            except Exception:
                pass
            if not _eden_sleep(1.05):
                try: autoit.send("{O up}")
                except: pass
                return
            try:
                autoit.send("{O up}")
            except Exception:
                pass
            if not _eden_sleep(0.3): return

            if not self.detection_running:
                return

            # teleport using crack
            print("[Eden Pathing] Using portable crack...")
            self._teleport_crack_impl(ignore_eden=True)
            self.last_crack_time = datetime.now()
            if not _eden_sleep(10): return
            if not self.detection_running:
                return

            # 6. Eden path playback (custom path takes priority, same as obby)
            played = False
            try:
                from .custom_path_manager import load_path_for_feature_meta, resolve_walk_multiplier
                custom_events, custom_meta = load_path_for_feature_meta("eden")
                if custom_events:
                    source = "bundled" if (custom_meta or {}).get("bundled") else "custom"
                    print(f"[Eden Pathing] Using {source} Eden path.")
                    non_vip_now = bool(self.config.get("non_vip_movement_path", False))
                    eff = resolve_walk_multiplier(custom_meta, non_vip_now)
                    # Legacy paths (no walk-speed stamp) keep the old
                    # behavior: stretch when Non-VIP mode is on.
                    walk_mult = eff if eff is not None else (1.22 if non_vip_now else 1.0)
                    self._run_eden_macro(None, custom_events=custom_events, walk_mult=walk_mult)
                    played = True
            except Exception as e:
                self.error_logging(e, "Error loading custom Eden path - falling back to the bundled eden.json")
            if not played:
                eden_file = os.path.join(os.getcwd(), "paths", "eden.json")
                if os.path.exists(eden_file):
                    print("[Eden Pathing] Starting eden path playback...")
                    self._run_eden_macro(eden_file)
                else:
                    print("[Eden Pathing] Macro file not found: " + eden_file)
        except Exception as e:
            print(f"[Eden Pathing] ERROR: {e}")
            self.error_logging(e, "Error in perform_eden_path_sync")
        finally:
            print("[Eden Pathing] Path sequence finished.")
            self._eden_running = False
            self._eden_path_pending = False

    def perform_eden_contract_sync(self):
        if not self.detection_running or self.is_fishing_mode_enabled() or self.auto_pop_state: return
        # The contract presses E and clicks calibrated screen points; running
        # it on the loading screen or the menu types into the menu.
        if not self._game_ready_for_actions(): return
        self._eden_running = True
        try:
            print("[Eden] Performing contract...")
            # Focus the MAIN Roblox window BEFORE the 'e' presses. This
            # sequence sends real 'e' keys and clicks calibrated SCREEN
            # coordinates — they land wherever the focus happens to be (e.g.
            # a secondary window right after an Anti-AFK jump restore).
            # perform_eden_path_sync already activates Roblox first; the
            # contract sync was missing it entirely, so the focus arrived
            # only AFTER the E presses.
            if not self.check_roblox_procs():
                print("[Eden] No Roblox process found, contract aborted")
                return
            for _ in range(4):
                if not self.detection_running: return
                self.activate_roblox_window()
                time.sleep(0.15)
            hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
            if not self._roblox_input_ready(hwnd):
                return
            rect = get_client_rect_screen(hwnd)
            if not rect:
                return
            points = []
            for key in ("eden_contract_button", "eden_contract_extra1_button", "eden_contract_extra2_button"):
                point = self.config.get(key)
                if valid_client_point(point, rect) and int(point[0]) > rect[0]:
                    points.append(tuple(map(int, point)))
            if not points:
                self.append_log("[Eden] No usable contract calibration.")
                return

            for _ in range(4):
                if not self.detection_running or win32gui.GetForegroundWindow() != hwnd: return
                pyautogui.press('e')
                time.sleep(0.3)

            for _ in range(7):
                if not self.detection_running: return
                for (px, py) in points:
                    if not self.detection_running: return
                    self.Global_MouseClick(px, py)
                    time.sleep(0.25)
                time.sleep(0.5)
            
            time.sleep(0.5)
        except Exception as e:
            self.error_logging(e, "Error in perform_eden_contract_sync")
        finally:
            self._eden_running = False

    def eden_contract_loop(self):
        ensure_english_layout_silent()
        last_contract_time = datetime.min
        last_path_time = datetime.min

        while self.detection_running:
            try:
                if self.config.get("enable_idle_mode", False):
                    time.sleep(2)
                    continue

                # If eden is currently running (path or contract in progress), just wait
                if getattr(self, "_eden_running", False):
                    time.sleep(2)
                    continue

                if self.is_fishing_mode_enabled() or self._macro_busy_reason(for_queue=True):
                    time.sleep(2)
                    continue

                go_to_eden = self.config.get("go_to_eden_spawn", False)
                auto_contract = self.config.get("auto_eden_contract", False)
                
                if not go_to_eden and not auto_contract:
                    time.sleep(2)
                    continue

                if (getattr(self, "_auto_merchant_running", False) or
                    getattr(self, "_fishing_busy", False) or
                    self._macro_busy_reason(for_queue=True)):
                    time.sleep(2)
                    continue

                current_biome = str(getattr(self, "current_biome", "") or "").upper().strip()
                if current_biome in ("GLITCHED", "DREAMSPACE", "CYBERSPACE"):
                    time.sleep(2)
                    continue

                if (getattr(self, "enable_potion_crafting_var", None)
                    and self.enable_potion_crafting_var.get()):
                    time.sleep(2)
                    continue

                if go_to_eden:
                    try:
                        path_interval = float(self.config.get("eden_path_interval", "35"))
                    except Exception:
                        path_interval = 35.0
                        
                    if (datetime.now() - last_path_time) >= timedelta(minutes=path_interval):
                        print("[Eden] Starting periodic eden path sequence...")
                        self._action_scheduler.enqueue_action(
                            self.perform_eden_path_sync, name="eden_path", priority=3, coalesce=True)
                        last_path_time = datetime.now()
                        continue

                if auto_contract:
                    try:
                        interval_min = float(self.config.get("eden_contract_interval", "3"))
                    except Exception:
                        interval_min = 3.0
                        
                    if (datetime.now() - last_contract_time) >= timedelta(minutes=interval_min):
                        self._action_scheduler.enqueue_action(self.perform_eden_contract_sync, name="eden_contract", priority=3)
                        last_contract_time = datetime.now()

                time.sleep(1)
            except Exception as e:
                self.error_logging(e, "Error in eden_contract_loop")
                time.sleep(1)

    def _potion_thread_launcher(self, *args, **kwargs):
        self._potion_thread_active = True
        try:
            self._potion_thread_launcher_impl(*args, **kwargs)
        finally:
            self._potion_thread_active = False

    def _potion_prep_sequence(self, potion_name: str, cancelled, simple=False) -> bool:
        """Open Stella's crafting menu and select the potion.

        Shared by the RECORDING mode (replay loop) and the SIMPLE mode
        (Add Everything + Craft). `cancelled` is a callable -> bool; the
        sequence aborts (returns False) the moment it turns True."""
        device = getattr(self, "_bound_profile_device", autoit)
        returning = getattr(self, "_potion_return_to_station", False)
        if returning and self.config.get("potion_occupancy") != "partial":
            station, meta = self._potion_station_path_events("potion_station.json")
            if not station:
                self.append_log("[Potion] No route to the crafting station. Crafting will wait here.")
                return False
            if cancelled():
                return False
            self._potion_return_to_station = "retry"
            generation = getattr(self, "_reconnect_generation", 0)
            if not self._walk_to_potion_station(station, meta, cancelled, reset=returning == "retry"):
                return False
            if cancelled() or getattr(self, "_reconnect_generation", 0) != generation:
                return False
            self._potion_return_to_station = False
            if self._biome_action_pending():
                return False
        try:
            inventory_click_delay = int(self.config.get("inventory_click_delay", "0")) / 1000.0
            # Extra settle after every mouse action in the prep sequence.
            mouse_extra = PREP_MOUSE_EXTRA_DELAY
            tab_pos = self.config.get("potion_items_tab", [0, 0])
            search_pos = self.config.get("potion_search_bar", [0, 0])
            first_slot_pos = self.config.get("potion_first_potion_slot_pos", [0, 0])
            auto_btn = self.config.get(
                "potion_auto_add_button",
                self.config.get("potion_auto_button", [0, 0]),
            )
            recipe_btn = self.config.get("potion_recipe_button", [0, 0])
            cancel_btn = self.config.get("potion_add_cancel_button", [0, 0])

            if not self.activate_roblox_window() or not self._potion_wait(0.5, cancelled):
                return False

            def wait(seconds):
                return self._potion_wait(seconds, cancelled) and self.is_roblox_focused()

            # Press F 4 times (open crafting menu)
            for _ in range(4):
                if cancelled() or not self.is_roblox_focused(): return False
                device.send("f")
                remember_workshop=getattr(self,"_remember_potion_workshop",None)
                if callable(remember_workshop):
                    remember_workshop()
                if not wait(0.45): return False

            # Click items tab 5 times
            if tab_pos and any(tab_pos):
                for _ in range(5):
                    if cancelled(): return False
                    self.Global_MouseClick(tab_pos[0], tab_pos[1])
                    if not self._potion_wait(0.3 + mouse_extra, cancelled): return False

            key_delay = 0.35 if simple else 0.6
            if search_pos and any(search_pos):
                if cancelled(): return False
                if not self.Global_MouseClick(search_pos[0], search_pos[1]): return False
                if not wait(0.6 + inventory_click_delay + mouse_extra): return False
                def search_delay():
                    return wait(key_delay + inventory_click_delay)

                if not replace_field_text(device.send, self._safe_type_text, potion_name,
                                          lambda: not cancelled() and self.is_roblox_focused(),
                                          before_clear=search_delay, before_type=search_delay):
                    return False
                if potion_name and not wait(0.6 + inventory_click_delay): return False
                device.send("{ENTER}")
                if not self._potion_wait(1.5 + inventory_click_delay, cancelled): return False

            # Click first potion slot 3 times
            if first_slot_pos and any(first_slot_pos):
                for _ in range(3):
                    if cancelled(): return False
                    self.Global_MouseClick(first_slot_pos[0], first_slot_pos[1])
                    if not self._potion_wait(0.3 + mouse_extra, cancelled): return False

            # Click Auto Add button (must happen before opening recipe)
            if not simple and auto_btn and any(auto_btn):
                if cancelled(): return False
                self.Global_MouseClick(auto_btn[0], auto_btn[1])
                if not self._potion_wait(0.5 + mouse_extra, cancelled): return False
                # Auto Add opens the same confirmation panel as
                # "Add Everything" - it has to be closed again, otherwise it
                # sits on top of the recipe button.
                if cancel_btn and any(cancel_btn):
                    self.Global_MouseClick(int(cancel_btn[0]), int(cancel_btn[1]))
                    if not self._potion_wait(0.5 + mouse_extra, cancelled): return False

            # Click recipe button
            if recipe_btn and any(recipe_btn):
                if cancelled(): return False
                self.Global_MouseClick(recipe_btn[0], recipe_btn[1])
                if not self._potion_wait(2.0 + mouse_extra, cancelled): return False
        except Exception as e:
            self.error_logging(e, "Potion prep sequence failed")
            return False
        return True

    def _potion_wait(self, seconds, cancelled):
        deadline = time.monotonic() + max(0.0, float(seconds))
        while time.monotonic() < deadline:
            if cancelled():
                return False
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        return not cancelled()

    def _potion_action_delay(self, setting, minimum):
        fallback = float(DEFAULT_CONFIG[setting])
        try:
            delay = float(self.config.get(setting, fallback))
        except (TypeError, ValueError):
            return fallback
        return max(minimum, delay) if math.isfinite(delay) else fallback

    def _potion_thread_launcher_impl(self, file_name, potions_directory="crafting_files_do_not_open", stop_after=None, cancel_if=None):
        try:
            final_name = file_name if file_name.endswith(".json") else f"{file_name}.json"
            path = os.path.join(os.getcwd(), potions_directory, final_name)
            if not os.path.exists(path):
                print(f"[Potion] File not found: {path}")
                return
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            self.error_logging(e, "Failed to load potion file")
            return

        events = data.get("events", [])
        if not events:
            return
        events.sort(key=lambda ev: ev.get("t", 0.0))

        potion_name = os.path.splitext(os.path.basename(final_name))[0]
        print(f"[Potion] Starting preparation sequence for {potion_name}")

        def _cancelled():
            try:
                if callable(cancel_if) and cancel_if():
                    return True
            except Exception:
                pass
            return (
                not self.detection_running
                or not self._potion_enabled()
                or self.config.get("potion_craft_mode") == "simple"
                or self.is_fishing_mode_enabled()
                or bool(getattr(self, "reconnecting_state", False))
            )

        if not self._potion_prep_sequence(potion_name, _cancelled):
            return

        hwnd = win32gui.GetForegroundWindow()
        rect = get_client_rect_screen(hwnd)

        def window_ready():
            return self._roblox_input_ready(hwnd) and get_client_rect_screen(hwnd) == rect

        # ── Replay loop  ──
        overall_start = time.perf_counter()

        while not _cancelled() and window_ready() and not self._potion_yield_pending():
            if stop_after is not None and time.perf_counter() - overall_start >= float(stop_after):
                print("[Potion] Switching interval reached. Stopping for next potion.")
                break

            loop_start = time.perf_counter()
            pressed_keys = set()
            pressed_buttons = set()
            print("[Potion] Starting loop iteration...")

            for ev in events:
                if _cancelled(): break

                t = max(float(ev.get("t", 0.0)), 0.0)
                target_time = loop_start + t
                now = time.perf_counter()

                if target_time > now:
                    diff = target_time - now
                    if diff > 0.02:
                        sleep_ms = int((diff - 0.015) * 1000)
                        chunks = sleep_ms // 50
                        for _ in range(chunks):
                            if _cancelled(): break
                            time.sleep(0.05)
                        rem = (sleep_ms % 50) / 1000.0
                        if rem > 0:
                            time.sleep(rem)
                    while time.perf_counter() < target_time:
                        if _cancelled(): break
                    if _cancelled(): break

                if not window_ready():
                    break
                typ = ev.get("type", "")
                try:
                    if typ == "mouse_move":
                        autoit.mouse_move(int(ev.get("x", 0)), int(ev.get("y", 0)), speed=1)
                    elif typ == "mouse_down":
                        button = ev.get("button", "left")
                        autoit.mouse_down(button)
                        pressed_buttons.add(button)
                    elif typ == "mouse_up":
                        button = ev.get("button", "left")
                        autoit.mouse_up(button)
                        pressed_buttons.discard(button)
                    elif typ == "mouse_wheel":
                        delta = int(ev.get("delta", 0))
                        if delta != 0:
                            mouse.wheel(delta)
                    elif typ == "key_down":
                        k = ev.get("key", "")
                        if k and k not in ("f1", "f2", "f3", "f4"):
                            keyboard.press(k)
                            pressed_keys.add(k)
                    elif typ == "key_up":
                        k = ev.get("key", "")
                        if k and k not in ("f1", "f2", "f3", "f4"):
                            keyboard.release(k)
                            pressed_keys.discard(k)
                except Exception:
                    pass

            # Release stuck keys at end of each iteration
            if pressed_keys:
                print(f"[Potion] Releasing {len(pressed_keys)} stuck keys...")
                for k in list(pressed_keys):
                    try:
                        keyboard.release(k)
                    except Exception:
                        pass
            for button in pressed_buttons:
                try:
                    autoit.mouse_up(button)
                except Exception:
                    pass

            print("[Potion] Loop iteration finished.")
            time.sleep(0.1)

    # Auto applies to the selected potion and cycles through these states.
    _POTION_AUTO_ORDER = ("off", "on", "on_craft")

    def _potion_region_mean_rgb(self, region):
        """Median RGB of a screen region (the Auto-state sampler)."""
        try:
            x, y, w, h = (int(v) for v in region)
            if w <= 0 or h <= 0:
                return None
            img = screenshot_region((x, y, w, h)).convert("RGB")
            arr = np.asarray(img).astype(float)
            med = np.median(arr.reshape(-1, 3), axis=0)
            return tuple(round(float(v), 1) for v in med)
        except Exception:
            return None

    @staticmethod
    def _potion_classify_auto_rgb(rgb) -> str | None:
        """Rule-based Auto button state from its median RGB.

        Hardcoded reference colors (standard crafting Auto button):
          ON          median ~(22, 66, 17)  - GREEN fill (blue far below green)
          ON+CRAFT    median ~(18, 66, 54)  - DARK TURQUOISE (blue close to green)
          OFF         median ~(7, 7, 5)     - dark NEUTRAL (almost no spread)
        The rules separate all three cleanly regardless of the exact region
        the user calibrated (the ratios survive a few background pixels)."""
        try:
            r, g, b = (float(v) for v in rgb)
            mx, mn = max(r, g, b), min(r, g, b)
            if mx < 50 and (mx - mn) < 20:
                return "off"
            if g > r + 15 and (g - b) > 20:
                return "on"
            if g > r + 15 and (g - b) <= 20 and b >= 25:
                return "on_craft"
            return None
        except Exception:
            return None

    def _potion_auto_state(self):
        """Current crafting Auto button state: 'off' | 'on' | 'on_craft' | None.

        Detection uses the hardcoded rule-based color classifier above
        (standard crafting Auto button colors). If the game update ever
        changes these colors, adjust _potion_classify_auto_rgb here.
        None = unrecognizable - the caller must NOT click in that case."""
        try:
            region = self.config.get("potion_auto_state_region") or []
            if len(region) != 4 or any(float(v) <= 0 for v in region[2:]):
                return None
            if not self.is_roblox_focused():
                return None
            rgb = self._potion_region_mean_rgb(region)
            if rgb is None:
                return None
            return self._potion_classify_auto_rgb(rgb)
        except Exception:
            return None

    def _ensure_potion_auto_state(self, target: str, cancelled=lambda: False) -> bool:
        try:
            target = str(target or "on").strip().lower()
            if target not in self._POTION_AUTO_ORDER:
                target = "on"
            auto_btn = self.config.get("potion_auto_add_button",
                                       self.config.get("potion_auto_button", [0, 0]))
            if not auto_btn or not any(auto_btn):
                self.append_log("[Potion] Auto button not calibrated - cannot manage the Auto state.")
                return False
            state = self._potion_auto_state()
            if state == target:
                return True
            if state is None:
                self.append_log(
                    "[Potion] Cannot determine the Auto button state (state region "
                    "not calibrated) - NOT clicking it. Calibrate the Auto Button "
                    "State Region on the Calibration page.")
                return False
            order = self._POTION_AUTO_ORDER
            while state != target:
                expected = order[(order.index(state) + 1) % len(order)]
                if self.config.get("potion_auto_target_state") == "none":
                    return False
                if cancelled() or self.Global_MouseClick(int(auto_btn[0]), int(auto_btn[1])) is False:
                    return False
                deadline = time.monotonic() + 1.8
                while time.monotonic() < deadline:
                    if not self._potion_wait(0.12, cancelled):
                        return False
                    if self._potion_auto_state() == expected:
                        state = expected
                        break
                else:
                    self.append_log(
                        f"[Potion] Auto did not change from {state} to {expected}.")
                    return False
            return True
        except Exception as e:
            try:
                self.error_logging(e, "ensure_potion_auto_state")
            except Exception:
                pass
            return False

    def _potion_simple_session(self, potion_name: str, duration=None, cancelled=None,
                               manage_flag: bool = True) -> None:
        if not self._potion_enabled() or self.config.get("potion_craft_mode") != "simple" or not potion_name:
            return

        def _cancelled():
            if self.config.get("potion_craft_mode") != "simple":
                return True
            if callable(cancelled) and cancelled():
                return True
            return (
                not self.detection_running
                or not self._potion_enabled()
                or self.is_fishing_mode_enabled()
                or bool(getattr(self, "reconnecting_state", False))
            )

        try:
            if manage_flag:
                self._potion_thread_active = True
            add_btn = self.config.get("potion_add_everything_button", [0, 0])
            craft_btn = self.config.get("potion_craft_button", [0, 0])
            cancel_btn = self.config.get("potion_add_cancel_button", [0, 0])
            if not add_btn or not any(add_btn) or not craft_btn or not any(craft_btn):
                self.append_log(
                    "[Potion] SIMPLE mode needs the 'Add Everything' and 'Craft' "
                    "button calibrations (Calibration -> Potion Crafting).")
                return
            add_wait = self._potion_action_delay("potion_add_wait", 0.3)
            craft_wait = self._potion_action_delay("potion_craft_wait", 1.0)

            print(f"[Potion] SIMPLE session for {potion_name} starting")
            if not self._potion_prep_sequence(potion_name, _cancelled, True):
                return
            target = str(self.config.get("potion_auto_target_state", "on") or "on")
            if target != "none":
                self._ensure_potion_auto_state(target, _cancelled)

            session_start = time.perf_counter()
            cycle = 0
            while not _cancelled() and not self._potion_yield_pending():
                if duration is not None and time.perf_counter() - session_start >= float(duration):
                    print("[Potion] Session duration reached.")
                    break
                cycle += 1
                if self.Global_MouseClick(int(add_btn[0]), int(add_btn[1])) is False: break
                if not self._potion_wait(add_wait, _cancelled): break
                # The game asks to confirm the addition - the panel stays open
                # over the Craft button, so it has to be closed again first.
                if cancel_btn and any(cancel_btn):
                    if self.Global_MouseClick(int(cancel_btn[0]), int(cancel_btn[1])) is False: break
                    if not self._potion_wait(add_wait, _cancelled): break
                if self.Global_MouseClick(int(craft_btn[0]), int(craft_btn[1])) is False: break
                if not self._potion_wait(craft_wait, _cancelled): break
                if cycle % 10 == 1:
                    print(f"[Potion] SIMPLE: {cycle} craft cycle(s) done for {potion_name}")
                # Periodic Auto-state re-check: the state must never silently
                # drift (one stray click disables auto-add entirely).
                if cycle % 10 == 0 and not self._potion_yield_pending():
                    target = str(self.config.get("potion_auto_target_state", "on") or "on")
                    if target != "none" and self._potion_auto_state() not in (None, target):
                        self._ensure_potion_auto_state(target, _cancelled)
        finally:
            if manage_flag:
                self._potion_thread_active = False

    def _potion_station_path_events(self, filename: str) -> tuple[list, dict | None]:
        """Path events + meta for the walk to the potion station. Prefers a
        custom path assigned in Custom Paths (feature potion_station); falls
        back to the bundled paths/ file."""
        try:
            from .custom_path_manager import load_path_for_feature_meta
            events, meta = load_path_for_feature_meta("potion_station")
            if events:
                return events, meta
        except Exception:
            pass
        try:
            from .mixin_memory_match import _load_path_file
            return _load_path_file(filename) or [], None
        except Exception:
            return [], None

    def _walk_to_potion_station(self, events, meta, cancelled, *, reset=True):
        from .fishing import NON_VIP_WALK_SPEED_MULTIPLIER
        from .mixin_memory_match import _replay_walk_path

        non_vip = bool(self.config.get("non_vip_movement_path", False))
        multiplier = NON_VIP_WALK_SPEED_MULTIPLIER if non_vip else 1.0
        if meta is not None:
            try:
                from .custom_path_manager import resolve_walk_multiplier
                resolved = resolve_walk_multiplier(meta, non_vip)
                if resolved is not None:
                    multiplier = resolved
                multiplier *= max(0.01, float(meta.get("speed_multiplier", 1.0) or 1.0))
            except (TypeError, ValueError):
                pass
        if reset:
            if not self._feature_walk_prelude("PotionStation"):
                return False
        else:
            if not self.activate_roblox_window():
                return False
            self._mm_prepare_camera_and_ui()
        if not self.activate_roblox_window() or not self._potion_wait(0.3, cancelled):
            return False
        self.append_log("[Potion] Walking to the crafting station.")
        if not _replay_walk_path(events, lambda seconds: self._potion_wait(seconds, cancelled),
                                 lambda: not cancelled(), lambda: True, multiplier):
            return False
        return True

    def _potion_enabled(self):
        return self.config.get("enable_potion_crafting") is True

    def _potion_owns_game(self) -> bool:
        if getattr(self, "_potion_thread_active", False):
            return True
        if self.config.get("potion_occupancy") == "partial" or self.config.get("fishing_mode"):
            return False
        return self._potion_enabled()

    def _remember_potion_workshop(self):
        self._potion_workshop_key=self._input_session_key()

    def _close_potion_workshop_for_urgent(self):
        key=getattr(self,"_potion_workshop_key",None)
        if not key:
            return True
        current=self._input_session_key()
        if not current:
            return False
        if current[:3]!=key[:3]:
            self._potion_workshop_key=None
            return True
        key=current
        def ready():
            return (self.detection_running and not self.reconnecting_state
                    and self._input_session_key()==key and self._roblox_input_ready(key[0]))
        if not ready():
            return False
        from .fishing import _run_respawn_sequence
        if not _run_respawn_sequence(
                sleep_interruptible=lambda seconds,_poll=.05:self._potion_wait(seconds,lambda:not ready()),
                should_continue=ready,can_run=ready):
            return False
        self._potion_workshop_key=None
        self._mark_station_return_needed()
        self._potion_urgent_reset_job=getattr(self._action_scheduler,"_biome_job",None)
        return True


    def _potion_partial_session(self) -> None:
        """Scheduled visit: walk to the station (paths/potion_station.json),
        craft for potion_partial_duration_min, then reset the character to
        return to spawn (no walk back recorded)."""
        def _cancelled():
            return (
                not self.detection_running
                or not self._potion_enabled()
                or self.is_fishing_mode_enabled()
                or bool(getattr(self, "reconnecting_state", False))
            )
        if _cancelled() or str(self.config.get("potion_occupancy", "full") or "full") != "partial":
            return
        try:
            # The session starts with movement input from the island.
            if not self._game_ready_for_actions():
                self.append_log("[Potion] Scheduled session skipped: client is not in the game.")
                return
            simple = self.config.get("potion_craft_mode") == "simple"
            potion_name = str(self.config.get("potion_simple_name") or "").strip()
            recipe_file = str(self.config.get("selected_potion_file") or "").strip()
            if (simple and not potion_name) or (not simple and recipe_file.lower() in ("", "none")):
                self.append_log("[Potion] Scheduled session skipped: select a recipe or enter a potion name.")
                return
            try:
                duration = max(1.0, float(self.config.get("potion_partial_duration_min", "10") or 10)) * 60.0
            except (TypeError, ValueError):
                duration = 600.0
            station, station_meta = self._potion_station_path_events("potion_station.json")
            if not station:
                self.append_log(
                    "[Potion] Scheduled session skipped: paths/potion_station.json not found.")
                return
            station_window = None
            self._potion_thread_active = True
            try:
                if not self._walk_to_potion_station(station, station_meta, _cancelled):
                    return
                station_window = win32gui.GetForegroundWindow() if self.is_roblox_focused() else None
                if _cancelled() or self._biome_action_pending():
                    return
                if simple != (self.config.get("potion_craft_mode") == "simple"):
                    return
                if not simple:
                    # Recording mode: replay the recorded recipe for the
                    # scheduled window. The character already stands at the
                    # station — the walk above brought it there.
                    self.append_log("[Potion] Replaying the recorded recipe (scheduled session).")
                    self._potion_thread_launcher(
                        recipe_file,
                        "crafting_files_do_not_open",
                        stop_after=duration,
                        cancel_if=_cancelled,
                    )
                else:
                    self._potion_simple_session(potion_name, duration=duration,
                                                cancelled=_cancelled, manage_flag=False)
            finally:
                try:
                    def can_reset():
                        return (station_window and self.detection_running
                                and not getattr(self, "reconnecting_state", False)
                                and self._roblox_input_ready(station_window))

                    if can_reset():
                        from .fishing import _run_respawn_sequence
                        self.append_log("[Potion] Resetting character after scheduled crafting.")
                        reset = _run_respawn_sequence(
                            sleep_interruptible=lambda seconds, _poll=0.05: self._potion_wait(seconds, lambda: not can_reset()),
                            should_continue=can_reset,
                            can_run=can_reset,
                        )
                        if reset:
                            self._potion_workshop_key=None
                            self.append_log("[Potion] Reset finished after scheduled crafting.")
                finally:
                    self._potion_thread_active = False
                if self._biome_action_pending() and not _cancelled():
                    self._action_scheduler.enqueue_action(
                        self._potion_partial_session, name="potion:partial_session", priority=4, coalesce=True)
        except Exception as e:
            self._potion_thread_active = False
            try:
                self.error_logging(e, "potion_partial_session")
            except Exception:
                pass

    def _potion_partial_loop(self, my_gen: int = 0):
        """Background scheduler for PARTIAL crafting occupancy: every
        potion_partial_interval_min minutes run one scheduled session (walk
        -> craft -> walk back). Full-time crafting keeps using the main
        craft loop; the two loops exclude each other via the config.
        `my_gen` ties this thread to the start_potion_crafting generation,
        so restarts never accumulate stale scheduler threads."""
        last_run = 0.0
        while getattr(self, "detection_running", False):
            try:
                if my_gen and getattr(self, "_potion_gen", 0) != my_gen:
                    return
                if (not self._potion_enabled()
                        or str(self.config.get("potion_occupancy", "full") or "full") != "partial"):
                    time.sleep(10)
                    continue
                if (self.config.get("enable_idle_mode", False) or self.is_fishing_mode_enabled()
                        or getattr(self, "reconnecting_state", False)):
                    time.sleep(10)
                    continue
                if self._macro_busy_reason(for_queue=True):
                    time.sleep(10)
                    continue
                if not self._game_ready_for_actions():
                    time.sleep(10)
                    continue
                try:
                    interval = max(1.0, float(self.config.get("potion_partial_interval_min", "60") or 60)) * 60.0
                except (TypeError, ValueError):
                    interval = 3600.0
                if time.time() - last_run < interval:
                    time.sleep(30)
                    continue
                if self._action_scheduler.enqueue_action(
                    self._potion_partial_session, name="potion:partial_session", priority=4, coalesce=True
                ):
                    last_run = time.time()
                    self.append_log("[Potion] Scheduled crafting session starting.")
                time.sleep(5)
            except Exception as e:
                try:
                    self.error_logging(e, "potion_partial_loop")
                except Exception:
                    pass
                time.sleep(30)

    def start_potion_crafting(self):
        if not hasattr(self, '_potion_gen'):
            self._potion_gen = 0
        self._potion_gen += 1
        my_gen = self._potion_gen
        if not self._potion_enabled():
            return

        def _potion_craft_loop():
            try:
                # The PARTIAL-occupancy scheduler runs alongside; the
                # full-time loop below stands down while partial is selected.
                threading.Thread(target=self._potion_partial_loop, args=(my_gen,), daemon=True).start()
                while self.detection_running and self._potion_gen == my_gen:
                    try:
                        if self.is_fishing_mode_enabled():
                            time.sleep(1)
                            continue
                        if not self._potion_enabled():
                            time.sleep(1)
                            continue

                        if (self._macro_busy_reason() or self._potion_yield_pending() or
                            self.current_biome in ("GLITCHED", "DREAMSPACE", "CYBERSPACE")):
                            time.sleep(2)
                            continue

                        # Crafting drives Stella's menu with clicks; it needs
                        # a live game session, not the loading screen.
                        if not self._game_ready_for_actions():
                            time.sleep(2)
                            continue

                        if self.config.get("enable_idle_mode", False):
                            time.sleep(2)
                            continue

                        # Partial occupancy -> the scheduler thread
                        # crafts on a schedule; this loop only idles.
                        if str(self.config.get("potion_occupancy", "full") or "full") == "partial":
                            time.sleep(5)
                            continue

                        switching_enabled = self.config.get("enable_potion_switching", False)
                        simple_mode = str(self.config.get("potion_craft_mode", "recording") or "recording") == "simple"

                        # SIMPLE mode - no recording needed, the new UI
                        # is driven by the Add Everything / Craft calibrations.
                        # With switching on, the potions below are crafted one
                        # after the other instead of the single name.
                        if simple_mode and not switching_enabled:
                            potion_name = str(self.config.get("potion_simple_name", "") or "").strip()
                            if not potion_name:
                                time.sleep(2)
                                continue
                            print(f"[Potion] Starting SIMPLE craft session: {potion_name}")
                            self._action_scheduler.run_unqueued(self._potion_simple_session, potion_name)
                            time.sleep(1.0)
                            continue

                        if switching_enabled:
                            current_index = 0
                            # In simple mode the slots hold potion NAMES, in
                            # recording mode they hold recipe files.
                            slot_keys = (["potion_file_1", "potion_file_2", "potion_file_3"]
                                         if simple_mode else
                                         ["selected_potion_file",
                                          "potion_file_1",
                                          "potion_file_2",
                                          "potion_file_3"])
                            while self.detection_running and self._potion_enabled() and self._potion_gen == my_gen:
                                if simple_mode != (self.config.get("potion_craft_mode") == "simple"): break
                                if self._potion_yield_pending(): break
                                if not bool(self.config.get("enable_potion_switching", False)): break
                                interval = float(self.config.get("potion_switch_interval", "60"))
                                target_file = self.config.get(slot_keys[current_index], "").strip()

                                if not target_file or target_file.lower() == "none":
                                    print(f"[Potion] Slot #{current_index} is empty. Skipping.")
                                    current_index = (current_index + 1) % len(slot_keys)
                                    time.sleep(0.5)
                                    continue

                                if simple_mode:
                                    potion_name = (target_file[:-5]
                                                   if target_file.lower().endswith(".json")
                                                   else target_file)
                                    print(f"[Potion] Starting SIMPLE switching session: {potion_name} (Index: {current_index})")
                                    self._action_scheduler.run_unqueued(
                                        self._potion_simple_session,
                                        potion_name,
                                        duration=interval,
                                        cancelled=lambda: (
                                            not self.detection_running
                                            or not self._potion_enabled()
                                            or not bool(self.config.get("enable_potion_switching", False))
                                            or self.is_fishing_mode_enabled()
                                        ),
                                    )
                                else:
                                    print(f"[Potion] Starting Auto Craft: {target_file} (Index: {current_index})")
                                    self._action_scheduler.run_unqueued(
                                        self._potion_thread_launcher,
                                        target_file,
                                        "crafting_files_do_not_open",
                                        stop_after=interval,
                                        cancel_if=lambda: not bool(self.config.get("enable_potion_switching", False)),
                                    )
                                current_index = (current_index + 1) % len(slot_keys)
                        else:
                            file_name = self.config.get("selected_potion_file", "").strip()
                            if not file_name or file_name.lower() == "none":
                                time.sleep(2)
                                continue

                            print(f"[Potion] Starting Auto Craft: {file_name}")
                            self._action_scheduler.run_unqueued(
                                self._potion_thread_launcher,
                                file_name,
                                cancel_if=lambda: bool(self.config.get("enable_potion_switching", False)),
                            )
                            self.config["potion_last_file"] = file_name
                            self.save_config()

                        time.sleep(0.5)

                    except Exception as e:
                        self.error_logging(e, "Error in potion craft loop iteration")
                        time.sleep(2)

            except Exception as e:
                self.error_logging(e, "Error in potion craft loop")

        threading.Thread(target=_potion_craft_loop, daemon=True).start()


    def glitch_effect(self):
        glitch_texts = [
            "GLITCHED", "GlItChEd", "gLiTcHeD", "GL1TCHED", "g#lt#c%",
            "g!olitc3", "g$&*ct", "G1iTcHeD", "gL1tCh3d", "gL!tCh3d",
            "G1!tCh3D", "gL1tCh3D", "gL!tCh3D", "G1!tCh3d", "gL1tCh3d"]

        glitch_colors = [
            "#FF0000", "#00FF00", "#0000FF", "#FFFF00", "#FF00FF",
            "#00FFFF", "#a6c9a3", "#ff69b4", "#8a2be2", "#7fff00",
            "#d2691e", "#ff7f50", "#6495ed", "#dc143c", "#00ced1"
        ]

        def update_glitch():
            glitchy_ahh_text = random.choice(glitch_texts)
            color = random.choice(glitch_colors)
            self.stats_labels["GLITCHED"].config(text=f"{glitchy_ahh_text}: {self.biome_counts['GLITCHED']}",
                                                 foreground=color)
            self.root.after(25, update_glitch)

        update_glitch()

    def update_stats(self):
        total_biomes = sum(self.biome_counts.values())

        if hasattr(self, "stats_labels"):
            for biome, label in self.stats_labels.items():
                try:
                    label.config(text=f"{biome}: {self.biome_counts[biome]}")
                except Exception:
                    pass

        if hasattr(self, "total_biomes_label"):
            try:
                self.total_biomes_label.config(text=f"Total Biomes Found: {total_biomes}", foreground="light green")
            except Exception:
                pass

        if hasattr(self, "session_label"):
            try:
                self.session_label.config(text=f"Running Session: {self.get_total_session_time()}")
            except Exception:
                pass

        self.save_config()
        
        if hasattr(self, "on_stats_update") and callable(self.on_stats_update):
            try:
                self.on_stats_update()
            except Exception:
                pass

    def format_seconds_to_hhmmss(self, total_seconds):
        total_seconds = int(total_seconds)
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours:02}:{minutes:02}:{seconds:02}"


    def start_capture_thread(self, config_key, coord_vars):
        snipping_tool = SnippingWidget(self.root, config_key=config_key,
                                       callback=lambda region: self.update_coordinates(config_key, region, coord_vars),
                                       mode="point")
        snipping_tool.start()

    def update_coordinates(self, config_key, region, coord_vars):
        x, y = region[0], region[1]
        coord_vars[config_key][0].set(x)
        coord_vars[config_key][1].set(y)
        self.save_config()

    def validate_and_save_ps_link(self):
        private_server_link = self.private_server_link_entry.get()
        if not self.validate_private_server_link(private_server_link):
            messagebox.showwarning(
                "Invalid PS Link!",
                "The link you provided is not a valid Roblox link. It could be either a share link or a private server code link. "
                "Please ensure the link is correct and try again.\n\n"
                "Valid links should look like:\n"
                "- Share link: https://www.roblox.com/share?code=<share-code>&type=Server\n"
                "- Private server code link: https://www.roblox.com/games/15532962292/Sols-RNG?privateServerLinkCode=xxxxxxxx"
            )
            return

        self.save_config()

    def validate_private_server_link(self, link):
        return valid_rejoin_destination(link)

    def _build_reconnect_deep_links(self, link):
        destination = rejoin_uri(link)
        return [destination] if destination else []

    # ── Reconnect policy (v2) ────────────────────────────────────────────
    # Window for the game's own auto-rejoin. The success sign is the
    # equipped-aura RPC and it arrives 45-130 s after the client is back in
    # the place (measured on the real client logs), so three minutes leaves a
    # margin without keeping a dead session waiting. A rejoin that really
    # fails is caught by the failure markers long before this window is over.
    REJOIN_WAIT_SECONDS = 180.0
    REJOIN_POLL_SECONDS = 5.0        # log poll inside that window
    DISCONNECT_TAIL_GRACE = 45.0     # ignore the second log line of the SAME disconnect
    RECONNECT_CLOSE_DELAY = 30.0     # close Roblox -> wait 30s -> relaunch
    OFFLINE_POLL_SECONDS = 30.0      # internet poll while in offline mode
    OFFLINE_REJOIN_LIMIT = 4
    PARKED_REJOIN_INITIAL_DELAY = 180.0
    PARKED_REJOIN_MAX_DELAY = 900.0
    OFFLINE_STABLE_DELAY = 10.0      # gap between the quality probe rounds
    IN_GAME_PROBE_INTERVAL = 20.0    # client-state scan cadence while the client runs
    IN_GAME_START_GRACE = 180.0      # passive menu watchdog grace on macro start
    RECONNECT_EQUIPPED_WAIT = DEFAULT_GAME_LOAD_SECONDS
    RECONNECT_MENU_DISCOVERY_GRACE = 30.0
    MENU_AUTO_START_WAIT = 320.0     # five-minute countdown + time for Equipped
    IN_GAME_LOST_GRACE = 60.0        # sustained out-of-game time before acting

    def _rejoin_failed_reason(self, text):
        """Why the client's own rejoin did not work.

        The client logs its retry as "<< AUTO REJOIN >> Rejoin Attempt : 2" -
        attempt 1 failed - and "Teleport failed because ..." when the teleport
        into the place was rejected. Only the text after the client's rejoin
        attempt may be checked: the lines before it belong to the disconnect
        itself.
        """
        try:
            from .multi_instance import REJOIN_FAILURE_PATTERNS
        except Exception:
            REJOIN_FAILURE_PATTERNS = ()
        for pattern in REJOIN_FAILURE_PATTERNS:
            if pattern in text:
                return pattern
        return None

    def _wait_for_self_rejoin(self, window_seconds=None, *, accepted_offset=None) -> bool:
        """Watch the post-disconnect log tail for the game's own auto-rejoin.

        After the loss the client logs "<< AUTO REJOIN >> Rejoin Attempt : 1",
        teleports into a new place and writes "Entered play session." - that
        is only the entry into the place, the game can still fall out of it.
        The sign that the game is really loaded again is the place's own
        rich-presence line with the state "Equipped ..." (logged as
        [BloxstrapRPC] whether or not the RPC app is installed), so THAT is
        the only thing that counts as a successful recovery.

        With a broken connection the client stays on the error screen and
        retries ("Rejoin Attempt : 2"), then the macro takes over.

        Everything the client writes BEFORE its rejoin attempt belongs to the
        disconnect itself, so only the text after the attempt marker is
        checked for a failure. The disconnect itself always ends with "Lost
        connection with reason : Lost connection to the game server, please
        reconnect" - treating that line as a failed rejoin made the macro kill
        a client that had already rejoined by itself.
        """
        try:
            from .mixin_detection import _client_session_events

            log_file = getattr(self, "_disconnect_log_file", None)
            offset = int(getattr(self, "_disconnect_line_offset", 0) or 0)
            if not log_file or not os.path.exists(log_file):
                return False
            if accepted_offset is not None:
                offset = accepted_offset
            generation = getattr(self, "_detection_gen", None)
            account = self._reconnect_account_key()

            def active():
                return (self._launcher_recovery_active() and getattr(self, "_detection_gen", None) == generation
                        and self._reconnect_account_key() == account and self._disconnect_log_file == log_file)

            deadline = time.time() + float(window_seconds or self.REJOIN_WAIT_SECONDS)
            announced = False
            window_ready = False
            missing = 0
            while active() and (window_ready or time.time() < deadline):
                try:
                    with open(log_file, "rb") as f:
                        f.seek(offset)
                        data = f.read()
                except OSError:
                    data = b""
                # Only complete records from this client, after the disconnect.
                data = data[:data.rfind(b"\n") + 1]
                events = _client_session_events(data)
                if events:
                    pos, event = max(events)
                    if event == "in_game":
                        tail = data[pos:].decode("utf-8", errors="ignore").lower()
                        if (not any(pat in tail for pat in self._disconnect_log_patterns())
                                and not self._rejoin_failed_reason(tail)
                                and self._disconnect_log_file == log_file
                                and self.get_latest_log_file() == log_file and active()):
                            if not window_ready:
                                if not self._ensure_roblox_window_ready():
                                    return False
                                # Restoring the window takes time. Re-read the same
                                # client's log before unpausing, even at the deadline.
                                window_ready = True
                                continue
                            self._consume_disconnect_tail(offset, len(data))
                            self._client_state_cache = None
                            return True
                    if (event == "menu" and self.config.get("auto_reconnect")
                            and self.get_latest_log_file() == log_file and active()):
                        self._start_visible_client_menu((log_file, offset + pos))
                window_ready = False
                if accepted_offset is not None and self._offline_join_failed(data):
                    return False
                text = data.decode("utf-8", errors="ignore").lower()
                marker = text.find("auto rejoin >> rejoin attempt")
                if marker >= 0:
                    if not announced:
                        announced = True
                        self.append_log("[Disconnect] Roblox client is attempting its own auto-rejoin - waiting for it.")
                    failed = self._rejoin_failed_reason(text[marker:])
                    if failed:
                        self.append_log(
                            f"[Disconnect] The client's own rejoin failed ({failed}) - the macro takes over.")
                        return False
                # A normal close can write Client:Disconnect a moment before
                # its window disappears. There is nobody left to self-rejoin.
                # Two misses keep a transient window enumeration failure harmless.
                if self._mi_main_closed():
                    return False
                missing = 0 if self.check_roblox_procs(force=True) else missing + 1
                if missing >= 2:
                    self.append_log("[Disconnect] The Roblox window closed during recovery.")
                    return False
                at_menu = bool(events and event == "menu" and self.config.get("auto_reconnect"))
                time.sleep(min(2.0, self.REJOIN_POLL_SECONDS) if at_menu else self.REJOIN_POLL_SECONDS)
            return False
        except Exception:
            return False

    def _consume_disconnect_tail(self, offset, length):
        """Move the disconnect reader past the tail we just looked at.

        A teleport writes its own "Client:Disconnect" line, which looks like a
        new disconnect to the scanner. The tail is consumed here, so that line
        is never read again - the 45 s grace only covered the case where the
        recovery happened fast.
        """
        try:
            end = int(offset) + int(length)
            if end > int(getattr(self, "_last_position_disconnect", 0) or 0):
                self._last_position_disconnect = end
        except Exception:
            pass

    def _network_ready_for_reconnect(self) -> bool:
        """Two good rounds before anything is killed or relaunched.

        A single probe during a dropout often succeeds and the client is
        killed into a dead line (the 26.10.2026 02:38 incident).
        """
        try:
            from .base_support import ROBLOX_NETWORK_PROBE_HOSTS, is_network_available
            return bool(is_network_available(
                ROBLOX_NETWORK_PROBE_HOSTS, rounds=2, delay=4.0, require_roblox=True, timeout=6))
        except Exception:
            return False

    def _internet_stable(self) -> bool:
        """Connection-quality check used before trusting a restored line:
        three successful probe rounds with a gap between them."""
        try:
            from .base_support import ROBLOX_NETWORK_PROBE_HOSTS, is_network_available
            return bool(is_network_available(
                ROBLOX_NETWORK_PROBE_HOSTS, rounds=3, delay=self.OFFLINE_STABLE_DELAY,
                require_roblox=True, timeout=6, cancel_event=getattr(self, "_offline_cancel", None)))
        except Exception:
            return False

    def _enter_offline_mode(self, reason=None):
        """Park the macro until the internet is usable again.

        Pause input, not the current run. Stopping and restarting detection
        here reset item cooldowns and left the separate fishing worker behind.
        F2 still cancels the wait; no Discord request belongs on this path."""
        try:
            if not self.detection_running:
                return
            if getattr(self, "_offline_watch_active", False):
                self.append_log(f"[Offline] {reason or 'Roblox is still unreachable.'}")
                return
            self._offline_watch_active = True
            self._offline_since_ts = time.time()
            self._deferred_outage = None
            # A fresh event per outage: a previous watcher's cleanup must not
            # erase a cancel that belongs to this wait.
            self._offline_cancel = threading.Event()
            self._offline_seen_log = None
            self._offline_native = None
            # A timed-out launch may already have a verified Player. A retry
            # clears the launch fields before probing the network, so retain
            # its original process, log and last complete record across sleep.
            self._offline_player = None
            guard = getattr(self, "_parked_retry_guard", None)
            bound = getattr(self, "_reconnect_bound_player", None)
            if bound and bound[0] == getattr(self, "_reconnect_launcher_started_at", None):
                ticket = (bound[0], self._reconnect_account, getattr(self, "_detection_gen", None))
                guard = (ticket, bound, self.config.get("private_server_link"))
            if guard and guard[1]:
                scan = getattr(self, "_client_state_scan", None) or {}
                path = scan.get("path")
                if (path and os.path.normcase(os.path.abspath(path)) == guard[1][3]
                        and scan.get("offset") is not None):
                    self._offline_player = (guard, scan.get("identity"), scan["offset"])
            if (getattr(self, "_ordinary_disconnect_recovery", False)
                    and not getattr(self, "_reconnect_launcher_started_at", None)):
                self._offline_native = (getattr(self, "_disconnect_log_file", None),
                                        getattr(self, "_disconnect_line_offset", None),
                                        self._reconnect_account_key(), getattr(self, "_detection_gen", None))
            launch = None if self._offline_player else getattr(self, "_reconnect_launcher_started_at", None)
            self._offline_handoff_since = launch or self._offline_since_ts
            self.reconnecting_state = True
            msg = reason or "Cannot verify the Roblox connection; macro paused."
            self.append_log(f"[Offline] {msg}")
            self.append_log(
                "[Offline] Reporting is deferred until Roblox rejoins successfully.")
            self.set_title_threadsafe(f"EndSol Macro {current_ver} (Offline - waiting for internet)")
            threading.Thread(
                target=self._offline_network_watch_loop, args=(self._offline_cancel,), name="OfflineNetWatch", daemon=True
            ).start()
            if self.is_offline_waiting():
                self._notify_wait_status("OFFLINE")
        except Exception as e:
            self.error_logging(e, "_enter_offline_mode")

    def _notify_wait_status(self, status):
        # A pause does not pass through start_detection / stop_detection.
        callback = getattr(self, "on_status_change", None)
        if callable(callback):
            try:
                callback(status)
            except Exception:
                pass  # A closed panel must not interrupt recovery.

    def is_offline_waiting(self) -> bool:
        """True while the macro is parked by the offline watcher."""
        return bool(getattr(self, "_offline_watch_active", False))

    def cancel_offline_wait(self) -> bool:
        """Stop button / F2 while parked offline: release the watcher."""
        if not getattr(self, "_offline_watch_active", False):
            return False
        ev = getattr(self, "_offline_cancel", None)
        if ev is not None:
            ev.set()
        self._offline_watch_active = False
        self._offline_watch_retry = False
        try:
            self.append_log("[Offline] Waiting for the internet cancelled by the user - macro stopped.")
        except Exception:
            pass
        try:
            self.set_title_threadsafe(f"EndSol Macro {current_ver} (Stopped)")
        except Exception:
            pass
        return True

    def _offline_downtime_text(self, started_ts, ended_ts) -> str:
        seconds = max(0, int(float(ended_ts) - float(started_ts)))
        hours, rem = divmod(seconds, 3600)
        minutes, secs = divmod(rem, 60)
        if hours:
            return f"{hours}h {minutes}m"
        if minutes:
            return f"{minutes}m {secs}s"
        return f"{secs}s"

    def _report_offline_restored(self) -> None:
        """Log the outage and send it once the line is back.

        Discord renders <t:...:f> in each viewer's local time zone, so the
        embed shows real timestamps instead of the host clock."""
        started = getattr(self, "_offline_since_ts", None)
        now_ts = time.time()
        downtime = self._offline_downtime_text(started, now_ts) if started else ""
        self.append_log("[Offline] Connection restored and the game was rejoined.")
        if started:
            self.append_log(
                f"[Offline] Connection was lost at {datetime.fromtimestamp(started):%Y-%m-%d %H:%M:%S} "
                f"and restored at {datetime.fromtimestamp(now_ts):%Y-%m-%d %H:%M:%S} (down {downtime}).")
            detail = (
                f" Connection was lost <t:{int(started)}:f> and restored <t:{int(now_ts)}:f> "
                f"(about {downtime} without internet).")
        else:
            detail = " The connection is usable again."
        try:
            reset_discord_breaker()
        except Exception:
            pass
        try:
            self.send_webhook_status_async(
                f"Internet is back.{detail} The game was rejoined.",
                color=0x4aff65)
        except Exception:
            pass
        self._offline_since_ts = None

    def _offline_network_watch_loop(self, cancel=None):
        cancel = cancel if cancel is not None else self._offline_cancel
        generation = getattr(self, "_detection_gen", None)
        watching_run = bool(self.detection_running)
        failures = 0

        def active():
            return (self._offline_cancel is cancel and self._offline_watch_active and not cancel.is_set()
                    and not getattr(self, "_reconnect_wait", None)
                    and (not watching_run or (self.detection_running
                         and getattr(self, "_detection_gen", None) == generation)))

        def follow_player():
            if not (active() and self.detection_running and sys.platform == "win32"):
                return False
            since = getattr(self, "_offline_handoff_since", None)
            if not since or not self.check_roblox_procs():
                return False
            mi_mode = bool(self.config.get("multiple_instances_enabled"))
            if not self._pending_reconnect_window(since, mi_mode=mi_mode):
                return False
            path = self.get_log_created_since(since)
            if not path or path == self._offline_seen_log or not active():
                return False
            self._offline_seen_log = path
            return self._finish_pending_reconnect(since, mi_mode=mi_mode)

        def wait_or_follow(delay):
            deadline = time.monotonic() + delay
            while active():
                if follow_player():
                    self._report_offline_restored()
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                cancel.wait(min(remaining, 2.0))
            return True

        def probe_or_follow():
            # A Player may finish launching in the middle of the stability
            # checks. Look for its menu during the gaps, not just afterwards.
            if sys.platform != "win32" or not watching_run or not getattr(self, "_offline_handoff_since", None):
                return self._internet_stable()
            done = threading.Event()
            stable = False

            def check():
                nonlocal stable
                try:
                    stable = self._internet_stable()
                finally:
                    done.set()

            threading.Thread(target=check, name="OfflineProbe", daemon=True).start()
            while active() and not done.wait(1.0):
                if wait_or_follow(0):
                    cancel.set()
                    return None
            return stable if active() else None

        try:
            # The failed attempt still owns its launcher state until its
            # finally block. Don't dispatch on top of it.
            while active() and getattr(self, "_reconnect_in_progress", False):
                cancel.wait(0.1)
            while active():
                if wait_or_follow(0) or getattr(self, "_reconnect_wait", None):
                    return
                online = probe_or_follow()
                if online is None:
                    return
                if online:
                    if not active() or wait_or_follow(0):
                        return
                    if failures >= self.OFFLINE_REJOIN_LIMIT:
                        if self._resume_recovered_client():
                            self._report_offline_restored()
                            return
                        if wait_or_follow(self.PARKED_REJOIN_MAX_DELAY):
                            return
                        failures = 0
                        continue
                    if self._restart_after_offline():
                        self._report_offline_restored()
                        return
                    if not getattr(self, "_offline_watch_retry", False):
                        return
                    self._offline_watch_retry = False
                    failures += 1
                    delay = min(300, self.OFFLINE_POLL_SECONDS * 2 ** min(failures, 4))
                    if failures == self.OFFLINE_REJOIN_LIMIT:
                        self.append_log("[Offline] Rejoin not confirmed after retries; allowing a longer recovery interval.")
                    else:
                        self.append_log(f"[Offline] Rejoin not confirmed; retrying in {int(delay)}s.")
                else:
                    failures = 0
                    delay = self.OFFLINE_POLL_SECONDS
                if wait_or_follow(delay):
                    return
        except Exception as e:
            self.error_logging(e, "_offline_network_watch_loop")
            if active():
                self._stop_launcher_reconnect("Offline recovery could not confirm game entry.")
        finally:
            if self._offline_cancel is cancel:
                was_waiting = self._offline_watch_active
                self._offline_watch_active = False
                self._offline_since_ts = None
                if was_waiting and self.detection_running and getattr(self, "_detection_gen", None) == generation:
                    self._notify_wait_status("REJOIN_WAIT" if getattr(self, "_reconnect_wait", None) else "RUNNING")

    @staticmethod
    def _offline_join_failed(tail):
        from .mixin_detection import JOIN_FAILURE_RE
        return bool(JOIN_FAILURE_RE.search(tail) or b"auto rejoin >> rejoin attempt" in tail.lower()
                    or b"[FLog::Network] Lost connection" in tail
                    or b"[FLog::Network] Client has been disconnected with reason:" in tail)

    def _wait_for_offline_native_join(self):
        # The same Player can reconnect while the network watcher is probing.
        ticket = getattr(self, "_offline_native", None)
        if not ticket:
            return False
        self._offline_native = None
        path, offset, account, generation = ticket
        if (not path or offset is None or path != self._disconnect_log_file
                or account != self._reconnect_account_key() or generation != getattr(self, "_detection_gen", None)
                or self.get_latest_log_file() != path or not self._verified_player_log(path, refresh=True)):
            return False
        from .mixin_detection import SERVER_ACCEPTED_RE
        try:
            with open(path, "rb") as stream:
                stream.seek(0, 2)
                start = max(offset, stream.tell() - 1024 * 1024)
                stream.seek(start)
                data = stream.read()
        except OSError:
            return False
        data = data[:data.rfind(b"\n") + 1]
        accepted = list(SERVER_ACCEPTED_RE.finditer(data))
        if not accepted:
            return False
        pos = accepted[-1].start()
        if self._offline_join_failed(data[pos:]):
            return False
        # The old transport can still print Client:Disconnect. Only a later
        # Equipped can resume input; acceptance buys one bounded loading wait.
        self.append_log("[Reconnect] The original Player connected while offline. Waiting for game entry.")
        return self._wait_for_self_rejoin(accepted_offset=start + pos)

    def _resume_recovered_client(self):
        if not self.check_roblox_procs():
            return False
        if not self.is_in_game_now(force=True):
            if not self._wait_for_offline_native_join():
                return False
        elif not self._ensure_roblox_window_ready():
            return False
        if not self._launcher_recovery_active() or not self.is_in_game_now(force=True):
            return False
        self._resume_timer_after_reconnect()
        self._disconnect_handled = False
        return True

    def _restore_offline_player(self):
        parked = getattr(self, "_offline_player", None)
        if not parked:
            return False
        (ticket, binding, link), identity, offset = parked
        _, account, generation = ticket
        if (self._offline_cancel.is_set() or not self.detection_running
                or generation != getattr(self, "_detection_gen", None)):
            return True
        self._offline_player = None
        self._reconnect_account = account
        self._reconnect_bound_player = binding
        self._reconnect_candidate = binding[:3]
        self._reconnect_launcher_started_at = None
        self._launcher_reconnect_blocked = True
        self._parked_entry = dict(binding=binding, identity=identity, offset=offset)
        self._deferred_outage = self._offline_since_ts
        # The previous retry deadline could have elapsed entirely in sleep.
        key = generation, account, link
        state = getattr(self, "_parked_retry_state", None)
        attempts = state[1] if state and state[0] == key else 0
        delay = min(self.PARKED_REJOIN_MAX_DELAY, self.PARKED_REJOIN_INITIAL_DELAY * 2 ** min(attempts, 4))
        self._parked_retry_state = (key, attempts, time.monotonic() + delay, binding)
        self._reconnect_wait = ticket
        self.append_log("[Reconnect] Network restored. Checking the same Player for a fresh game entry before relaunch.")
        return True

    def _restart_after_offline(self):
        self._offline_watch_retry = False
        if self._offline_cancel.is_set() or not self._offline_watch_active:
            return False
        if not self._build_reconnect_deep_links(self.config.get("private_server_link")):
            self.append_log("[Offline] A valid Sol's RNG private server link is required - cannot rejoin automatically.")
            return self._stop_launcher_reconnect("No valid private server link is available.")
        self._join_pending = True
        self.reconnecting_state = True
        try:
            if not self.detection_running:
                self._offline_restart_allowed = True
                try:
                    self.start_detection()
                finally:
                    self._offline_restart_allowed = False
            if not self.detection_running or self._offline_cancel.is_set():
                return False
            if self._restore_offline_player():
                return False
            if self._resume_recovered_client():
                return True
            if self._offline_cancel.is_set() or not self.detection_running or self._mode_reconnect_is_parked():
                return False
            if self._run_reconnect_cycle():
                return True
            if self._mode_reconnect_is_parked():
                return False
            if (not self._offline_cancel.is_set() and self._offline_watch_active
                    and not getattr(self, "_launcher_reconnect_blocked", False)):
                self._offline_watch_retry = True
                self.reconnecting_state = True
                self.set_title_threadsafe(f"EndSol Macro {current_ver} (Waiting to rejoin)")
        except Exception as e:
            self.error_logging(e, "_restart_after_offline")
            self._offline_watch_retry = self.detection_running and not self._offline_cancel.is_set()
        finally:
            self._join_pending = False
        return False

    def _sleep_reconnect_delay(self, seconds):
        deadline = time.monotonic() + seconds
        while self.detection_running:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            time.sleep(min(0.5, remaining))
        return False

    def _reconnect_launch_state(self):
        from .reconnect_launcher import observe_launch_state

        return observe_launch_state(psutil, win32gui, win32process)

    def _reconnect_trace_for(self, since):
        if since is None or not detailed_log_enabled(getattr(self, "config", {}) or {}, "reconnect"):
            return None
        trace = getattr(self, "_reconnect_trace", None)
        if trace is None or trace["since"] != since:
            trace = {"since": since, "seen": set(), "player": None}
            self._reconnect_trace = trace
        return trace

    def _trace_reconnect(self, since, stage, message):
        trace = self._reconnect_trace_for(since)
        if since is not None and trace is None and (
                stage.startswith("wait_") or stage in {"dispatch", "retry", "window", "fresh_log",
                                                         "join", "equipped", "timeout", "menu"}):
            trace = getattr(self, "_reconnect_journal", None)
            if trace is None or trace["since"] != since:
                trace = {"since": since, "seen": set()}
                self._reconnect_journal = trace
        if trace is None or stage in trace["seen"]:
            return
        trace["seen"].add(stage)
        elapsed = max(0.0, time.time() - since)
        # Keep links, account identifiers and raw Roblox lines out of diagnostics.
        try:
            self.append_log(f"[Reconnect] [Details {int(since * 1000):x} +{elapsed:.1f}s] {message}")
        except Exception:
            pass

    def _watch_reconnect_player(self, since, *, mi_mode):
        trace = self._reconnect_trace_for(since)
        if trace is None:
            return
        try:
            if trace["player"] is not None:
                pid, born = trace["player"]
                try:
                    proc = psutil.Process(pid)
                    ended = (proc.create_time() != born or not proc.is_running()
                             or proc.status() == psutil.STATUS_ZOMBIE)
                except psutil.NoSuchProcess:
                    ended = True
                if ended:
                    self._trace_reconnect(since, "exit", f"Roblox Player PID {pid} exited.")
                return
            # Before a window exists, a second account could be starting too.
            if mi_mode:
                return
            from .reconnect_launcher import PLAYER
            owner = str(psutil.Process().username() or "").casefold()
            if not owner:
                return
            candidates = [
                (p.info["pid"], p.info["create_time"])
                for p in psutil.process_iter(["pid", "name", "username", "create_time"])
                if (str(p.info.get("name") or "").casefold().removesuffix(".exe") in PLAYER
                    and str(p.info.get("username") or "").casefold() == owner
                    and (p.info.get("create_time") or 0) >= since)
            ]
            if len(candidates) == 1:
                trace["player"] = candidates[0]
                self._trace_reconnect(since, "process", f"New Roblox Player process observed (PID {candidates[0][0]}).")
        except (OSError, psutil.Error):
            pass

    def _launcher_recovery_active(self):
        return self.detection_running and (not getattr(self, "_offline_watch_active", False)
            or not self._offline_cancel.is_set())

    def _park_missing_main(self, reason):
        """Keep the loop alive. No focus, input or launch belongs to this wait."""
        if not getattr(self, "detection_running", False):
            return False
        if not (getattr(self, "config", {}) or {}).get("multiple_instances_enabled"):
            return False
        self._pinned_main_auto_due = None
        self._pinned_main_confirming = False
        if not getattr(self, "_waiting_for_pinned_main", False):
            self._pause_timer_for_disconnect(reason)
            self.append_log(f"[Multi-instance] {reason} Waiting for the configured main account; other windows stay secondary.")
        self.reconnecting_state = True
        self._waiting_for_pinned_main = True
        return True

    def _pinned_main_tick(self):
        """Return wait/rejoin only for the pinned account. Never promote another Player."""
        if not self.config.get("multiple_instances_enabled"):
            return ""
        pid = self._farmed_main_pid()
        if pid:
            self._pinned_main_seen = True
        if not getattr(self, "_waiting_for_pinned_main", False) and not getattr(self, "_pinned_main_confirming", False):
            if pid:
                return ""
            retry = (getattr(self, "_pinned_main_seen", False) and self.config.get("auto_reconnect")
                     and self._build_reconnect_deep_links(self.config.get("private_server_link")))
            if self._park_missing_main("The configured main Player is not available."):
                if retry:
                    self._pinned_main_auto_due = time.monotonic() + 12.0
                return "wait"
            return "wait"
        if not pid:
            if getattr(self, "_pinned_main_confirming", False):
                self._park_missing_main("The returning main Player is no longer available.")
                return "wait"
            due = getattr(self, "_pinned_main_auto_due", None)
            if due is not None and time.monotonic() >= due and self.config.get("auto_reconnect"):
                self._pinned_main_auto_due = None
                self._waiting_for_pinned_main = False
                return "rejoin"
            return "wait"
        self._pinned_main_auto_due = None
        self._waiting_for_pinned_main = False
        self._pinned_main_confirming = True
        try:
            if not self.is_in_game_now(force=True):
                if self.config.get("auto_reconnect"):
                    self._start_visible_client_menu()
                return "wait"
            if (self.detection_running and self._ensure_roblox_window_ready()
                    and self._farmed_main_pid() == pid and self.is_in_game_now(force=True)
                    and self.detection_running):
                self._resume_timer_after_reconnect()
                self._pinned_main_retry_count = 0
                self._disconnect_handled = False
                return ""
            return "wait"
        finally:
            # While a returned window is loading, normal actions stay blocked and
            # secondary keep-alives must not steal focus from its Start button.
            self._pinned_main_confirming = bool(self.detection_running and self.reconnecting_state
                                                and not self._mode_reconnect_is_parked())

    def _stop_launcher_reconnect(self, reason):
        """End automatic launches. The disconnect worker can still verify a late login."""
        if not self.detection_running or getattr(self, "_reconnect_wait", None):
            return False
        since = getattr(self, "_reconnect_launcher_started_at", None)
        account = getattr(self, "_reconnect_account", None) or self._reconnect_account_key()
        guard = getattr(self, "_parked_retry_guard", None)
        if not since and guard:
            since = guard[0][0]
            self._reconnect_bound_player = guard[1]
        if not since and ActionsMixin._park_missing_main(self, reason):
            # The configured main was previously verified. No startup happened
            # this round, but a transient failure must not make it wait forever.
            if (getattr(self, "_pinned_main_seen", False) and self.config.get("auto_reconnect")
                    and self._build_reconnect_deep_links(self.config.get("private_server_link"))):
                count = getattr(self, "_pinned_main_retry_count", 0)
                delay = min(self.PARKED_REJOIN_MAX_DELAY, self.PARKED_REJOIN_INITIAL_DELAY * 2 ** min(count,4))
                self._pinned_main_retry_count = count + 1
                self._pinned_main_auto_due = time.monotonic() + delay
            return False
        if not since:
            # Nothing was dispatched. Only a later, manually opened client can resume.
            since = time.time()
            self._logs_before_dispatch = (since, set(getattr(self, "_client_log_files", lambda: [])()))
        self._launcher_reconnect_blocked = True
        self._offline_watch_retry = False
        self.reconnecting_state = True
        self._reconnect_wait = (since, account, getattr(self, "_detection_gen", None))
        binding = getattr(self, "_reconnect_bound_player", None)
        self._parked_entry = dict(binding=binding, played=bool(
            binding and binding == getattr(self, "_last_play_binding", None)))
        self._notify_wait_status("REJOIN_WAIT")
        status = "Waiting for game entry" if binding else "Waiting for Roblox"
        self.set_title_threadsafe(f"EndSol Macro {current_ver} ({status})")
        if self.config.get("auto_reconnect"):
            key = (getattr(self, "_detection_gen", None), account, self.config.get("private_server_link"))
            previous = getattr(self, "_parked_retry_state", None)
            attempts = previous[1] if previous and previous[0] == key else 0
            delay = min(self.PARKED_REJOIN_MAX_DELAY, self.PARKED_REJOIN_INITIAL_DELAY * 2 ** min(attempts, 4))
            self._parked_retry_state = (key, attempts, time.monotonic() + delay,
                                        getattr(self, "_reconnect_bound_player", None))
            self.append_log(f"[Reconnect] {reason} Monitoring game entry; retry checks resume in {int(delay)}s.")
        else:
            self.append_log(f"[Reconnect] {reason} Automatic launches paused. Enter the game on the same account to resume, or press Stop.")
        self.send_webhook_status_async(reason + " Waiting for a verified game session.", color=0xffaa00)
        return False

    def _parked_retry_preflight(self, ticket, binding, private_link):
        """Authorize retry only over the same unready Player, or no Player at all."""
        since, account, generation = ticket
        if (not self.detection_running or generation != getattr(self, "_detection_gen", None)
                or account != self._reconnect_account_key() or not self.config.get("auto_reconnect")
                or self.config.get("private_server_link") != private_link
                or not self._build_reconnect_deep_links(private_link) or self._mode_reconnect_is_parked()):
            return False
        if binding is None:
            try:
                state = self._reconnect_launch_state()
                if state.hidden_players or state.visible_launchers:
                    return False
                windows = self._find_roblox_hwnds()
                if not state.visible_players and not windows:
                    return True
                if not account[0] or self._farmed_main_pid():
                    return False
                # Other verified accounts can remain open. Any unclassified
                # Player still prevents launching a possible duplicate main.
                live_pids = {win32process.GetWindowThreadProcessId(hwnd)[1] for hwnd in windows}
                return live_pids == state.visible_players and self._reconnect_other_players_verified(live_pids)
            except Exception:
                return False
        self._reconnect_account = account
        self._reconnect_bound_player = binding
        if not self._pending_reconnect_window(since, mi_mode=account[0]):
            return False
        path = self.get_log_created_since(since)
        if (not path or os.path.normcase(os.path.abspath(path)) != binding[3]
                or not self._reconnect_log_ready(since, path)
                or self._reconnect_bound_player != binding or self.reconnect_logs_state(since)):
            return False
        # A scanner failure or changed log must never authorize closing a client.
        scan = getattr(self, "_client_state_scan", None) or {}
        return bool(scan.get("path") and os.path.normcase(os.path.abspath(scan["path"])) == binding[3]
                    and self._reconnect_candidate == binding[:3])

    def _retry_parked_reconnect(self, ticket, binding):
        key = (ticket[2], ticket[1], self.config.get("private_server_link"))
        state = getattr(self, "_parked_retry_state", None)
        if not self.config.get("auto_reconnect"):
            return
        now = time.monotonic()
        if not state or state[0] != key or state[3] != binding:
            # A late-arriving Player deserves a full observation window of its own.
            attempts = state[1] if state and state[0] == key else 0
            delay = min(self.PARKED_REJOIN_MAX_DELAY, self.PARKED_REJOIN_INITIAL_DELAY * 2 ** min(attempts, 4))
            self._parked_retry_state = (key, attempts, now + delay, binding)
            return
        if now < state[2]:
            return
        self._parked_retry_state = (key, state[1], now + 30.0, binding)
        if not self._parked_retry_preflight(ticket, binding, key[2]):
            return
        delay = min(self.PARKED_REJOIN_MAX_DELAY, self.PARKED_REJOIN_INITIAL_DELAY * 2 ** min(state[1] + 1, 4))
        self._parked_retry_state = (key, state[1] + 1, now + delay, binding)
        self._parked_retry_guard = (ticket, binding, key[2])
        self._reconnect_wait = None
        self.append_log("[Reconnect] Previous launch did not reach the game; retrying the same account.")
        try:
            self._run_reconnect_cycle()
        finally:
            if getattr(self, "_parked_retry_guard", None) == (ticket, binding, key[2]):
                self._parked_retry_guard = None
            if (self.detection_running and ticket[2] == getattr(self, "_detection_gen", None)
                    and self.reconnecting_state and not getattr(self, "_reconnect_wait", None)
                    and not getattr(self, "_offline_watch_active", False) and not self._mode_reconnect_is_parked()):
                self._reconnect_wait = ticket
                self._reconnect_bound_player = binding

    def _late_menu_pending(self, ticket, binding, scan):
        """One late Play opportunity per verified launch, never per repeated RPC."""
        if not binding or not self.config.get("auto_reconnect") or not scan.get("menu_marker"):
            return False
        entry = getattr(self, "_parked_entry", None)
        if not entry or entry["binding"] != binding:
            entry = self._parked_entry = dict(binding=binding)
        now = time.monotonic()
        notice = scan.get("menu_auto_start_at")
        if isinstance(notice, (float, int)) and notice >= ticket[0]:
            age = time.time() - notice
            if 0 <= age < self.MENU_AUTO_START_WAIT and "countdown" not in entry:
                entry["countdown"] = now + self.MENU_AUTO_START_WAIT - age
                entry["played"] = True
                self.append_log("[Reconnect] The game announced a late automatic start. Waiting for it to finish.")
            if now < entry.get("countdown", 0):
                return True
        if entry.get("played"):
            return now < entry.get("until", 0)
        # A late menu can arrive on the exact retry tick, before the window
        # can accept input. Give it three polls, stopping at the first send.
        entry["checks"] = entry.get("checks", 0) + 1
        if entry["checks"] <= 3 and self._press_verified_join(scan["menu_marker"], ticket[0]):
            entry["played"] = True
            entry["until"] = now + self.REJOIN_WAIT_SECONDS
            self.append_log("[Reconnect] Play input sent to the late menu. Waiting for game entry.")
            return True
        return entry["checks"] < 3

    def _wait_for_reconnect_tick(self):
        ticket = getattr(self, "_reconnect_wait", None)
        if not ticket:
            return False
        since, account, generation = ticket

        def active():
            return (self.detection_running and getattr(self, "_reconnect_wait", None) is ticket
                    and generation == getattr(self, "_detection_gen", None)
                    and account == self._reconnect_account_key())

        if not active():
            return True
        # No launch, Play click, or focus change while the Player is unconfirmed.
        self._reconnect_account = account
        bound = getattr(self, "_reconnect_bound_player", None)
        if bound:
            try:
                player = psutil.Process(bound[1])
                exited = not player.is_running() or player.create_time() != bound[2]
            except psutil.NoSuchProcess:
                exited = True
            except (psutil.Error, OSError):
                return True
            if exited and active():
                # Even a recycled PID with a nearby birth time cannot inherit
                # a log already attributed to a different process.
                previous = getattr(self, "_logs_before_dispatch", None)
                excluded = previous[1] if previous and previous[0] == since else set()
                self._logs_before_dispatch = (since, set(excluded) | {bound[3]})
                self._reconnect_bound_player = self._reconnect_candidate = None
        if not active():
            return True
        if not self._pending_reconnect_window(since, mi_mode=account[0]):
            self._retry_parked_reconnect(ticket, getattr(self, "_reconnect_bound_player", None))
            return True
        path = self.get_log_created_since(since)
        if not active() or not self._reconnect_log_ready(since, path):
            return True
        ready = self.reconnect_logs_state(since)
        if not active():
            return True
        binding = getattr(self, "_reconnect_bound_player", None)
        entry = getattr(self, "_parked_entry", None)
        scan = getattr(self, "_client_state_scan", None) or {}
        if entry and entry["binding"] == binding and "offset" in entry:
            if scan.get("identity") != entry["identity"]:
                return True
            if scan.get("event_offset", -1) < entry["offset"]:
                self._retry_parked_reconnect(ticket, binding)
                return True
        if not ready:
            if not self._late_menu_pending(ticket, binding, scan) and active():
                self._retry_parked_reconnect(ticket, binding)
            return True
        if not active() or not self._ensure_roblox_window_ready():
            return True
        if not active() or not self.reconnect_logs_state(since) or not active():
            return True
        self._resume_timer_after_reconnect()
        if active() and not self.reconnecting_state:
            self._reconnect_wait = self._reconnect_candidate = self._reconnect_bound_player = None
            self._reconnect_account = None
            self._launcher_reconnect_blocked = False
            self._parked_retry_state = None
            self._disconnect_handled = False
            self._notify_wait_status("RUNNING")
            self.append_log("[Reconnect] Verified game entry. Resuming the current session.")
        return True

    def _settle_reconnect_dialogs(self, since, *, mi_mode, phase):
        from .reconnect_launcher import handle_launch_windows

        if mi_mode or not getattr(self, "_reconnect_launch_link", None):
            return 0
        try:
            player_pid = None
            if phase in ("ready", "player_error"):
                if not self._pending_reconnect_window(since, mi_mode=mi_mode):
                    return 0
                hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
                player_pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                if phase == "player_error" and self._reconnect_candidate != (since, player_pid, psutil.Process(player_pid).create_time()):
                    return 0
            def active():
                return (self._launcher_recovery_active() and (phase not in ("timeout", "fatal_close", "blocked_connection")
                        or not self._pending_reconnect_window(since, mi_mode=mi_mode)))
            count = handle_launch_windows(
                psutil, win32gui, win32process, win32con, since=getattr(self, "_wrapper_dispatch_at", None) or since,
                baseline=getattr(self, "_reconnect_launcher_baseline", None), active=active,
                phase=phase, player_pid=player_pid, launch_link=self._reconnect_launch_link,
                seen=self._reconnect_dialogs_handled)
            if count and phase != "fatal_probe":
                self.append_log(f"[Reconnect] Requested startup window update ({phase}): {count} visible window(s).")
            return count
        except Exception as error:
            self.error_logging(error, "Inspecting startup windows")
            return 0

    def _recover_startup_timeout(self, since, *, mi_mode, reason, fatal=False):
        if not self._launcher_recovery_active():
            return False
        if not self._network_ready_for_reconnect():
            self._enter_offline_mode("Roblox connectivity did not pass the recovery check.")
            return False
        if not self._launcher_recovery_active():
            return False
        if self._pending_reconnect_window(since, mi_mode=mi_mode):
            return "client"
        if fatal:
            if not self._settle_reconnect_dialogs(since, mi_mode=mi_mode, phase="fatal_close"):
                # The inspected HWND vanished, or the Player appeared while
                # verifying connectivity. Resume observation, not a second launch.
                return "observe"
        else:
            self._settle_reconnect_dialogs(since, mi_mode=mi_mode, phase="timeout")
        self._reconnect_timed_out_launch = since
        self.append_log(f"[Reconnect] {reason}")
        if not self._sleep_reconnect_delay(15) or not self._launcher_recovery_active():
            return False
        if self._pending_reconnect_window(since, mi_mode=mi_mode):
            return "client"
        if fatal:
            # The exception can unwind its own progress window. If it did
            # not, ask only a still-matched, childless progress window to close.
            self._settle_reconnect_dialogs(since, mi_mode=mi_mode, phase="timeout")
            if self._pending_reconnect_window(since, mi_mode=mi_mode):
                return "client"
        # A Player without its usable window yet can still own the next log.
        if self._new_player_in_progress(since):
            self._trace_reconnect(since, "wait_handoff", "New Player process detected. Waiting for its window and log before any retry.")
            deadline = time.time() + 60
            while self._launcher_recovery_active() and time.time() < deadline:
                if self._pending_reconnect_window(since, mi_mode=mi_mode):
                    return "client"
                time.sleep(1)
            if not self._launcher_recovery_active():
                return False
            if self._pending_reconnect_window(since, mi_mode=mi_mode):
                return "client"
            if self._new_player_in_progress(since):
                return self._stop_launcher_reconnect("A new Player exists but its window and log could not be verified. No duplicate launch was sent.")
        if getattr(self, "_reconnect_launcher_retry_sent", False):
            return self._stop_launcher_reconnect(f"{reason} Roblox failed to start after the recovery retry.")
        return True

    def _new_player_in_progress(self, since):
        try:
            state = self._reconnect_launch_state()
            owner = psutil.Process().username().strip().casefold()
            for pid in state.hidden_players | state.visible_players:
                try:
                    process = psutil.Process(pid)
                    if (owner and process.create_time() >= since and in_runtime_session(pid)
                            and process.username().strip().casefold() == owner and process.is_running()):
                        return True
                except (psutil.Error, OSError):
                    continue
        except (psutil.Error, OSError):
            pass
        return False

    def _reconnect_account_key(self):
        cfg = getattr(self, "config", {}) or {}
        return (bool(cfg.get("multiple_instances_enabled")), str(cfg.get("roblox_username") or "").strip().casefold(),
                cfg.get("multi_instance_main_pid"))

    def _pending_reconnect_window(self, since, *, mi_mode):
        """Check the window separately from the game's readiness."""
        if since is None:
            return False

        def waiting(stage, reason):
            if getattr(self, "_reconnect_launcher_started_at", None) == since:
                self._trace_reconnect(since, "wait_" + stage, reason)
            return False

        try:
            from .base_support import ROBLOX_EXE_NAMES, is_roblox_process
            from . import multi_instance

            pinned = getattr(self, "_reconnect_account", None)
            if pinned is not None and pinned != self._reconnect_account_key():
                return waiting("changed", "Main account selection changed. Input blocked.")
            windows = self._find_roblox_hwnds()
            if not windows:
                return waiting("visible", "Waiting for a visible Player window in this Windows session.")
            if not mi_mode and (len({win32process.GetWindowThreadProcessId(w)[1] for w in windows}) != 1
                                or (pinned is not None and len(windows) != 1)):
                return waiting("ambiguous", "More than one Player window. Waiting for an unambiguous client.")
            hwnd = self._preferred_main_hwnd(windows)
            if not hwnd or hwnd not in windows or not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
                return waiting("main", "Waiting for the configured main window and its account identity.")
            pid = int(win32process.GetWindowThreadProcessId(hwnd)[1])
            proc = psutil.Process(pid)
            born = proc.create_time()
            if not proc.is_running():
                return waiting("exited", "The visible Player process has exited.")
            previous = getattr(self, "_reconnect_closed_player", None)
            if previous == (since, pid, born):
                return waiting("closed", f"Previous Player PID {pid} is still present. Waiting for its replacement.")
            if born < since:
                return waiting("old", f"Player PID {pid} predates this recovery boundary by {since-born:.1f}s; waiting for its replacement.")
            owner = str(psutil.Process().username() or "").strip().casefold()
            if (not owner or proc.username().strip().casefold() != owner
                    or (pinned is not None and not in_runtime_session(pid))):
                return waiting("owner", "Player owner or Windows session could not be verified.")
            name = proc.name()
            try:
                exe = proc.exe()
            except (psutil.AccessDenied, OSError):
                exe = ""
            if not exe and (str(name).casefold() not in ROBLOX_EXE_NAMES or not in_runtime_session(pid)):
                return waiting("path", "Cannot verify the Player image or its Windows session.")
            if not is_roblox_process({"name": name, "exe": exe}):
                return waiting("image", "The visible window is not a supported Player.")
            if mi_mode:
                target_uid, target_name = multi_instance.get_configured_identity()
                uid, account = self._pid_identity(pid)
                if (not (target_uid or target_name)
                        or multi_instance.identity_matches(uid, account, target_uid, target_name) is not True):
                    return waiting("identity", "Waiting for the configured main account in the new Player log.")
            if win32process.GetWindowThreadProcessId(hwnd)[1] != pid or psutil.Process(pid).create_time() != born:
                return waiting("replaced", "The window or process changed during verification.")
            bound = getattr(self, "_reconnect_bound_player", None)
            if bound and bound[0] == since and bound[1:3] != (pid, born):
                return waiting("changed_player", "The verified Player changed during loading. Input blocked.")
            self._reconnect_candidate = (since, pid, born)
            if not exe:
                player_log = multi_instance._map_logs_to_pids(
                    [pid], new_player_since=since, require_match=True).get(pid)
                if not player_log or self.get_log_created_since(since) != player_log:
                    return waiting("protected", "Player path unavailable. Waiting for its own fresh Player log.")
                if win32process.GetWindowThreadProcessId(hwnd)[1] != pid or psutil.Process(pid).create_time() != born:
                    return waiting("replaced", "The window or process changed during verification.")
            if getattr(self, "_reconnect_launcher_started_at", None) == since:
                self._trace_reconnect(since, "window", "Verified a new Player window. Checking its log.")
            trace = self._reconnect_trace_for(since)
            if trace is not None and trace["player"] != (pid, born):
                trace["player"] = (pid, born)
                trace["seen"].discard("exit")
                self._trace_reconnect(since, "process", f"New Roblox Player process observed (PID {pid}).")
            return True
        except (psutil.Error, OSError):
            return waiting("process", "Player process information is not available yet.")
        except Exception:
            return waiting("inspection", "Window inspection was inconclusive. Retrying.")

    def _reconnect_log_ready(self, since, path):
        if not path:
            self._trace_reconnect(since, "wait_log", "Waiting for a new Player log for this process.")
            return False
        candidate = getattr(self, "_reconnect_candidate", None)
        if candidate and candidate[0] == since and hasattr(self, "_verified_player_log"):
            if not self._verified_player_log(path, since, refresh=True):
                return False
            bound = (*candidate, os.path.normcase(os.path.abspath(path)))
            previous = getattr(self, "_reconnect_bound_player", None)
            if previous and previous[0] == since and previous != bound:
                return False
            self._reconnect_bound_player = bound
            self._trace_reconnect(since, "log_bound", "Fresh log verified for this Player. Waiting for game entry.")
        return True

    def _finish_pending_reconnect(self, since, *, mi_mode):
        """Do not close or relaunch over a verified late handoff."""
        self._reconnect_launcher_started_at = since
        self.append_log("[Reconnect] Late Player detected. Waiting for the window and its own log.")
        deadline = time.time() + 125
        while self._launcher_recovery_active() and time.time() < deadline:
            if (self._pending_reconnect_window(since, mi_mode=mi_mode)
                    and self._reconnect_log_ready(since, self.get_log_created_since(since))):
                self._settle_reconnect_dialogs(since, mi_mode=mi_mode, phase="ready")
                if not self._ensure_roblox_window_ready():
                    break
                if not self._pending_reconnect_window(since, mi_mode=mi_mode):
                    break
                if self.reconnect_check_start_button(new_log_since=since):
                    self._reconnect_launcher_started_at = None
                    self._reconnect_launcher_baseline = None
                    self._resume_timer_after_reconnect()
                    self._disconnect_handled = False
                    return True
                break
            time.sleep(1)
        if self._mode_reconnect_is_parked():
            return False
        if self._launcher_recovery_active() and (not getattr(self, "_offline_watch_active", False)
                                                 or self._pending_reconnect_window(since, mi_mode=mi_mode)):
            return self._stop_launcher_reconnect("The late Roblox window did not reach the game; no duplicate launch was sent.")
        return False

    def _request_old_window_close(self, *, mi_mode, old_pid):
        """Close the farmed Player window only, not a bootstrapper or another instance."""
        from .base_support import is_roblox_process
        windows = self._find_roblox_hwnds()
        if not windows:
            return None
        hwnd = self._preferred_main_hwnd(windows)
        if hwnd not in windows:
            return None
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        proc = psutil.Process(pid)
        owner = str(psutil.Process().username() or "").strip().casefold()
        if not owner or proc.username().strip().casefold() != owner or not proc.is_running():
            return None
        name = proc.name()
        try:
            exe = proc.exe()
        except (psutil.AccessDenied, OSError):
            exe = ""
        if not exe:
            from .base_support import ROBLOX_EXE_NAMES
            if (name.casefold() not in ROBLOX_EXE_NAMES or not in_runtime_session(pid)
                    or not self._verified_player_log(self.get_latest_log_file(), refresh=True)):
                self.append_log("[Reconnect] Previous Player path unavailable and log ownership unverified.")
                return None
        if not is_roblox_process({"name": name, "exe": exe}):
            return None
        if mi_mode or len({win32process.GetWindowThreadProcessId(w)[1] for w in windows}) > 1:
            from . import multi_instance
            target_uid, target_name = multi_instance.get_configured_identity()
            uid, name = self._pid_identity(pid)
            if ((mi_mode and pid != old_pid) or not (target_name or target_uid)
                    or multi_instance.identity_matches(uid, name, target_uid, target_name) is not True):
                return None
        if (not self._launcher_recovery_active() or not win32gui.IsWindow(hwnd)
                or win32process.GetWindowThreadProcessId(hwnd)[1] != pid):
            return None
        born = proc.create_time()
        if not mi_mode and self.config.get("roblox_username"):
            if len(windows) != 1:
                return None
            try:
                self._remember_previous_player(pid, born)
            except (OSError, psutil.Error):
                pass
            if not self._verified_player_log(self.get_latest_log_file(), refresh=True):
                self.append_log("[Reconnect] Cannot verify the previous Player account. Leaving its window open.")
                return None
            if (not self._launcher_recovery_active() or not proc.is_running()
                    or win32process.GetWindowThreadProcessId(hwnd)[1] != pid
                    or psutil.Process(pid).create_time() != born):
                return None
        retry_guard = getattr(self, "_parked_retry_guard", None)
        if retry_guard is not None:
            if (not retry_guard[1] or retry_guard[1][1:3] != (pid, born)
                    or not self._parked_retry_preflight(*retry_guard)
                    or not self._launcher_recovery_active() or win32process.GetWindowThreadProcessId(hwnd)[1] != pid
                    or psutil.Process(pid).create_time() != born):
                return None
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        self.append_log(f"[Reconnect] Closing previous Roblox Player window (PID {pid}).")
        return pid, born

    def _finish_old_window_close(self, identity):
        """Escalate only the exact old process that received WM_CLOSE."""
        if not self._launcher_recovery_active():
            return False
        pid, born = identity
        try:
            proc = psutil.Process(pid)
            if not proc.is_running() or proc.create_time() != born:
                return True  # the previous process is already gone
            if not in_runtime_session(pid):
                return False
            owner = str(psutil.Process().username() or "").strip().casefold()
            from .base_support import is_roblox_process
            if (not owner or proc.username().strip().casefold() != owner
                    or not is_roblox_process({"name":proc.name(),"exe":proc.exe()})):
                return False
            if not self._launcher_recovery_active():
                return False
            if not proc.is_running() or psutil.Process(pid).create_time() != born:
                return True
            proc.terminate()
            proc.wait(timeout=3)
            self.append_log(f"[Reconnect] Closed previous Roblox Player PID {pid} after its window did not close.")
            return True
        except psutil.NoSuchProcess:
            return True
        except (psutil.Error, OSError):
            return False

    def _old_hidden_reconnect_player(self, *, older_than):
        from .reconnect_launcher import owned_hidden_player

        try:
            state = self._reconnect_launch_state()
            if not state.hidden_players:
                return None
            previous_log = self.get_latest_log_file()
            if not previous_log:
                return None
            target_name = str(self.config.get("roblox_username") or "").strip()
            if target_name:
                from . import multi_instance
                target_uid, login = multi_instance.get_configured_identity()
                uid, name = multi_instance._log_identity(previous_log)
                if multi_instance.identity_matches(uid, name, target_uid, login or target_name) is not True:
                    return None
            return owned_hidden_player(psutil, state.hidden_players,
                log_created_at=os.path.getctime(previous_log), older_than=older_than)
        except Exception:
            pass
        return None

    def _close_old_hidden_reconnect_player(self, identity):
        from .reconnect_launcher import PLAYER

        if not self._launcher_recovery_active():
            return False
        pid, born = identity
        if not in_runtime_session(pid):
            return False
        try:
            proc = psutil.Process(pid)
            owner = str(psutil.Process().username() or "").strip().casefold()
            if (not owner or proc.username().strip().casefold() != owner or proc.create_time() != born
                    or proc.name().casefold().removesuffix(".exe") not in PLAYER):
                return False
            if not self._launcher_recovery_active():
                return False
            proc.terminate()
            self.append_log("[Reconnect] Closed the old Roblox client process without a visible window.")
            return True
        except psutil.NoSuchProcess:
            return True
        except (psutil.Error, OSError):
            return False

    def _native_return_before_launch(self):
        """Ordinary disconnect only: prefer a late Roblox native autorejoin."""
        if not getattr(self, "_ordinary_disconnect_recovery", False) or not self.detection_running:
            return False
        path = self.get_latest_log_file()
        if (not path or path != getattr(self, "_disconnect_log_file", None)
                or not self._verified_player_log(path, refresh=True) or not self.reconnect_logs_state()):
            return False
        if (not self._ensure_roblox_window_ready() or not self.detection_running
                or self.get_latest_log_file() != path or not self.reconnect_logs_state()):
            return False
        self._resume_timer_after_reconnect()
        self._disconnect_handled = False
        return True

    def _reconnect_other_players_verified(self, pids):
        from . import multi_instance
        target_uid, target_name = multi_instance.get_configured_identity()
        if not (target_uid or target_name):
            return False
        # _pid_identity deliberately returns an empty identity for a secondary;
        # use each PID's own strictly matched log to classify existing Players.
        paths = multi_instance._map_logs_to_pids(list(pids), require_match=True)
        return all(paths.get(pid) and multi_instance.identity_matches(
            *multi_instance._log_identity(paths[pid]), target_uid, target_name) is False for pid in pids)

    def _unresolved_reconnect_window(self, mi_mode):
        """A visible pre-boundary/ambiguous Player cannot authorize another launch."""
        try:
            windows = self._find_roblox_hwnds()
            if not windows:
                return False
            if not mi_mode:
                return True
            pids = {win32process.GetWindowThreadProcessId(hwnd)[1] for hwnd in windows}
            return not self._reconnect_other_players_verified(pids)
        except Exception:
            return True

    def _run_reconnect_cycle(self, current_attempt=1) -> bool:
        """Close the Roblox window, wait 30 seconds, start the deep link again
        and get into the game through the Start button.

        Returns True when the game was reached. Only call this with a verified
        connection — every attempt checks the network again first and parks in
        offline mode if the line died mid-cycle."""
        if (getattr(self, "_reconnect_in_progress", False) or self._mode_reconnect_is_parked()
                or getattr(self, "_reconnect_wait", None)):
            return False
        generation = getattr(self, "_detection_gen", None)
        self._reconnect_in_progress = True
        self._launcher_reconnect_blocked = False
        self._reconnect_account = self._reconnect_account_key()
        self._reconnect_bound_player = None
        self._reconnect_candidate = None
        self._reconnect_closed_player = None
        # The whole close-wait-relaunch window is a reconnect: features must
        # not click into the menu while the client is closed or loading.
        self.reconnecting_state = True
        self._arm_rejoin_camera()
        if not getattr(self, "_offline_watch_active", False):
            self._notify_wait_status("REJOIN_WAIT")
        try:
            if self._cancel_changed_schedule():
                return True
            private_server_link = self.config.get("private_server_link")
            reconnect_deep_links = self._build_reconnect_deep_links(private_server_link)
            if not reconnect_deep_links:
                return self._stop_launcher_reconnect("Set a valid private server link before the next automatic launch.")
            cycle_started_at = time.time()
            close_cutoff = (cycle_started_at, set(getattr(self, "_client_log_files", lambda: [])()))
            replacement_cutoff = None
            max_retries = current_attempt if getattr(self, "_offline_watch_active", False) else 4
            attempt = current_attempt
            self._reconnect_timed_out_launch = None
            self._reconnect_launcher_retry_sent = False
            for attempt in range(current_attempt, max_retries + 2):
                timed_out_launch = getattr(self, "_reconnect_timed_out_launch", None)
                if attempt > max_retries and (timed_out_launch is None
                        or getattr(self, "_reconnect_launcher_retry_sent", False)):
                    break
                if not self.detection_running:
                    break
                # A late-arriving, verified client takes priority over a web
                # probe. Never close it because a different endpoint timed out.
                # A relaunch while the old client lives makes the deep link
                # reuse it: no new log, Start-click into the old session.
                # MI mode kills the main only, so secondaries don't count.
                mi_mode = bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False))
                old_main_pid = self._farmed_main_pid() if mi_mode else None
                pending_launch = getattr(self, "_reconnect_launcher_started_at", None)
                # Before closing the previous client there is no replacement
                # boundary. Its Equipped log is not a successful macro rejoin.
                pending_since = pending_launch or (replacement_cutoff[0] if replacement_cutoff else None)
                client_ready = lambda: (pending_since is not None
                                        and self._pending_reconnect_window(pending_since, mi_mode=mi_mode))
                if client_ready():
                    return self._finish_pending_reconnect(pending_since, mi_mode=mi_mode)
                stable = self._network_ready_for_reconnect()
                if not self._launcher_recovery_active():
                    return False
                if self._cancel_changed_schedule():
                    return True
                if pending_since is None and self._native_return_before_launch():
                    return True
                if client_ready():
                    return self._finish_pending_reconnect(pending_since, mi_mode=mi_mode)
                if not stable:
                    if getattr(self, "_scheduled_launch_guard", None):
                        self._release_intentional_rejoin(
                            "[Reconnect] Network check failed before closing Roblox. Keeping it open and retrying in 30s.",
                            retry_after=30.0)
                        return True
                    self._enter_offline_mode("Roblox did not pass the connection check before relaunch.")
                    return False
                if self._reconnect_account_key() != self._reconnect_account:
                    return self._stop_launcher_reconnect("Main account selection changed. No client was closed.")
                if self.config.get("private_server_link") != private_server_link:
                    return self._stop_launcher_reconnect("The server link changed; the existing client was left alone.")
                # After the first close we must follow through even if someone
                # changes the schedule while the new client is still booting.
                self._scheduled_launch_guard = None

                # The active session is expected on an intentional rejoin.
                # A wrapper, tray watcher, or arbitrary windowless PID is not
                # evidence of a launcher error and does not occupy a launch slot.
                old_client_running = False
                close_identity = None
                retry_guard = getattr(self, "_parked_retry_guard", None)
                if retry_guard is not None and not self._parked_retry_preflight(*retry_guard):
                    return False
                if (timed_out_launch is None and pending_launch is None and replacement_cutoff is None
                        and not (mi_mode and old_main_pid is None)
                        and not (retry_guard is not None and retry_guard[1] is None)):
                    if self._main_client_alive(old_main_pid):
                        close_identity = self._request_old_window_close(mi_mode=mi_mode, old_pid=old_main_pid)
                        if not close_identity:
                            return self._stop_launcher_reconnect(
                                "Could not identify the previous Roblox Player window safely; no client was closed.")
                        old_main_pid = close_identity[0]
                        old_client_running = True
                    elif not mi_mode:
                        hidden_old = self._old_hidden_reconnect_player(
                            older_than=cycle_started_at - 30)
                        if hidden_old:
                            close_identity = hidden_old
                            if not self._close_old_hidden_reconnect_player(hidden_old):
                                return self._stop_launcher_reconnect("The previous Roblox Player could not be closed.")
                            old_main_pid, old_client_running = hidden_old[0], True
                if old_client_running:
                    close_deadline = time.time() + 15.0
                    while self._launcher_recovery_active() and time.time() < close_deadline:
                        if not self._main_client_alive(old_main_pid):
                            break
                        time.sleep(0.5)
                    if not self._launcher_recovery_active():
                        return False
                    if self._main_client_alive(old_main_pid) and not (
                            close_identity and self._finish_old_window_close(close_identity)):
                        return self._stop_launcher_reconnect(
                            f"The previous Roblox Player (PID {old_main_pid}) is still running after the close request.")
                    # A launcher can create a successor during the network check or shutdown.
                    # Exclude old logs from cycle start; use this cutoff only once closure is confirmed.
                    replacement_cutoff = close_cutoff
                    pending_since = replacement_cutoff[0]
                    self._reconnect_closed_player = (pending_since, *close_identity)
                    self._logs_before_dispatch = replacement_cutoff
                    self._reconnect_candidate = self._reconnect_bound_player = None
                    self._parked_retry_guard = None
                    self.append_log(f"[Reconnect] Roblox Player PID {old_main_pid} closed; relaunching in {int(self.RECONNECT_CLOSE_DELAY)}s if no replacement appears.")
                    if not self._sleep_reconnect_delay(self.RECONNECT_CLOSE_DELAY):
                        return False
                if pending_launch is None and replacement_cutoff is None:
                    # No previous client was present. Begin a fresh absence boundary.
                    replacement_cutoff = (time.time(), set(getattr(self, "_client_log_files", lambda: [])()))
                    pending_since = replacement_cutoff[0]
                    self._logs_before_dispatch = replacement_cutoff
                if not self._launcher_recovery_active():
                    return False
                if client_ready():
                    return self._finish_pending_reconnect(pending_since, mi_mode=mi_mode)
                if not self._network_ready_for_reconnect():
                    if not self._launcher_recovery_active():
                        return False
                    if client_ready():
                        return self._finish_pending_reconnect(pending_since, mi_mode=mi_mode)
                    self._enter_offline_mode("Roblox did not pass the connection check immediately before launch.")
                    return False
                if not self._launcher_recovery_active():
                    return False
                # Snapshot for this dispatch only, not a precondition for
                # dispatch. On inspection failure disable wrapper cleanup.
                try:
                    state = self._reconnect_launch_state()
                    baseline = state.launcher_processes
                except Exception:
                    baseline = None
                if client_ready():
                    return self._finish_pending_reconnect(pending_since, mi_mode=mi_mode)
                if timed_out_launch is not None and getattr(self, "_reconnect_launcher_retry_sent", False):
                    return self._stop_launcher_reconnect("Roblox did not reach the game after the recovery retry.")
                if self.config.get("private_server_link") != private_server_link:
                    return self._stop_launcher_reconnect("The server link changed. No launch request was sent.")
                self.send_webhook_status_async("Reconnecting to your server.", color=0xffff00)
                self.set_title_threadsafe(
                    f"""EndSol Macro {current_ver} (Reconnecting)""")
                if not self._launcher_recovery_active():
                    return False
                launched = False
                if self._reconnect_account_key() != self._reconnect_account:
                    return self._stop_launcher_reconnect("Main account selection changed. No launch request was sent.")
                if pending_since is not None and self._new_player_in_progress(pending_since):
                    return self._finish_pending_reconnect(pending_since, mi_mode=mi_mode)
                if self._unresolved_reconnect_window(mi_mode):
                    self._reconnect_launcher_started_at = pending_since
                    return self._stop_launcher_reconnect("A visible Player is not a verified replacement. No duplicate launch was sent.")
                # A retry can wake the first launcher. Keep its original cutoff
                # and file snapshot even if its window appears after the retry.
                if timed_out_launch is None and pending_launch is None:
                    launch_started_at, before_launch = replacement_cutoff
                    self._logs_before_dispatch = (launch_started_at, before_launch)
                    self._reconnect_bound_player = None
                    self._reconnect_candidate = None
                else:
                    launch_started_at = timed_out_launch or pending_launch
                # If no prior Player had to be closed, check again just before dispatch.
                retry_guard = getattr(self, "_parked_retry_guard", None)
                if retry_guard is not None:
                    if not self._parked_retry_preflight(*retry_guard):
                        return False
                    self._parked_retry_guard = None
                self._wrapper_dispatch_at = time.time()
                for deep_link in reconnect_deep_links:
                    if not self._launcher_recovery_active():
                        return False
                    try:
                        os.startfile(deep_link)
                        self._reconnect_launcher_baseline = baseline
                        self._reconnect_launch_link = deep_link
                        self._reconnect_dialogs_handled = set()
                        self._reconnect_launcher_started_at = launch_started_at
                        self._reconnect_launcher_retry_sent = timed_out_launch is not None
                        launched = True
                        break
                    except Exception:
                        # Windows exceptions may include the full private link.
                        self.append_log("[Reconnect] Windows could not dispatch the Roblox launch request.")

                if not launched:
                    if timed_out_launch is not None:
                        return self._stop_launcher_reconnect("The recovery retry could not open the Roblox launch link.")
                    time.sleep(2)
                    continue

                self._trace_reconnect(launch_started_at, "retry" if timed_out_launch is not None else "dispatch",
                                      f"Launch request sent (attempt {attempt}).")
                wait_timeout = 180
                wait_start = time.time()
                roblox_opened = False
                next_dialog_probe = wait_start
                startup_probe_at = wait_start + 10
                retry_after_fatal = False
                while time.time() - wait_start < wait_timeout:
                    if not self.detection_running: break
                    self._watch_reconnect_player(launch_started_at, mi_mode=mi_mode)
                    if self._pending_reconnect_window(launch_started_at, mi_mode=mi_mode):
                        roblox_opened = True
                        break
                    if time.time() >= startup_probe_at:
                        if self._new_player_in_progress(launch_started_at):
                            self._trace_reconnect(launch_started_at, "wait_process",
                                                  "New Player process seen. Waiting for a usable window.")
                        else:
                            self._trace_reconnect(launch_started_at, "wait_launch",
                                                  "No new standard Player process verified yet.")
                        startup_probe_at = time.time() + 30
                    if time.time() >= next_dialog_probe:
                        # Give the Player time to arrive despite a warning. A
                        # different, pre-launch connectivity modal can block an
                        # installed client until acknowledged; verify it first.
                        if time.time() - wait_start >= 45:
                            self._settle_reconnect_dialogs(
                                launch_started_at, mi_mode=mi_mode, phase="blocked_connection")
                        if self._settle_reconnect_dialogs(launch_started_at, mi_mode=mi_mode, phase="fatal_probe"):
                            recovery = self._recover_startup_timeout(
                                launch_started_at, mi_mode=mi_mode, fatal=True,
                                reason="A launch exception was confirmed in the bootstrapper window and its log.")
                            if recovery == "client":
                                return self._finish_pending_reconnect(launch_started_at, mi_mode=mi_mode)
                            if not recovery:
                                return False
                            if recovery != "observe":
                                retry_after_fatal = True
                                break
                        next_dialog_probe = time.time() + 5
                    time.sleep(2)

                if not self.detection_running:
                    return False
                if retry_after_fatal:
                    continue
                if not roblox_opened:
                    if self._pending_reconnect_window(launch_started_at, mi_mode=mi_mode):
                        roblox_opened = True
                    else:
                        recovery = self._recover_startup_timeout(
                            launch_started_at, mi_mode=mi_mode,
                            reason="Could not verify a new Roblox Player window within 180 seconds of the launch request.")
                        if recovery == "client":
                            return self._finish_pending_reconnect(launch_started_at, mi_mode=mi_mode)
                        if not recovery:
                            return False
                        continue
                if roblox_opened:
                    # Corestrap can miss a slow log and hold its launch mutex on a false failure dialog.
                    self._settle_reconnect_dialogs(launch_started_at, mi_mode=mi_mode, phase="player_error")
                    self.send_webhook_status_async("Roblox opened. Waiting for the game to load.", color=0x4aff65)
                    # The Player is already loading. www / ecsv2 can be down
                    # or behind a proxy while the game server is fine. Read
                    # the fresh Player log now; don't sleep through its menu.
                    # Proof of a fresh client: every launch writes a NEW log.
                    # Without one the deep link joined the old process, and
                    # clicking Start cannot succeed.
                    new_log = None
                    new_log_deadline = time.time() + 125.0
                    while self._launcher_recovery_active() and time.time() < new_log_deadline:
                        if self._pending_reconnect_window(launch_started_at, mi_mode=mi_mode):
                            candidate_log = self.get_log_created_since(launch_started_at)
                            if self._reconnect_log_ready(launch_started_at, candidate_log):
                                new_log = candidate_log
                                break
                        time.sleep(1)
                    if not self._launcher_recovery_active():
                        return False
                    if not new_log:
                        if self._pending_reconnect_window(launch_started_at, mi_mode=mi_mode):
                            self._settle_reconnect_dialogs(launch_started_at, mi_mode=mi_mode, phase="player_error")
                            return self._stop_launcher_reconnect(
                                "Player log or account not verified. Leaving this window open. Check the signed-in account.")
                        if getattr(self, "_reconnect_launcher_retry_sent", False) and self._launcher_recovery_active():
                            return self._stop_launcher_reconnect(
                                "Roblox opened but did not write a new client log after the recovery retry.")
                        self.append_log(
                            "[Reconnect] No new Roblox log after the launch could be bound to the Player window.")
                        continue
                    # The log is written before the window exists. Wait for the
                    # relaunched client's window first: relaunching again while
                    # it is still booting would open a second client.
                    window_deadline = time.time() + 60.0
                    while self.detection_running and time.time() < window_deadline:
                        if self._pending_reconnect_window(launch_started_at, mi_mode=mi_mode):
                            break
                        time.sleep(2)
                    if not self._pending_reconnect_window(launch_started_at, mi_mode=mi_mode):
                        recovery = self._recover_startup_timeout(
                                launch_started_at, mi_mode=mi_mode,
                                reason="The relaunched Roblox window disappeared during startup.")
                        if recovery == "client":
                            return self._finish_pending_reconnect(launch_started_at, mi_mode=mi_mode)
                        if not recovery:
                            return False
                        continue
                    # The new client is up now: resolve/focus/restore the MAIN
                    # window (in MI mode the secondary windows exist already
                    # and must not be mistaken for the relaunched client).
                    self._settle_reconnect_dialogs(launch_started_at, mi_mode=mi_mode, phase="ready")
                    if not self._ensure_roblox_window_ready():
                        if self._mode_reconnect_is_parked():
                            return False
                        if getattr(self, "_reconnect_launcher_retry_sent", False) and self._launcher_recovery_active():
                            return self._stop_launcher_reconnect(
                                "Roblox opened after the recovery retry, but its window could not be prepared. "
                                "Check the Roblox window and focus.")
                        self.append_log("[Reconnect] Roblox window is not usable after launch; retrying.")
                        continue
                    if not self.reconnect_check_start_button(new_log_since=launch_started_at):
                        if not self._launcher_recovery_active() or getattr(self, "_offline_watch_active", False):
                            return False
                        if getattr(self, "_reconnect_launcher_retry_sent", False):
                            if self._launcher_recovery_active():
                                return self._stop_launcher_reconnect(
                                    "Roblox opened but did not reach the game after the recovery retry. "
                                    "Check the private server link and Join Button calibration.")
                            return False
                        if self._pending_reconnect_window(launch_started_at, mi_mode=mi_mode):
                            return self._stop_launcher_reconnect("The Player opened, but game entry was not confirmed.")
                        self.append_log(f"[Reconnect] Attempt {attempt}/{max_retries}: the Player closed before game entry.")
                        continue
                    self._reconnect_launcher_started_at = None
                    self._reconnect_launcher_baseline = None
                    self._resume_timer_after_reconnect()
                    self._disconnect_handled = False
                    return True

            if getattr(self, "_reconnect_launcher_retry_sent", False):
                return self._stop_launcher_reconnect("Roblox did not reach the game after the recovery retry.")
            if attempt >= max_retries and not getattr(self, "_offline_watch_active", False):
                return self._stop_launcher_reconnect("The launch limit was reached without a verified game session.")
            return False
        except Exception as e:
            self.error_logging(e, "_run_reconnect_cycle")
            if self._launcher_recovery_active() and not getattr(self, "_offline_watch_active", False):
                return self._stop_launcher_reconnect("The launch was interrupted before game entry could be verified.")
            return False
        finally:
            # Stop followed by Start can already have a different launch in progress.
            if generation == getattr(self, "_detection_gen", None):
                self._reconnect_in_progress = False
                self._join_pending = False
                self._reconnect_launch_link = None
                self._reconnect_launcher_started_at = None
                self._reconnect_launcher_baseline = None
                self._reconnect_trace = None
                self._wrapper_dispatch_at = None
                if not getattr(self, "_reconnect_wait", None):
                    self._reconnect_candidate = self._reconnect_bound_player = self._reconnect_account = None
                    if (self.detection_running and not self.reconnecting_state
                            and not getattr(self, "_offline_watch_active", False)):
                        self._notify_wait_status("RUNNING")

    def _disconnect_log_patterns(self):
        try:
            from .multi_instance import DISCONNECT_LOG_PATTERNS
            return DISCONNECT_LOG_PATTERNS
        except Exception:
            return ("client:disconnect", "connection lost", "connection terminated", "disconnected from server")

    def _check_disconnect_in_logs(self):
        try:
            log_file = self.get_latest_log_file()
            if not log_file or not os.path.exists(log_file):
                return False

            if not hasattr(self, "_disconnect_log_file"):
                self._disconnect_log_file = None
                self._last_position_disconnect = 0
                self._last_disconnect_time = 0
                self._disconnect_handled = False
            if not hasattr(self, "_last_position_join"):
                self._last_position_join = 0

            if self._disconnect_handled: return False

            if log_file != self._disconnect_log_file:
                self._disconnect_log_file = log_file
                try: self._last_position_disconnect = os.path.getsize(log_file)
                except Exception: self._last_position_disconnect = 0
                return False

            # cooldown (configurable via auto_reconnect_interval, seconds)
            try:
                reconnect_cooldown = float(self.config.get("auto_reconnect_interval", "30") or 30)
            except (ValueError, TypeError):
                reconnect_cooldown = 30.0
            if (time.time() - self._last_disconnect_time) < reconnect_cooldown: return False

            # Line-safe incremental read (binary): only consume COMPLETE
            # "\n"-terminated lines so a disconnect line flushed mid-write
            # can never be split across two polls and silently missed.
            try:
                size = os.path.getsize(log_file)
            except OSError:
                size = 0
            if self._last_position_disconnect > size:
                self._last_position_disconnect = 0
            new_lines = []
            with open(log_file, "rb") as f:
                f.seek(self._last_position_disconnect)
                data = f.read()
            if data:
                cut = data.rfind(b"\n")
                if cut != -1:
                    new_lines = data[:cut].split(b"\n")
                    self._last_position_disconnect += cut + 1
                # cut == -1: no complete line yet - offset stays, retry next poll.

            # NOTE: do NOT gate this scan behind _consume_log_username_validation.
            # The old code advanced the file offset FIRST and then returned
            # False while the username validation was pending/rejected - the
            # disconnect line was consumed and silently lost, so the macro
            # kept thinking Roblox was connected and auto-reconnect never
            # fired ( fix). Disconnect detection must be
            # independent of username validation; this log is already the
            # MAIN window's own log (get_latest_log_file handles that).

            if not new_lines:
                # No silence-based disconnect detection anymore. The old
                # watchdog assumed the client writes a log line every ~20s and
                # reconnected after ~60s of log silence - but real clients can
                # stay log-silent for minutes during perfectly healthy
                # sessions (log cadence depends on the client version and
                # FastFlags), which caused false reconnects while Roblox was
                # running fine. That watchdog was removed; disconnects are
                # still detected explicitly below via the
                # "[FLog::Network] Client:Disconnect" log line, and a dead
                # process is detected by check_disconnect_loop itself.
                return False

            # A fast recovery can land in the same read as the disconnect.
            # Keep the byte boundary of the drop, not the end of the batch.
            line_end = self._last_position_disconnect
            from .mixin_detection import JOIN_FAILURE_RE
            patterns = self._disconnect_log_patterns()
            for raw in reversed(new_lines):
                offset = line_end
                line_end -= len(raw) + 1
                line = raw.decode("utf-8", errors="ignore")
                low = line.lower()
                if any(pat in low for pat in patterns) or JOIN_FAILURE_RE.match(raw):
                    # one disconnect writes two lines, the network one and
                    # "Client:Disconnect" a few seconds later. The second one
                    # lands in a later poll, after the client already came
                    # back, so it must not count as a new disconnect
                    recovered_at = float(getattr(self, "_disconnect_recovered_at", 0.0) or 0.0)
                    if recovered_at and (time.time() - recovered_at) < self.DISCONNECT_TAIL_GRACE:
                        self.append_log(
                            "[Disconnect] Tail of the disconnect we already recovered from - ignored."
                        )
                        self._last_disconnect_time = time.time()
                        continue
                    self.append_log("[Disconnect] Roblox reported a lost or failed server connection.")
                    self._last_disconnect_time = time.time()
                    self._disconnect_handled = True
                    self._disconnect_line_offset = offset
                    return True

        except Exception as e:
            self.error_logging(e, "Error checking disconnect in logs")
        return False

    def _menu_stuck_detected(self) -> bool:
        """True when the client is alive but sits outside the game.

        A client whose auto-rejoin failed stays on the Roblox Home screen
        while the process lives (night run 2026-10-27: BR/SC clicked into
        the menu). Only an explicit menu state counts; "unknown" is ignored.
        """
        if not getattr(self, "start_time", None):
            return False
        if getattr(self, "timer_paused_by_disconnect", False):
            return False
        if getattr(self, "_offline_watch_active", False):
            return False
        try:
            if (datetime.now() - self.start_time).total_seconds() < self.IN_GAME_START_GRACE:
                self._ingame_lost_since = 0.0
                return False
        except Exception:
            self._ingame_lost_since = 0.0
            return False
        # Teleports, Eden, obby paths and the like legitimately leave the
        # main place for a while - never treat those as a lost session.
        busy = self._macro_busy_reason()
        if busy and busy != "Memory Match pending":
            self._ingame_lost_since = 0.0
            return False
        now = time.time()
        if (now - float(getattr(self, "_last_in_game_probe", 0.0) or 0.0)) < self.IN_GAME_PROBE_INTERVAL:
            return bool(self._ingame_lost_since
                        and (now - self._ingame_lost_since) >= self.IN_GAME_LOST_GRACE)
        self._last_in_game_probe = now
        state = self.client_session_state()
        if state == "in_game":
            self._ingame_lost_since = 0.0
            return False
        if state != "menu":
            self._ingame_lost_since = 0.0
            return False
        if not self._ingame_lost_since:
            self._ingame_lost_since = now
            self.append_log(
                "[Disconnect] Roblox is running but the client is not in the game (main menu) - watching.")
            return False
        return (now - self._ingame_lost_since) >= self.IN_GAME_LOST_GRACE

    def _scheduled_rejoin_blocker(self):
        if self.config.get("enable_idle_mode"):
            return "waiting for Idle Mode to end."
        if self._is_rare_biome(getattr(self, "current_biome", "")):
            return "waiting for the rare biome to end."
        if not self._build_reconnect_deep_links(self.config.get("private_server_link")):
            return "check the private server link. Roblox was left open."
        # The current game may be loaded but its log scan stale. Like a manual
        # rejoin, validate the selected Player, not the current HUD or Join point.
        if self._scheduled_target() is None:
            return "waiting for the main Roblox window. Check Multi-Instances if more than one Player is open."
        return ""

    def _defer_scheduled_rejoin(self, note):
        self._scheduled_rejoin_requested = False
        if note != getattr(self, "_scheduled_rejoin_note", ""):
            self._scheduled_rejoin_note = note
            if note:
                self.append_log(f"[Scheduled Rejoin] {note}")
        return False

    def _scheduled_target(self, source="scheduled"):
        windows = self._find_roblox_hwnds()
        if not self.config.get("multiple_instances_enabled") and len(windows) != 1:
            return None
        hwnd = self._preferred_main_hwnd(windows)
        if not hwnd or hwnd not in windows:
            return None
        identity = None
        if sys.platform == "win32":
            try:
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                identity = pid, psutil.Process(pid).create_time()
            except (OSError, psutil.Error):
                pass
            except Exception:
                pass
        return (source, schedule_key(self.config) if source == "scheduled" else None,
                self.config.get("private_server_link"), hwnd, identity, self._reconnect_account_key(),
                getattr(self, "_detection_gen", None))

    def _release_intentional_rejoin(self, note, *, retry_after=None):
        expected = getattr(self, "_scheduled_launch_guard", None)
        self._scheduled_launch_guard = None
        self._rejoin_camera_ticket = None
        self.reconnecting_state = False
        self.has_sent_disconnected_message = False
        if getattr(self, "timer_paused_by_disconnect", False):
            self.start_time = datetime.now()
            self.timer_paused_by_disconnect = False
            self.pause_reason = None
        if expected and expected[0] == "scheduled":
            self._scheduled_rejoin_retry_at = time.monotonic() + (retry_after or 5.0)
        elif expected and retry_after is not None:
            self._intentional_rejoin_retry = (time.monotonic() + retry_after, expected)
        self.set_title_threadsafe(f"EndSol Macro {current_ver} (Running)")
        self.append_log(note)

    def _cancel_changed_schedule(self):
        """Honor edits made before closing the previously selected Player."""
        expected = getattr(self, "_scheduled_launch_guard", None)
        if not expected:
            return False
        source = expected[0]
        try:
            if expected == self._scheduled_target(source):
                if source == "scheduled":
                    permitted = (not self.config.get("enable_idle_mode")
                                 and not self._is_rare_biome(getattr(self, "current_biome", "")))
                else:
                    permitted = self.config.get("auto_reconnect")
                    if source == "fishing":
                        permitted = (permitted and self.config.get("fishing_failsafe_rejoin")
                                     and self.is_fishing_mode_enabled()
                                     and not self._is_rare_biome(getattr(self, "current_biome", "")))
                if permitted:
                    return False
        except Exception:
            pass
        prefix = "Scheduled Rejoin" if source == "scheduled" else "Reconnect"
        self._release_intentional_rejoin(f"[{prefix}] The settings, biome or Roblox window changed. Nothing was closed.")
        return True

    def _claim_intentional_rejoin(self, source):
        """Manual, scheduled and fishing requests share one safe input handoff."""
        busy = self._macro_busy_reason()
        if (not self.detection_running or getattr(self, "_fishing_busy", False)
                or (busy and busy != "Memory Match pending")):
            return False
        lock = self._action_scheduler._action_lock
        if not lock.acquire(blocking=False):
            return False
        try:
            busy = self._macro_busy_reason()
            if (not self.detection_running or getattr(self, "_fishing_busy", False)
                    or (busy and busy != "Memory Match pending")):
                return False
            schedule = getattr(self, "_rejoin_schedule", None)
            if source == "scheduled":
                if (not schedule or not schedule.due(self.config)
                        or getattr(self, "_remote_rejoin_requested", False)
                        or getattr(self, "_fishing_rejoin_requested", False)):
                    return self._defer_scheduled_rejoin("")
                blocker = self._scheduled_rejoin_blocker()
                if blocker:
                    return self._defer_scheduled_rejoin(blocker)
            elif not self.config.get("auto_reconnect"):
                return False
            elif not self._build_reconnect_deep_links(self.config.get("private_server_link")):
                setattr(self, f"_{source}_rejoin_requested", False)
                self.append_log("[Reconnect] Set a valid private server link before rejoining Roblox.")
                return False
            target = self._scheduled_target(source)
            if not target:
                if source == "scheduled":
                    return self._defer_scheduled_rejoin("waiting for the main Roblox window.")
                setattr(self, f"_{source}_rejoin_requested", False)
                self.append_log("[Reconnect] The requested Player is not available or is ambiguous; no client was closed.")
                return False
            self._scheduled_launch_guard = target
            self._reconnect_generation = getattr(self, "_reconnect_generation", 0) + 1
            self.reconnecting_state = True
            self._scheduled_rejoin_requested = False
            self._intentional_rejoin_retry = None
            return True
        finally:
            lock.release()

    def _try_scheduled_rejoin(self):
        schedule = getattr(self, "_rejoin_schedule", None)
        if schedule is None or not schedule.due(self.config):
            self._scheduled_rejoin_retry_at = 0.0
            return self._defer_scheduled_rejoin("")
        if (time.monotonic() < getattr(self, "_scheduled_rejoin_retry_at", 0.0)
                or getattr(self, "_intentional_rejoin_retry", None)):
            return False
        blocker = self._scheduled_rejoin_blocker()
        if blocker:
            return self._defer_scheduled_rejoin(blocker)
        # Mark the request before waiting for fishing/crafting to release input,
        # exactly as the manual request does. Network checks belong to the cycle.
        self._scheduled_rejoin_requested = True
        return self._claim_intentional_rejoin("scheduled")

    def _restore_intentional_rejoin_retry(self):
        retry = getattr(self, "_intentional_rejoin_retry", None)
        if not retry:
            return
        deadline, expected = retry
        if expected != self._scheduled_target(expected[0]) or not self.config.get("auto_reconnect"):
            self._intentional_rejoin_retry = None
            return
        if time.monotonic() >= deadline:
            self._intentional_rejoin_retry = None
            setattr(self, f"_{expected[0]}_rejoin_requested", True)

    def check_disconnect_loop(self, current_attempt=1):
        if not hasattr(self, 'has_sent_disconnected_message'):
            self.has_sent_disconnected_message = False

        while self.detection_running:
            try:
                # A reconnect cycle (possibly started by the offline watcher)
                # owns Roblox right now — keep the detector quiet.
                if getattr(self, "_reconnect_in_progress", False) or getattr(self, "_offline_watch_active", False):
                    time.sleep(1)
                    continue

                if self._mode_reconnect_is_parked():
                    time.sleep(1)
                    continue
                if ActionsMixin._wait_for_reconnect_tick(self):
                    time.sleep(2)
                    continue
                self._reconnect_window_parked = False
                pinned_step = ActionsMixin._pinned_main_tick(self)
                if pinned_step == "wait":
                    time.sleep(1)
                    continue
                self._restore_intentional_rejoin_retry()
                fishing_rejoin = bool(getattr(self, "_fishing_rejoin_requested", False))
                remote_rejoin = bool(getattr(self, "_remote_rejoin_requested", False))
                if not self.config.get("auto_reconnect"):
                    self._fishing_rejoin_requested = fishing_rejoin = False
                    self._remote_rejoin_requested = remote_rejoin = False
                elif fishing_rejoin and not (self.is_fishing_mode_enabled() and self.config.get("fishing_failsafe_rejoin")):
                    self._fishing_rejoin_requested = fishing_rejoin = False
                if fishing_rejoin and not remote_rejoin and self._is_rare_biome(self.current_biome):
                    self._fishing_rejoin_requested = False
                    self._pending_fishing_failsafe_rejoin = True
                    fishing_rejoin = False
                rejoin_requested = fishing_rejoin or remote_rejoin
                is_process_dead = not self.check_roblox_procs()
                main_closed = pinned_step == "rejoin"
                log_disconnect = False
                menu_stuck = False
                if not is_process_dead and not main_closed:
                    main_closed = self._mi_main_closed()
                    if not main_closed:
                        log_disconnect = self._check_disconnect_in_logs()
                    if not main_closed and not log_disconnect:
                        if not rejoin_requested:
                            self._start_visible_client_menu()
                        menu_stuck = self._menu_stuck_detected()

                disconnected = is_process_dead or main_closed or log_disconnect or menu_stuck
                if not disconnected and rejoin_requested and not self._claim_intentional_rejoin(
                        "remote" if remote_rejoin else "fishing"):
                    time.sleep(0.1)
                    continue
                scheduled_rejoin = not (disconnected or rejoin_requested) and self._try_scheduled_rejoin()
                if not self.detection_running:
                    return
                if rejoin_requested or scheduled_rejoin or disconnected:
                    if scheduled_rejoin:
                        reason = "Rejoining Roblox on schedule."
                        self.append_log(f"[Scheduled Rejoin] {reason}")
                    elif remote_rejoin:
                        reason = "Remote Control requested a server rejoin."
                    elif fishing_rejoin:
                        reason = "Fishing did not recover after restarting its route."
                    elif is_process_dead:
                        reason = "Roblox instance closed!"
                    elif main_closed:
                        reason = "Roblox main window closed!"
                    elif log_disconnect:
                        reason = "Disconnected from server (detected in Roblox logs)"
                    else:
                        reason = "Roblox is running but not in the game (main menu) - reconnecting."
                    self._pause_timer_for_disconnect(reason, planned=scheduled_rejoin)
                    if self.detection_running and self._cancel_changed_schedule():
                        continue
                    if not getattr(self, "_scheduled_launch_guard", None):
                        time.sleep(4.5)
                    if not self.detection_running:
                        return

                    # Phase 1 (log disconnects only): a dead process has no
                    # client that could recover, but a live client that lost
                    # the server recovers through its own auto-rejoin — give
                    # it the full recovery window before relaunching.
                    if log_disconnect and not rejoin_requested:
                        if self._wait_for_self_rejoin():
                            self.append_log("[Disconnect] Roblox client rejoined by itself - macro reconnect not needed.")
                            self._resume_timer_after_reconnect()
                            self._disconnect_handled = False
                            time.sleep(1)
                            continue
                        if not self.detection_running:
                            return
                        if self._mode_reconnect_is_parked():
                            continue

                    if scheduled_rejoin or self.config.get("auto_reconnect"):
                        # The cycle itself checks the network before touching
                        # the old client and just before dispatching a link.
                        try:
                            if not self._build_reconnect_deep_links(self.config.get("private_server_link")):
                                self._stop_launcher_reconnect("No valid private server link is available.")
                                continue
                        except Exception:
                            pass
                        self._ordinary_disconnect_recovery = bool(log_disconnect and not rejoin_requested)
                        try:
                            cycle_ok = self._run_reconnect_cycle(current_attempt)
                        finally:
                            self._ordinary_disconnect_recovery = False
                        if not self.detection_running:
                            return
                        if not (cycle_ok or self._mode_reconnect_is_parked()
                                or getattr(self, "_waiting_for_pinned_main", False)
                                or getattr(self, "_reconnect_wait", None)
                                or getattr(self, "_offline_watch_active", False)
                                or getattr(self, "_reconnect_in_progress", False)):
                            self._stop_launcher_reconnect("Automatic recovery ended before game entry was verified.")
                        time.sleep(1)
                        continue
                    else:
                        if log_disconnect or menu_stuck or main_closed:
                            if ActionsMixin._park_missing_main(self, "The main session is unavailable while Auto Reconnect is off."):
                                continue
                            self.append_log(
                                "[Disconnect] Auto Reconnect is off. Waiting for the same Roblox session to return.")
                        while self.detection_running:
                            if (self.check_roblox_procs() and self.is_in_game_now(force=True)
                                    and self._ensure_roblox_window_ready() and self.detection_running
                                    and self.is_in_game_now(force=True)):
                                self._resume_timer_after_reconnect()
                                self._disconnect_handled = False
                                break
                            if self.config.get("auto_reconnect"):
                                self._disconnect_handled = False
                                if not self._run_reconnect_cycle(current_attempt) and self.detection_running and not (
                                        getattr(self, "_reconnect_wait", None) or getattr(self, "_offline_watch_active", False)
                                        or self._mode_reconnect_is_parked() or getattr(self, "_waiting_for_pinned_main", False)):
                                    self._stop_launcher_reconnect("Auto Reconnect was enabled while waiting for Roblox.")
                                break
                            time.sleep(1)
                else:
                    time.sleep(1.0)
            except Exception as e:
                self.error_logging(e, "Error in check_disconnect_loop function.")
                time.sleep(1)

    def _start_visible_client_menu(self, native_marker=None):
        """Handle a Player already in Sol's menu without starting a second launcher."""
        if sys.platform != "win32" or not self.detection_running:
            return False
        if not self.config.get("auto_reconnect"):
            return False
        if native_marker is None and (getattr(self, "_fishing_busy", False) or self._macro_busy_reason()):
            return False
        now = time.monotonic()
        if now < getattr(self, "_next_visible_menu_check", 0):
            return False
        self._next_visible_menu_check = now + 2.0
        if self.reconnect_logs_state():
            self._visible_menu_notice = None
            return False
        scan = getattr(self, "_client_state_scan", None) or {}
        marker = scan.get("menu_marker")
        # A dropped connection also sets state='menu'. It is not a Play screen.
        if not marker or (native_marker is not None and native_marker != marker):
            return False
        notice = scan.get("menu_auto_start_at")
        if isinstance(notice, (float, int)) and 0 <= time.time() - notice < self.MENU_AUTO_START_WAIT:
            return False
        if getattr(self, "_visible_menu_notice", None) != marker:
            self._visible_menu_notice = marker
            self.append_log("[Reconnect] Sol's RNG is in the main menu. Waiting for the game to start.")
        return self._press_verified_join(marker)

    def _press_verified_join(self, marker, since=None):
        generation = getattr(self, "_detection_gen", None)
        account = self._reconnect_account_key()

        def same_run():
            return (self._launcher_recovery_active() and generation == getattr(self, "_detection_gen", None)
                    and account == self._reconnect_account_key())

        if not same_run() or not self.ensure_roblox_window_state(reason="reconnect start"):
            return False
        hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
        rect = get_client_rect_screen(hwnd) if hwnd else None
        if not rect:
            return False

        def active_menu():
            if not same_run() or self.reconnect_logs_state(new_log_since=since):
                return False
            current = (getattr(self, "_client_state_scan", None) or {}).get("menu_marker")
            return bool(current and current == marker and same_run()
                        and self._preferred_main_hwnd(self._find_roblox_hwnds()) == hwnd
                        and get_client_rect_screen(hwnd) == rect)

        point = self.config.get("reconnect_start_button", DEFAULT_CONFIG["reconnect_start_button"])
        if (valid_client_point(point, rect) and active_menu()
                and self.Global_MouseClick(*map(int, point), before_click=active_menu, expected_hwnd=hwnd)):
            self._trace_reconnect(since, "join", "Join input sent to the verified Roblox window.")
            return True
        return False

    def reconnect_check_start_button(self, new_log_since=None):
        play_inputs = 0
        generation = getattr(self, "_detection_gen", None)

        def active():
            return self._launcher_recovery_active() and generation == getattr(self, "_detection_gen", None)

        try:
            self.set_title_threadsafe(
                f"""EndSol Macro {current_ver} (Reconnecting - In Main Menu)""")
            started = time.monotonic()
            # A saved maximum includes late menus and the game's own countdown.
            # Unconfigured callers retain the original automatic grace period.
            limit = self.config.get("reconnect_game_wait_seconds")
            deadline = started + (self.RECONNECT_EQUIPPED_WAIT if limit is None else normalize_game_load_seconds(limit))
            auto_start_deadline = None
            waited_for_auto_start = False
            click_interval = 2.0
            saw_menu = False
            while True:
                if not active():
                    return False
                mi_mode = bool(self.config.get("multiple_instances_enabled"))
                self._watch_reconnect_player(new_log_since, mi_mode=mi_mode)

                # Check first: when the place starts the game on its own, the
                # Start click would land in the game UI instead.
                ready = self.reconnect_logs_state(new_log_since=new_log_since)
                if not active():
                    return False
                if ready:
                    notify = getattr(self, "send_webhook_status_async", None) or self.send_webhook_status
                    notify("Roblox rejoined the game.", color=0x4aff65)
                    print("Game has started, exiting click loop.")
                    if not active():
                        return False
                    self.set_title_threadsafe(f"""EndSol Macro {current_ver} (Running)""")
                    return True

                scan = getattr(self, "_client_state_scan", None) or {}
                menu = scan.get("menu_marker")
                now = time.monotonic()
                if scan.get("disconnected"):
                    self.append_log("[Reconnect] Roblox lost the connection before the game loaded. Checking the network.")
                    if not self._network_ready_for_reconnect() and active():
                        self._enter_offline_mode("Roblox connection failed during game entry.")
                    return False
                if menu and not saw_menu:
                    self._trace_reconnect(new_log_since, "menu", "Main menu confirmed. Waiting for game entry.")
                    if limit is None:
                        deadline += min(now - started, self.RECONNECT_MENU_DISCOVERY_GRACE)
                    saw_menu = True
                notice_at = scan.get("menu_auto_start_at")
                if notice_at is None:
                    auto_start_deadline = None
                if (menu and new_log_since and not waited_for_auto_start
                        and isinstance(notice_at, (int, float)) and new_log_since <= notice_at):
                    age = time.time() - notice_at
                    if 0 <= age < self.MENU_AUTO_START_WAIT:
                        auto_start_deadline = now + self.MENU_AUTO_START_WAIT - age
                        if limit is None:
                            deadline = max(deadline, auto_start_deadline)
                        waited_for_auto_start = True
                        self.append_log("[Reconnect] Sol's RNG announced auto-start; waiting for the game to load.")
                if now >= deadline:
                    break
                if auto_start_deadline is not None and now >= auto_start_deadline:
                    auto_start_deadline = None
                if menu and auto_start_deadline is None and self._press_verified_join(menu, new_log_since):
                    if not play_inputs:
                        self.append_log("[Reconnect] Clicked Play after Sol's RNG reported In Main Menu.")
                    play_inputs += 1
                    self._last_play_binding = getattr(self, "_reconnect_bound_player", None)
                time.sleep(min(click_interval, max(0, deadline - time.monotonic())))

            self._trace_reconnect(new_log_since, "timeout", "Failed to confirm that Sol's RNG was ready before the timeout.")
            self.append_log(
                f"Timed out waiting for the game to load after "
                f"{int(time.monotonic() - started)}s.")
            if not saw_menu:
                self.append_log("[Reconnect] Sol's RNG did not report In Main Menu in the relaunched client log.")
            elif not play_inputs:
                self.append_log("[Reconnect] Could not click the saved Join Button. Check the Roblox window and this calibration.")
            else:
                self.append_log("[Reconnect] Clicked the saved Join Button, but the game did not finish loading.")
            if not self._network_ready_for_reconnect() and active():
                self._enter_offline_mode(
                    "Could not join the game or verify the Roblox connection.")
            return False

        except Exception as e:
            self.error_logging(e, "Error in reconnect_check_start_button function.")
        finally:
            if play_inputs:
                self.append_log(f"[Reconnect] Play inputs sent: {play_inputs}.")
        return False

    def reconnect_logs_state(self, new_log_since=None):
        try:
            bound = getattr(self, "_reconnect_bound_player", None)
            if bound and bound[0] == new_log_since and not self._pending_reconnect_window(
                    new_log_since, mi_mode=bool(self.config.get("multiple_instances_enabled"))):
                self._client_state_scan = None
                return False
            # A new file by itself cannot authorize Play or resume automation.
            log_file_path = (self.get_log_created_since(new_log_since) if new_log_since
                             else self.get_latest_log_file())
            if new_log_since and sys.platform == "win32" and hasattr(self, "_verified_player_log"):
                log_file_path = self._verified_player_log(log_file_path, new_log_since)
                if bound and bound[0] == new_log_since and (
                        not log_file_path or os.path.normcase(os.path.abspath(log_file_path)) != bound[3]):
                    self._trace_reconnect(new_log_since, "wait_match", "Player log binding changed. Input blocked.")
                    log_file_path = None
            if not log_file_path or not os.path.exists(log_file_path):
                self._client_state_scan = None
                return False

            from .mixin_detection import DetectionMixin
            ready = DetectionMixin._scan_client_session_state(self, log_file_path) == "in_game"
            self._trace_reconnect(new_log_since, "fresh_log", "Fresh Roblox Player log selected.")
            trace = self._reconnect_trace_for(new_log_since)
            if trace is not None:
                scan = getattr(self, "_client_state_scan", None) or {}
                accepted_at = scan.get("server_accepted_at")
                if isinstance(accepted_at, (int, float)) and accepted_at >= new_log_since:
                    logged_after = accepted_at - new_log_since
                    self._trace_reconnect(new_log_since, "accepted",
                                          f"Roblox Player log: server accepted the connection (+{logged_after:.1f}s).")
            if ready:
                self._trace_reconnect(new_log_since, "equipped", "Equipped received; Sol's RNG is ready.")
            return ready

        except Exception as e:
            self._client_state_scan = None
            self.error_logging(e, "Error in reconnect_logs_state function.")

        return False

    def _pause_timer_for_disconnect(self, reason=None, *, planned=False):
        try:
            if not self.reconnecting_state:
                self._reconnect_generation = getattr(self, "_reconnect_generation", 0) + 1
            if not getattr(self, "timer_paused_by_disconnect", False):
                if self.start_time:
                    now = datetime.now()
                    elapsed = int((now - self.start_time).total_seconds())
                    self.saved_session += elapsed
                    self.start_time = None
                self.timer_paused_by_disconnect = True
                self.pause_reason = reason
            self.reconnecting_state = True
            self._arm_rejoin_camera()
            self._fishing_rejoin_requested = False
            self._remote_rejoin_requested = False
            self._scheduled_rejoin_requested = False
            self._intentional_rejoin_retry = None
            status = "Scheduled Rejoin" if planned else "Roblox Disconnected"
            self.set_title_threadsafe(f"EndSol Macro {current_ver} ({status})")
            if reason and not getattr(self, 'has_sent_disconnected_message', False):
                try:
                    notify = getattr(self, "send_webhook_status_async", None) or self.send_webhook_status
                    notify(reason, color=0x5a92c9 if planned else 0xff0000)
                except Exception:
                    pass
                self.has_sent_disconnected_message = True
            self.save_config()
        except Exception as e:
            self.error_logging(e, "_pause_timer_for_disconnect")

    def register_shutdown_handler(self):
        try:
            atexit.register(self._on_exit_handler)
        except Exception:
            pass
        try:
            import win32api, win32con
            def _handler(ctrl_type):
                if ctrl_type in (win32con.CTRL_SHUTDOWN_EVENT, win32con.CTRL_LOGOFF_EVENT):
                    try:
                        self._pause_timer_for_disconnect("System Shutdown")
                    except Exception:
                        pass
                return False

            win32api.SetConsoleCtrlHandler(_handler, True)
        except Exception:
            pass

    def _parse_iso_ts(self, s):
        try:
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            return datetime.fromisoformat(s)
        except:
            return datetime.now(timezone.utc)

    def check_roblox_procs(self, force=False):
        now = time.time()
        if (not force and hasattr(self, "_last_roblox_procs")
                and now - getattr(self, "_last_roblox_procs_time", 0) < 2.0):
            return self._last_roblox_procs
        # Window-first scan: only the few window PIDs are classified, no
        # exe/username queries over the whole process table (that lagged
        # the app). A visible Roblox client window implies a live process.
        try:
            result = bool(self._find_roblox_hwnds())
        except Exception:
            result = False
        self._last_roblox_procs = result
        self._last_roblox_procs_time = now
        return result

    def _main_client_alive(self, pid=None) -> bool:
        """Liveness of the client this cycle farms.

        Single instance: any Roblox window. Multi-instance: the main client
        only, so a surviving secondary never reads as "still closing".
        """
        if not pid:
            return self.check_roblox_procs(force=True)
        try:
            proc = psutil.Process(int(pid))
            return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return False
        except Exception:
            # A hidden or inaccessible Player can still own the old process.
            # Visible-window enumeration is not evidence that this PID exited.
            try:
                return psutil.pid_exists(int(pid))
            except Exception:
                return True

    def _pid_identity(self, pid) -> tuple[str, str]:
        """(userid, username) named in that PID's own client log."""
        try:
            from . import multi_instance as _mi
            if (getattr(self, "config", {}) or {}).get("multiple_instances_enabled"):
                if int(pid) != _mi.get_main_pid():
                    return "", ""
                return _mi._log_identity(_mi.get_main_log_path() or "")
            mapped = _mi._map_logs_to_pids([int(pid)], require_match=True) or {}
            return _mi._log_identity(mapped.get(int(pid)) or "")
        except Exception:
            return "", ""

    def _farmed_main_pid(self):
        """PID of the positively identified main Player, never a secondary."""
        farm = str((getattr(self, "config", {}) or {}).get("roblox_username", "") or "").strip().lower()
        try:
            from . import multi_instance
            pid = multi_instance.get_main_pid()
            if not pid:
                return None
            if farm:
                target_uid, target_name = multi_instance.get_configured_identity()
                path = multi_instance.get_main_log_path()
                uid, name = multi_instance._log_identity(path or "")
                expected_uid = target_uid if str(target_name or "").casefold() == farm else ""
                if multi_instance.identity_matches(uid, name, expected_uid, farm) is not True:
                    return None
        except Exception:
            return None
        return int(pid)

    def _mi_main_closed(self) -> bool:
        """MI: our client is gone while other Roblox windows are still open."""
        cfg = getattr(self, "config", {}) or {}
        if not cfg.get("multiple_instances_enabled", False):
            return False
        if not str(cfg.get("roblox_username", "") or "").strip():
            return False
        now = time.time()
        if (now - float(getattr(self, "_mi_dead_probe_at", 0.0) or 0.0)) < 5.0:
            return False
        self._mi_dead_probe_at = now
        if self._farmed_main_pid():
            self._farm_client_seen_at = now
            self._farm_missing_since = 0.0
            return False
        # A client still booting has no window yet; only a client that was
        # already seen alive this run can be declared closed.
        if not getattr(self, "_farm_client_seen_at", 0.0):
            return False
        # One failed window lookup is not proof: slow PCs can miss a
        # just-recreated window for a moment.
        missing_since = float(getattr(self, "_farm_missing_since", 0.0) or 0.0)
        if not missing_since:
            self._farm_missing_since = now
            return False
        if (now - missing_since) < 10.0:
            return False
        # Reported once; the reconnect cycle owns the retries from here.
        self._farm_client_seen_at = 0.0
        self._farm_missing_since = 0.0
        return True

    def _main_client_window_up(self, old_pid=None) -> bool:
        """True when the (relaunched) main client has a visible window."""
        if not self.check_roblox_procs(force=True):
            return False
        if not bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
            return True
        try:
            from . import multi_instance
            main_pid = multi_instance.get_main_pid()
            if not main_pid or (old_pid and int(main_pid) == int(old_pid)):
                return False
            return bool(multi_instance.get_main_hwnd())
        except Exception:
            return False

    def terminate_roblox_processes(self):
        try:
            # Multi-instance mode: kill ONLY the main window's process so the
            # secondary windows survive a reconnect / fishing failsafe. After
            # the main client relaunches, bind its new log to that same account.
            main_pid = None
            try:
                if bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
                    from . import multi_instance
                    main_pid = multi_instance.get_main_pid()
            except Exception:
                main_pid = None
            if main_pid:
                if not in_runtime_session(main_pid):
                    return
                try:
                    proc = psutil.Process(int(main_pid))
                    # A reconnect can replace the verified Player between the
                    # lookup and close; recheck both its account and process.
                    farm = str((getattr(self, "config", {}) or {}).get(
                        "roblox_username", "") or "").strip().lower()
                    if farm:
                        from . import multi_instance as _mi
                        target_uid, target_name = _mi.get_configured_identity()
                        uid, name = self._pid_identity(main_pid)
                        owner = name or _mi.account_name_for_userid(uid)
                        expected_uid = target_uid if str(target_name or "").casefold() == farm else ""
                        if _mi.identity_matches(uid, name, expected_uid, farm) is not True:
                            owner = owner or f"userid {uid or '?'}"
                            print(f"terminate_roblox_processes: PID {main_pid} is {owner}, not @{farm} - spared")
                            self.append_log(
                                f"[Roblox kill] Main window PID {main_pid} belongs to {owner}, "
                                f"not @{farm} - left running.")
                            return
                    if not farm or self._farmed_main_pid() != proc.pid:
                        return
                    print(f"Terminating MAIN Roblox process only (PID: {proc.pid})")
                    proc.kill()
                    proc.wait(timeout=3)
                except psutil.NoSuchProcess:
                    pass
                except Exception as e:
                    self.error_logging(e, "Error terminating main Roblox process.")
                return

            if bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
                # Nothing resolved as the main window: a kill-all here would
                # take the other accounts down with it.
                print("terminate_roblox_processes: multi-instance mode, no main window resolved - nothing closed")
                return

            # The built-in launcher opens an extra client even with the
            # Multiple-Instances preference OFF (it strips the Roblox
            # singleton handles on EVERY launch regardless of the mode, so a
            # panel launch never closes an existing window). User log
            # with the mode OFF the user closed the main window;
            # the reconnect kill-all below then took the panel-launched
            # second client down with it. Identify live clients by the
            # account written in their client log and spare every client that
            # is clearly NOT the account this macro cycle farms.
            protected_pids, protect_note = self._foreign_roblox_client_pids()
            if protect_note:
                print(f"terminate_roblox_processes: {protect_note}")
                try:
                    self.append_log(f"[Roblox kill] {protect_note}")
                except Exception:
                    pass

            current_user = psutil.Process().username()
            current_user_norm = str(current_user or "").strip().lower()
            target_procs = ['robloxplayerbeta.exe', 'windows10universal.exe',
                            'robloxplayerlauncher.exe', 'robloxcrashhandler.exe']

            for proc in psutil.process_iter(['pid', 'name', 'username', 'exe']):
                try:
                    info = proc.info
                    proc_name_cf = str(info.get('name') or "").casefold()
                    exe_cf = str(info.get('exe') or "").casefold()
                    # Kill every Roblox client/helper, including renamed
                    # multi-instance copies; Roblox Studio is never touched
                    # and the third-party multi-instance LAUNCHER (e.g.
                    # MultipleRobloxInstances.exe) must survive: it is the
                    # tool the user relaunches clients from.
                    from .base_support import ROBLOX_NONCLIENT_HINTS
                    nonclient = any(h in proc_name_cf or h in exe_cf
                                    for h in ROBLOX_NONCLIENT_HINTS)
                    is_target = (not nonclient or proc_name_cf == "robloxcrashhandler.exe") and (
                        proc_name_cf in target_procs
                        or ("roblox" in proc_name_cf)
                        or ("roblox" in exe_cf)
                    )
                    if not is_target or not in_runtime_session(info.get('pid')):
                        continue
                    if int(info.get('pid') or 0) in protected_pids:
                        print(f"Sparing protected Roblox client "
                              f"(PID: {info.get('pid')}) — different account, not the farmed one")
                        continue
                    proc_user_norm = str(proc.info.get('username') or "").strip().lower()
                    if current_user_norm and proc_user_norm and proc_user_norm != current_user_norm: continue
                    print(f"Terminating process: {proc_name_cf or exe_cf or 'roblox process'} (PID: {proc.info.get('pid')})")
                    try:
                        proc.kill()
                        proc.wait(timeout=3)
                    except psutil.TimeoutExpired:
                        pass
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    pass

        except Exception as e:
            self.error_logging(e, "Error in terminate_roblox_processes function.")

    def _foreign_roblox_client_pids(self):
        """PIDs of live Roblox client windows a kill-all must SPARE.

        Used only when the Multiple-Instances preference is OFF (MI mode
        kills the main PID only and already spares secondary windows).
        Returns (protected_pids, human_note). A client is spared only when
        it is clearly NOT the farmed account:
          * its client log names a DIFFERENT account (userid), AND
          * either the farmed account's own client is also live right now,
            or the client was launched by the built-in launcher this session.
        Anything ambiguous (no identity readable, no roblox_username
        configured) returns an empty set — legacy kill-all behavior.
        """
        try:
            if bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
                return set(), ""
            from . import multi_instance as _mi
            from . import instance_launcher as _il
            windows = _mi._windows()
            pids = [int(w["pid"]) for w in windows]
            if not pids:
                return set(), ""
            farm = str((getattr(self, "config", {}) or {}).get("roblox_username", "") or "").strip().lower()
            if not farm:
                return set(), ""
            target_uid, target_name = _mi.get_configured_identity()
            identity_by_pid: dict[int, tuple[str, str, bool | None]] = {}
            try:
                for pid, path in (_mi._map_logs_to_pids(pids) or {}).items():
                    uid, name = _mi._log_identity(path)
                    match = _mi.identity_matches(uid, name, target_uid, target_name)
                    if match is not None:
                        identity_by_pid[int(pid)] = (uid, name, match)
            except Exception:
                identity_by_pid = {}
            if not identity_by_pid:
                return set(), ""
            launched = _il.launcher_launched_accounts()
            launched_ids: set[str] = set()
            try:
                for account in _il._load_accounts():
                    if str(account.get("username", "")).strip().lower() in launched:
                        uid = str(account.get("userid", "") or "").strip()
                        if uid:
                            launched_ids.add(uid)
            except Exception:
                launched_ids = set()
            if any(match for _uid, _name, match in identity_by_pid.values()):
                # Our own client is identifiable among the live ones: every
                # other account's window must survive this kill.
                protected = {p for p, (_uid, _name, match) in identity_by_pid.items() if match is False}
            else:
                # The farmed client is already gone (typical reconnect after
                # the main window was closed) — spare only clients the
                # built-in launcher itself launched this session.
                protected = {p for p, (uid, name, _match) in identity_by_pid.items()
                             if (uid and uid in launched_ids) or (name and name in launched)}
            if not protected:
                return set(), ""
            note = ("sparing foreign client window(s) "
                    + ", ".join(
                        f"PID {p} ({identity_by_pid[p][1] or 'userid ' + identity_by_pid[p][0]})"
                        for p in sorted(protected))
                    + " — only the farmed account's client is closed")
            return protected, note
        except Exception:
            return set(), ""

    def perform_periodic_inventory_screenshot_sync(self):
        try:
            if self.config.get("enable_idle_mode", False): return
            if self._is_fishing_blocked(): return
            if getattr(self, "enable_potion_crafting_var", None) and self.enable_potion_crafting_var.get(): return
            if not getattr(self, "periodical_inventory_var", None) or not self.periodical_inventory_var.get(): return
            if not self.detection_running or self.reconnecting_state: return
            if self._macro_busy_reason(include_scheduler=False): return
            if not self._game_ready_for_actions(): return
            try:
                interval_min = float(self.periodical_inventory_interval_var.get())
            except Exception:
                interval_min = 5.0
            if (datetime.now() - getattr(self, "last_inventory_screenshot_time", datetime.min)) < timedelta(minutes=interval_min):
                return
            if not self.check_roblox_procs(): return
            for _ in range(4):
                if not self.detection_running or self._is_fishing_blocked() or self.auto_pop_state or (getattr(self, "_eden_running", False) or getattr(self, "_potion_thread_active", False)):
                    return
                self.activate_roblox_window()
                if not self._sleep_with_cancel(0.8):
                    return
            search_bar = self.config.get("search_bar", DEFAULT_CONFIG["search_bar"])
            inventory_menu = self.config.get("inventory_menu", DEFAULT_CONFIG["inventory_menu"])
            items_tab = self.config.get("items_tab", DEFAULT_CONFIG["items_tab"])
            inventory_close_button = self.config.get("inventory_close_button", DEFAULT_CONFIG["inventory_close_button"])
            if inventory_menu and inventory_menu[0]:
                try:
                    autoit.mouse_click("left", inventory_menu[0], inventory_menu[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(inventory_menu[0], inventory_menu[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.35):
                    return
            if items_tab and items_tab[0]:
                try:
                    autoit.mouse_click("left", items_tab[0], items_tab[1], 1, speed=3)
                    if not self._sleep_with_cancel(1):
                        return
                    autoit.mouse_click("left", search_bar[0], search_bar[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(items_tab[0], items_tab[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.35):
                    return
            try:
                screenshot_dir = str(IMAGES_DIR)
                os.makedirs(screenshot_dir, exist_ok=True)
                filename = os.path.join(screenshot_dir, f"inventory_screenshot_{int(time.time())}.png")
                img = self._capture_game_for_notification()
                img.save(filename)
                self.send_inventory_screenshot_webhook(filename)
                self.last_inventory_screenshot_time = datetime.now()
            except Exception as e:
                self.error_logging(e, "Error taking/sending inventory screenshot")
            try:
                if inventory_close_button and inventory_close_button[0]:
                    try:
                        autoit.mouse_click("left", inventory_close_button[0], inventory_close_button[1], 1, speed=3)
                    except Exception:
                        try:
                            self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
                        except Exception:
                            pass
                    self._sleep_with_cancel(0.22)
            except Exception as e:
                self.error_logging(e, "Error while closing inventory after screenshot")
        except Exception as e:
            self.error_logging(e, "Error in perform_periodic_inventory_screenshot_sync")

    def Global_MouseClick(self, x, y, click=1, *, before_click=None, expected_hwnd=None, focus_delay=0.335):
        try:
            if not self.is_roblox_focused() and (expected_hwnd is not None or not self.activate_roblox_window()):
                return False
            hwnd = win32gui.GetForegroundWindow()
            if expected_hwnd is not None and hwnd != expected_hwnd:
                return False
            rect = get_client_rect_screen(hwnd)
            if before_click is not None and sys.platform == "win32":
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                birth = psutil.Process(pid).create_time()
            time.sleep(focus_delay)
            if hwnd != win32gui.GetForegroundWindow() or not self.is_roblox_focused():
                return False
            if get_client_rect_screen(hwnd) != rect or not valid_client_point((x, y), rect):
                return False
            if before_click is not None:
                # The caller can veto an obsolete action, not an ordinary pointer movement.
                # AutoIt owns the complete smooth move and click, as in 1.1.9.
                if (sys.platform == "win32" and win32gui.WindowFromPoint((x, y)) != hwnd
                        or not before_click()):
                    return False
                if (hwnd != win32gui.GetForegroundWindow() or not self.is_roblox_focused()
                        or get_client_rect_screen(hwnd) != rect):
                    return False
                if sys.platform == "win32" and (
                        win32gui.WindowFromPoint((x, y)) != hwnd
                        or win32process.GetWindowThreadProcessId(hwnd)[1] != pid
                        or psutil.Process(pid).create_time() != birth):
                    return False
            autoit.mouse_click("left", x, y, click, speed=3)
            return True
        except Exception:
            return False

    def use_portable_crack(self):
        try:
            self._action_scheduler.enqueue_action(self._teleport_crack_impl, name="teleport_crack", priority=8)
        except Exception:
            try:
                self._teleport_crack_impl()
            except Exception:
                pass

    def _teleport_crack_impl(self, ignore_eden=False):
        if getattr(self, "_jake_full_owns_game", lambda: False)():
            return
        self._portable_crack_running = True
        fishing_override = self._owns_fishing_callback()
        try:
            def _cancelled():
                if fishing_override:
                    return (not self.detection_running or self.reconnecting_state
                            or not self._fishing_item_allowed())
                return (
                    not self.detection_running
                    or self.reconnecting_state
                    or self.auto_pop_state
                    or self.on_auto_merchant_state
                    or (self.is_fishing_mode_enabled() if ignore_eden else self._is_fishing_blocked())
                    or self._potion_owns_game()
                    or (not ignore_eden and getattr(self, "_eden_running", False))
                )

            def allowed():
                return (not _cancelled() and not self._biome_action_pending()
                        and (not fishing_override or self._fishing_item_allowed()))

            if not self._game_ready_for_actions():
                return False
            return self._use_inventory_item("portable crack", allowed=allowed, fishing=fishing_override,
                                            replace=replace_field_text)
        except Exception as e:
            self.error_logging(e, "Error in _teleport_crack_impl function.")
            return False
        finally:
            self._portable_crack_running = False

    def br_sc_blocked_reason(self, fishing_override=False, *, check_biome=True, for_queue=False):
        """Return a human-readable reason why BR/SC usage is blocked right now,
        or None when it may proceed. Single source of truth shared by the item
        scheduler (auto_biome_change) and _use_br_sc_impl, so the cooldown is
        only consumed when the item can actually be used — previously a
        blocked attempt (e.g. disabled biome) silently burned the 21/36 min
        cooldown and the item went unused for that whole window."""
        try:
            if not self.detection_running:
                return "detection stopped"
            if self.reconnecting_state:
                return "reconnecting"
            if not self._game_ready_for_actions():
                return "not in the game"
            if check_biome:
                from .biome_selector import at_selected_biome
                if at_selected_biome(self.config, self.current_biome, fishing_override):
                    return "selected biome already active"
                if self.current_biome in ("GLITCHED", "DREAMSPACE", "CYBERSPACE"):
                    return f"biome {self.current_biome}"
                if self.current_biome in self.config.get("disabled_biomes_br_sc", []):
                    return f"biome {self.current_biome} disabled"
            if not fishing_override:
                if self.auto_pop_state:
                    return "auto pop running"
                if self.on_auto_merchant_state:
                    return "merchant running"
                if self._potion_owns_game():
                    return "potion crafting"
                if self._is_fishing_blocked():
                    return "fishing active"
                if getattr(self, "_mt_running", False):
                    return "merchant teleporter running"
                if (getattr(self, "_eden_running", False)
                        or getattr(self, "_potion_thread_active", False)):
                    return "eden/potion running"
                if getattr(self, "_obby_running", False):
                    return "obby path running"
                if getattr(self, "_mm_session_active", False):
                    return "memory match running"
                if getattr(self, "_custom_path_running", False):
                    return "custom path running"
                if getattr(self, "_remote_running", False):
                    return "remote action running"
                _scheduler = getattr(self, "_action_scheduler", None)
                if _scheduler is not None and not getattr(self, "_br_sc_running", False):
                    # When BR/SC IS the running scheduled action, _action_active
                    # matches our own run. Counting it blocked cancelled every
                    # scheduler-driven item use instantly — the log said "fired"
                    # while the item was never actually used in game.
                    try:
                        if _scheduler._action_active.is_set() and not (for_queue and getattr(self, "_jake_crafting", False)):
                            return "scheduled action running"
                    except Exception:
                        pass
            return None
        except Exception:
            return "could not verify game state"

    def _log_item_postponed(self, item_name, reason):
        """Throttled log (max once per 60s per item) for postponed item usage."""
        try:
            now = datetime.now()
            last_map = getattr(self, "_item_postpone_log_at", None)
            if not isinstance(last_map, dict):
                last_map = {}
            if now - last_map.get(item_name, datetime.min) < timedelta(seconds=60):
                return
            last_map[item_name] = now
            self._item_postpone_log_at = last_map
            self.append_log(f"[Items] {item_name} postponed: {reason}; will retry when free.")
        except Exception:
            pass

    def use_br_sc(self, item_name):
        try:
            self._action_scheduler.enqueue_action(lambda: self._use_br_sc_impl(item_name), name=f"use_br_sc:{item_name}", priority=6)
        except Exception:
            try:
                self._use_br_sc_impl(item_name)
            except Exception:
                pass

    def _bs_allowed(self, fishing=False, *, for_queue=False):
        from .biome_selector import biome_allowed
        from .base_support import rare_biomes
        key = "fishing_use_bs_every_x_fish" if fishing else "biome_selector"
        return (self.config.get(key) is True and not self._biome_action_pending()
                and not self.br_sc_blocked_reason(fishing, for_queue=for_queue)
                and (not fishing or self._fishing_item_allowed())
                and biome_allowed(self.config, self.current_biome, getattr(self, "biome_data", {}), rare_biomes))

    def _use_bs_impl(self):
        from .biome_selector import SelectorResult, run_on_actor
        fishing = self._owns_fishing_callback()
        if self.is_fishing_mode_enabled() and not fishing:
            return SelectorResult("blocked")
        if time.time() < getattr(self, "_bs_next_attempt_at", 0):
            return SelectorResult("cooldown")
        if getattr(self, "_br_sc_running", False) or getattr(self, "_mt_running", False):
            return SelectorResult("blocked")
        lock = self.__dict__.setdefault("_inventory_item_lock", threading.Lock())
        if not lock.acquire(blocking=False):
            return SelectorResult("blocked")
        self._br_sc_running = self._bs_running = True
        try:
            def allowed():
                return self._bs_allowed(fishing)
            if not allowed():
                return SelectorResult("blocked")
            result = run_on_actor(self, open_item=lambda: self._use_inventory_item_locked(
                "biome selector", allowed=allowed, fishing=fishing, replace=replace_field_text, opens_selector=True),
                allowed=allowed, fishing=fishing)
            self._bs_next_attempt_at = time.time() + result.retry_seconds
            self.append_log(f"[Items] Biome Selector: {result.status}.")
            return result
        finally:
            self._br_sc_running = self._bs_running = False
            lock.release()

    def _input_session_key(self):
        """Keep one foreground client and one set of screen coordinates for this action."""
        try:
            if not self.is_roblox_focused():
                return None
            hwnd = win32gui.GetForegroundWindow()
            rect = get_client_rect_screen(hwnd)
            windows = self._find_roblox_hwnds()
            if (not hwnd or not rect or hwnd not in windows or hwnd != self._preferred_main_hwnd(windows)
                    or (len(windows) != 1 and not self.config.get("multiple_instances_enabled"))):
                return None
            pid = born = None
            if sys.platform == "win32":
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                born = psutil.Process(pid).create_time()
            return hwnd, pid, born, tuple(rect)
        except Exception:
            return None

    def _inventory_visible(self):
        """Read the tabs, independently of the small close glyph."""
        try:
            point = self.config.get("items_tab", DEFAULT_CONFIG["items_tab"])
            if not merchant_point_configured(point):
                return False
            rect = get_client_rect_screen(win32gui.GetForegroundWindow())
            if not valid_client_point(point, rect):
                return None if getattr(self, "_fishing_panel_pending", None) else False
            x, y = point
            left, top = max(x - 100, rect[0]), max(y - 25, rect[1])
            region = (left, top, min(x + 100, rect[0] + rect[2]) - left, min(y + 25, rect[1] + rect[3]) - top)
            text = self.extract_text_winocr(region, failure=None)
            if text is None:
                return None
            return bool(re.search(r"\b(?:[iIl1]tems?|inventory)\b", text, re.I))
        except Exception:
            return None

    @staticmethod
    def _finish_pending_merchant(t):
        """Clean up a preempted visit only on its original live client, never after reconnect."""
        host = getattr(getattr(t, "lease", None), "t", t)
        pending = vars(host).get("_unfinished_merchant_panels")
        if not pending:
            return True
        key = t._input_session_key()
        if not key:
            return False
        rec = pending.get(key[0])
        if not rec:
            return True
        kind, saved, generation, advance, target, region, *unreported = rec
        pending_name = unreported[0] if unreported else None
        current = (getattr(host, "_detection_gen", None), getattr(host, "_reconnect_generation", None))
        if key != saved or current != generation:
            pending.pop(key[0], None)
            return True
        def owned():
            return (t.detection_running and not t.reconnecting_state and t._input_session_key() == saved
                    and current == (getattr(host, "_detection_gen", None),getattr(host, "_reconnect_generation", None)))
        if not owned():
            return False
        # If E never produced an identifiable dialogue, do not click Leave in the game world.
        if kind != "shop":
            if kind == "attempted_e":
                pending_name = t._merchant_dialogue_at(region)
                if not owned():
                    return False
                if not pending_name:
                    t.append_log("[Merchant] Previous dialogue not identified; no Leave input sent.")
                    pending.pop(key[0], None)
                    return True
                pending[key[0]] = ("dialogue", saved, generation, advance, target, region, pending_name)
                t.append_log(f"[Merchant] Confirmed {pending_name}'s dialogue during cleanup.")
            input_delay = int(t.config.get("inventory_click_delay", "0")) / 1000.0
            if not advance_merchant_dialogue(
                advance,
                lambda point: t.Global_MouseClick(*point, expected_hwnd=key[0], before_click=owned),
                lambda seconds: t._merchant_wait(seconds, lambda: not owned()),
                input_delay,
            ):
                return False
            if pending_name and owned():
                ActionsMixin._notify_teleporter_merchant(t, pending_name, "dialogue", key[0], saved[3], owned)
                # A failed Leave must not trigger the same notification on retry.
                pending[key[0]] = ("dialogue", saved, generation, advance, target, region)
        if not t.Global_MouseClick(*target,expected_hwnd=key[0],before_click=owned):
            return False
        pending.pop(key[0],None)
        if tuple(getattr(t,"_fishing_panel_pending",()) or ()) == tuple(target):
            t._fishing_panel_pending=None
        return True

    @staticmethod
    def _remember_fishing_panel(t, point, key):
        """Remember a panel opened by our own action, not by inspecting the screen."""
        if key and valid_client_point(point, key[3]):
            t._fishing_panel_pending = tuple(point)
            t._fishing_panel_owner = (tuple(point), key,
                                      getattr(t, "_detection_gen", None),
                                      getattr(t, "_reconnect_generation", None))

    @staticmethod
    def _remember_pending_inventory(t, point, key):
        host = getattr(getattr(t, "lease", None), "t", t)
        if key and valid_client_point(point, key[3]):
            generation = (getattr(host, "_detection_gen", None), getattr(host, "_reconnect_generation", None))
            pending = vars(host).setdefault("_unfinished_inventory_panels", {})
            # Old game sessions cannot close a window in the new session.
            for hwnd, rec in list(pending.items()):
                if rec[2] != generation:
                    pending.pop(hwnd, None)
            pending[key[0]] = (tuple(point), key, generation)

    @staticmethod
    def _forget_pending_inventory(t, point, key):
        host = getattr(getattr(t, "lease", None), "t", t)
        pending = vars(host).get("_unfinished_inventory_panels", {})
        rec = pending.get(key[0])
        if rec and rec[:2] == (tuple(point), key):
            pending.pop(key[0], None)
        owner = (tuple(point), key, getattr(t, "_detection_gen", None),
                 getattr(t, "_reconnect_generation", None))
        if getattr(t, "_fishing_panel_owner", None) == owner:
            t._fishing_panel_pending = t._fishing_panel_owner = None

    @staticmethod
    def _finish_pending_inventory(t, *, can_input=None):
        host = getattr(getattr(t, "lease", None), "t", t)
        pending = vars(host).get("_unfinished_inventory_panels")
        if not pending:
            return True
        key = t._input_session_key()
        if not key:
            return False
        rec = pending.get(key[0])
        if not rec:
            return True
        point, saved, generation = rec
        current = (getattr(host, "_detection_gen", None), getattr(host, "_reconnect_generation", None))
        if key[:3] != saved[:3] or current != generation:
            pending.pop(key[0], None)
            if getattr(t, "_fishing_panel_owner", None) == (point, saved, *generation):
                t._fishing_panel_pending = t._fishing_panel_owner = None
            return True
        if key != saved or not valid_client_point(point, key[3]):
            return False

        def owned():
            active = (can_input() if can_input is not None else
                      t.detection_running and not t.reconnecting_state and t._game_ready_for_actions())
            return (active and t._input_session_key() == saved and pending.get(key[0]) == rec
                    and current == (getattr(host, "_detection_gen", None), getattr(host, "_reconnect_generation", None)))

        # One deferred close, on this client only.
        if not owned() or not t.Global_MouseClick(*point, expected_hwnd=key[0], before_click=owned):
            return False
        ActionsMixin._forget_pending_inventory(t, point, saved)
        return t._merchant_wait(0.35, lambda: t._input_session_key() != saved
                                or (can_input is not None and not can_input()))

    def _fishing_panel_clear(self):
        if (not self.detection_running or self.reconnecting_state or not self._game_ready_for_actions()
                or not self.is_roblox_focused()):
            return False
        key = self._input_session_key()
        if not key:
            return False
        if not ActionsMixin._finish_pending_merchant(self) or not ActionsMixin._finish_pending_inventory(self):
            return False
        point = getattr(self, "_fishing_panel_pending", None)
        if not point:
            self._fishing_panel_owner = None
            return self._input_session_key() == key
        expected = (tuple(point), key, getattr(self, "_detection_gen", None),
                    getattr(self, "_reconnect_generation", None))
        if getattr(self, "_fishing_panel_owner", None) != expected or not valid_client_point(point, key[3]):
            # An old marker must never send a click to a different game session.
            self._fishing_panel_pending = self._fishing_panel_owner = None
            return self._input_session_key() == key

        def owned():
            return (self.detection_running and not self.reconnecting_state and self._game_ready_for_actions()
                    and self._input_session_key() == key
                    and (getattr(self, "_detection_gen", None), getattr(self, "_reconnect_generation", None)) == expected[2:])

        # We own the interrupted action: send its calibrated close once.
        # Fishing itself verifies Fish, never the appearance of another UI.
        if not owned() or not self.Global_MouseClick(*point, expected_hwnd=key[0], before_click=owned):
            return False
        self._fishing_panel_pending = self._fishing_panel_owner = None
        self._merchant_wait(0.35, lambda: not owned())
        return owned()

    def _use_inventory_item(self, item, *, allowed, replace=replace_field_text, fishing=False):
        """Serialize inventory toggles across item actions, including Eden and fishing."""
        lock = self.__dict__.setdefault("_inventory_item_lock", threading.Lock())
        if not lock.acquire(blocking=False):
            self._log_item_postponed(item, "another item is using the inventory")
            return False
        try:
            return self._use_inventory_item_locked(item, allowed=allowed, replace=replace, fishing=fishing)
        finally:
            lock.release()

    def _use_inventory_item_locked(self, item, *, allowed, replace, fishing, quantity=1, on_used=None,
                                   opens_selector=False):
        """Return True only after a checked Use input. Closing the panel is a separate gate."""
        from .item_labels import item_search_text

        item = item_search_text(item)
        device = vars(self).get("_bound_profile_device") or autoit
        keys = ("inventory_menu", "items_tab", "search_bar", "first_item_inventory_slot_pos",
                "amount_box", "use_button", "inventory_close_button")
        points = [self.config.get(k, DEFAULT_CONFIG[k]) for k in keys]
        if not all(merchant_point_configured(p) for p in points):
            self._log_item_postponed(item, "missing inventory calibration")
            return False
        menu, items, search, slot, amount, use, close = map(tuple, points)
        if not allowed():
            self._log_item_postponed(item, "waiting for the previous action")
            return False
        if not fishing:
            self.activate_roblox_window()
        if (not ActionsMixin._finish_pending_merchant(self) or not ActionsMixin._finish_pending_inventory(self)
                or getattr(self, "_fishing_panel_pending", None)):
            self._log_item_postponed(item, "waiting for the previous panel")
            return False
        key = self._input_session_key()
        if not key:
            self._log_item_postponed(item, "main window not focused")
            return False
        if not all(valid_client_point(p, key[3]) for p in points):
            self._log_item_postponed(item, "inventory point outside the current game window")
            return False
        generation = getattr(self, "_detection_gen", None), getattr(self, "_reconnect_generation", None)
        delay = max(0, int(self.config.get("inventory_click_delay", 0))) / 1000
        opened = submitted = False
        stage = "inventory"
        reason = ""

        def bound():
            active = getattr(self, "_fishing_input_active", None)
            return (self.detection_running and not self.reconnecting_state and (not active or active())
                    and generation == (getattr(self, "_detection_gen", None), getattr(self, "_reconnect_generation", None))
                    and self._game_ready_for_actions() and self._input_session_key() == key)

        def ready():
            nonlocal reason
            if reason:
                return False
            if not bound():
                reason = "window, focus or game session changed"
            elif not allowed():
                reason = "action interrupted"
            return not reason

        def click(point):
            return ready() and self.Global_MouseClick(*point, expected_hwnd=key[0], before_click=ready)

        def wait(seconds):
            return self._merchant_wait(seconds + delay, lambda: not ready()) and ready()

        def field(value):
            def write(value):
                if not ready():
                    return False
                return self._safe_type_text(value, ready=ready, whole=stage == "search field")
            def guarded_send(token):
                # Always release a modifier we already pressed, even on cancellation.
                if token == "{SHIFTUP}" or ready():
                    return device.send(token)
                return False
            def failed(cause):
                nonlocal reason
                reason = reason or f"{stage}: {cause}"
            return replace(guarded_send, write, value, ready, on_abort=failed)

        try:
            ensure_english_layout_silent()
            if not ready():
                return False
            if not click(menu):
                return False
            opened = True
            ActionsMixin._remember_pending_inventory(self, close, key)
            if fishing:
                ActionsMixin._remember_fishing_panel(self, close, key)
            if not wait(0.6):
                return False
            stage = "inventory tab"
            if not click(items) or not wait(0.45):
                return False
            stage = "search field"
            if not click(search) or not wait(0.25):
                return False
            if not field(item):
                return False
            stage = "first slot"
            if not wait(0.65):
                return False
            if self.config.get("enable_ocr_failsafe", False):
                if not self._ocr_first_slot_matches(item, strict=False):
                    if not wait(0.4) or not self._ocr_first_slot_matches(item, strict=False):
                        reason = "first slot did not confirm the requested item"
                        if fishing:
                            self._unconfirmed_inventory_item = item
                        return False
            if not click(slot) or not wait(0.4):
                return False
            stage = "amount field"
            if not click(amount) or not wait(0.16) or not field(str(quantity)) or not wait(0.2):
                return False
            stage = "Use"
            if not click(use):
                return False
            submitted = True
            if opens_selector:
                # Use transfers ownership from inventory to the selector.
                opened = False
                ActionsMixin._forget_pending_inventory(self, close, key)
            if on_used is not None:on_used()
            self.append_log(f"[Items] {item}: Use input sent.")
            wait(0.45)
            return True
        finally:
            if not submitted:
                self._log_item_postponed(item, reason or f"{stage} input not completed")
            if opened:
                # Close our inventory once on the same client.
                if bound() and self.Global_MouseClick(*close, expected_hwnd=key[0], before_click=bound):
                    ActionsMixin._forget_pending_inventory(self, close, key)
                    self._merchant_wait(0.35 + delay, lambda: not bound())

    def _use_br_sc_impl(self, item_name):
        self._unconfirmed_inventory_item = None
        fishing = self._owns_fishing_callback()
        if (getattr(self, "_br_sc_running", False) or getattr(self, "_mt_running", False)
                or (getattr(self, "_fishing_busy", False) and not fishing)):
            return False
        self._br_sc_running = True
        try:
            def allowed():
                return (not self._biome_action_pending() and not self.br_sc_blocked_reason(fishing)
                        and (not fishing or self._fishing_item_allowed()))

            reason = self.br_sc_blocked_reason(fishing)
            if reason:
                self._log_item_postponed(item_name, reason)
                return False
            return self._use_inventory_item(item_name, allowed=allowed, fishing=fishing, replace=replace_field_text)
        except Exception as e:
            self.error_logging(e, "Error in use_br_sc function.")
            return False
        finally:
            self._br_sc_running = False

    def _merchant_wait(self, seconds, cancelled):
        deadline = time.monotonic() + max(0.0, seconds)
        while not cancelled():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            time.sleep(min(0.05, remaining))
        return False

    def _merchant_dialogue_at(self, region, screenshot=None):
        x, y, width, height = region
        regions = [(x, y, width, height)]
        if width >= height * 3:
            regions.insert(0, (x, y, width * 3 // 5, height))
        for crop in regions:
            image = None
            if screenshot is not None:
                left, top, w, h = crop
                image = screenshot.crop((left, top, left + w, top + h))
            name = merchant_dialogue_name(self.extract_text_winocr(crop, screenshot=image, preserve_lines=True))
            if name:
                return name
        return None

    def _merchant_detail(self, message):
        if detailed_log_enabled(self.config, "merchants"):
            self.append_log(f"[Merchant] [Details] {message}")

    @staticmethod
    def _notify_teleporter_merchant(t, name, phase, hwnd, rect, owned):
        image = None
        try:
            last_sent = getattr(t, "last_merchant_sent", {})
            due = (name, "ocr") not in last_sent or time.time() - last_sent[name, "ocr"] >= MERCHANT_ALERT_COOLDOWN
            webhook_list = getattr(t, "get_webhook_list", None)
            if phase and due and webhook_list and webhook_list() and owned():
                from .coordinates import capture_roblox_client
                frame = capture_roblox_client(hwnd)
                if frame is not None and frame.size == tuple(rect[2:]) and owned():
                    image = frame
                else:
                    t._merchant_detail(f"{name}: could not capture the {phase} window.")
        except Exception:
            t.append_log(f"[Merchant] Could not capture the {phase} screenshot.")
        try:
            if image is None:
                sent = t._notify_merchant_arrival(name, source="teleporter")
            else:
                sent = t._notify_merchant_arrival(name, image, source="teleporter")
            if sent is False:
                t.append_log(f"[Merchant] {name}: notification on cooldown.")
        except Exception:
            t.append_log(f"[Merchant] Could not send the {name} notification.")

    def Merchant_Handler(self):
        device = vars(self).get("_bound_profile_device") or autoit
        from .coordinates import get_client_rect_screen, valid_client_point

        if getattr(self, "_jake_full_owns_game", lambda: False)():
            return False
        shop_open = dialogue_open = attempted_e = False
        merchant_name = None
        notified = False

        def notify_arrival(phase=None):
            """Send one alert regardless of whether capturing the desired UI succeeds."""
            nonlocal notified
            if notified or not merchant_name:
                return
            notified = True
            ActionsMixin._notify_teleporter_merchant(self, merchant_name, phase, visit_hwnd, visit_rect, same_window)

        try:
            fishing_override = self._owns_fishing_callback()
            exchange_items = {}
            visit_hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
            exchanging = False
            visit_session = self._input_session_key()
            if not visit_hwnd or not visit_session or visit_session[0] != visit_hwnd:
                return False
            visit_rect = visit_session[3]
            generation = (getattr(self, "_detection_gen", None), getattr(self, "_reconnect_generation", None))
            host = getattr(getattr(self,"lease",None),"t",self)
            cleanup_generation = (getattr(host,"_detection_gen",None),getattr(host,"_reconnect_generation",None))
            if not ActionsMixin._finish_pending_merchant(self):
                return False

            def same_window():
                return (self.detection_running and not self.reconnecting_state
                        and generation == (getattr(self, "_detection_gen", None), getattr(self, "_reconnect_generation", None))
                        and self._input_session_key() == visit_session)

            def _cancelled():
                if not same_window():
                    return True
                if visit_hwnd and visit_hwnd != self._preferred_main_hwnd(self._find_roblox_hwnds()):
                    return True
                if exchanging and (self._biome_action_pending() or not self.is_roblox_focused()
                                   or exchange_selection(self.config) != exchange_items):
                    return True
                if getattr(self, "_jake_full_owns_game", lambda: False)():
                    return True
                if fishing_override:
                    return (not self.detection_running or self.reconnecting_state
                            or not self._game_ready_for_actions() or not self._fishing_item_allowed())
                return (
                    not self.detection_running
                    or self.reconnecting_state
                    or self.auto_pop_state
                    or self._is_fishing_blocked()
                    or self._potion_owns_game()
                    or getattr(self, "_eden_running", False)
                )

            def wait(seconds):
                return self._merchant_wait(seconds, _cancelled)

            def click(point, *, quick=False):
                return (not _cancelled() and self.Global_MouseClick(*point, expected_hwnd=visit_hwnd,
                        before_click=lambda: not _cancelled(), focus_delay=0 if quick else 0.335))

            def close_owned_panel(point):
                if not same_window():
                    return False
                ok = self.Global_MouseClick(*point, expected_hwnd=visit_hwnd, before_click=same_window)
                if ok and fishing_override:
                    self._fishing_panel_pending = self._fishing_panel_owner = None
                return ok

            def leave_dialogue(*, photograph=False):
                nonlocal dialogue_open, attempted_e
                if not same_window():
                    return False
                if not advance_merchant_dialogue(
                    merchant_dialogue_box,
                    lambda point: same_window() and self.Global_MouseClick(
                        *point, expected_hwnd=visit_hwnd, before_click=same_window
                    ),
                    lambda seconds: self._merchant_wait(seconds, lambda: not same_window()),
                    inventory_click_delay,
                ):
                    self._merchant_detail("Could not advance dialogue before leaving.")
                    return False
                if photograph:
                    notify_arrival("dialogue")
                if close_owned_panel(merchant_leave_button):
                    dialogue_open = attempted_e = False
                    return True
                return False

            if _cancelled() or self._biome_action_pending():
                return False

            self.on_auto_merchant_state = True
            merchant_name_ocr_pos = self.config.get("merchant_name_ocr_pos",[])
            merchant_open_button = self.config.get("merchant_open_button",[])
            merchant_leave_button = self.config.get("merchant_leave_button", [])
            merchant_close_button = self.config.get("merchant_close_button", DEFAULT_CONFIG["merchant_close_button"])
            first_item_slot_pos = self.config.get("first_item_merchant_slot_pos", DEFAULT_CONFIG["first_item_merchant_slot_pos"])
            second_item_slot_pos = self.config.get("second_item_merchant_slot_pos")
            item_name_ocr_pos = self.config.get("item_name_ocr_pos", ())
            merchant_dialogue_box = self.config.get("merchant_dialogue_box",[])
            dialogue_points = (merchant_leave_button, merchant_dialogue_box)
            if (not all(merchant_point_configured(point) for point in dialogue_points)
                    or not valid_client_point(merchant_leave_button, visit_rect)
                    or len(merchant_name_ocr_pos) != 4 or min(merchant_name_ocr_pos[2:]) <= 0):
                self.append_log("[Merchant] Dialogue calibration is incomplete; skipping merchant clicks.")
                return False
            try:
                merchant_extra_slot = int(self.config.get("merchant_extra_slot", "0"))
            except (TypeError, ValueError, OverflowError):
                merchant_extra_slot = 0

            def shop_calibrated(button):
                points = (button, merchant_close_button, first_item_slot_pos)
                title = merchant_item_title_region(item_name_ocr_pos)
                return (all(merchant_point_configured(point) and valid_client_point(point, visit_rect)
                            for point in points)
                        and title is not None and valid_client_region(title, visit_rect))

            if not hasattr(self, "last_merchant_sent"):
                self.last_merchant_sent = {}
            if "_bound_profile_device" in vars(self):
                cooldowns = self.__dict__.setdefault("_merchant_visit_times", {})
            else:
                account_key = getattr(self, "_reconnect_account_key", lambda: None)()
                if isinstance(account_key,tuple) and len(account_key)>=2 and account_key[1]:
                    account_key=account_key[:2]  # The same named player may return with a new PID.
                cooldowns = self.__dict__.setdefault("_merchant_cooldowns_by_owner", {}).setdefault(account_key, {})

            def open_dialogue(expected=None):
                nonlocal dialogue_open, attempted_e
                # A previous visit may have left its dialogue visible or the teleporter may have opened it.
                existing = self._merchant_dialogue_at(merchant_name_ocr_pos)
                if existing and same_window():
                    dialogue_open = True
                    self.append_log(f"[Merchant] Confirmed {existing}'s dialogue.")
                    return existing if not expected or expected == existing else None
                for attempt in range(1, 3):
                    if _cancelled() or not self.is_roblox_focused():
                        return None
                    ensure_english_layout_silent()
                    if _cancelled() or not self.is_roblox_focused():
                        return None
                    self._merchant_detail(f"Pressing E to open dialogue ({attempt}/2).")
                    try:
                        attempted_e = True
                        device.send("{E down}")
                        if not wait(0.15):
                            return None
                    finally:
                        device.send("{E up}")
                    for scan in range(4):
                        if not wait(0.65 if scan == 0 else 0.45) or not self.is_roblox_focused():
                            return None
                        detected = self._merchant_dialogue_at(merchant_name_ocr_pos)
                        if detected:
                            if not same_window():
                                return None
                            dialogue_open = True
                            if expected and detected != expected:
                                return None
                            # OCR confirmed this merchant on the owned client. Even if
                            # purchase work is now cancelled, report it and close its dialogue.
                            self.append_log(f"[Merchant] Confirmed {detected}'s dialogue.")
                            return detected
                return None

            def open_shop(button):
                nonlocal shop_open, dialogue_open, attempted_e
                action = "Exchange" if exchanging else "Open"
                if not advance_merchant_dialogue(
                    merchant_dialogue_box, click, wait, inventory_click_delay
                ):
                    self._merchant_detail(f"{merchant_name}: dialogue skip interrupted before {action}.")
                    return False
                if _cancelled() or not self.is_roblox_focused() or not click(button):
                    self._merchant_detail(f"{merchant_name}: {action} input interrupted.")
                    return False
                self.append_log(f"[Merchant] {merchant_name}: dialogue skip and {action} input sent.")
                dialogue_open, shop_open, attempted_e = False, True, False
                if fishing_override:
                    ActionsMixin._remember_fishing_panel(self, merchant_close_button, visit_session)
                return wait(2.55 + inventory_click_delay)

            inventory_click_delay = int(self.config.get("inventory_click_delay", "0")) / 1000.0
            merchant_name = open_dialogue()
            if merchant_name:
                # A teleporter may reach a different merchant while the previous one is on cooldown.
                last = cooldowns.get(merchant_name)
                if last is not None and 0 <= time.time() - last < 300:
                    notified = True
                    if not leave_dialogue():
                        return False
                    self.append_log(f"[Merchant] {merchant_name}: visit on cooldown; left dialogue without another notification.")
                    return True
                catalog = set(DEFAULT_CONFIG.get(f"{merchant_name}_Items", {}))
                shop_items = self.config.get(f"{merchant_name}_Items", {})
                if isinstance(shop_items, dict):
                    catalog.update(k for k in shop_items if isinstance(k, str))
                else:
                    shop_items = {}
                has_purchases = any(isinstance(row, (list, tuple)) and row and row[0] in (True, 1)
                                    for row in shop_items.values())
                exchange_items = exchange_selection(self.config) if merchant_name == "Jester" else {}
                seen_slots = {}
                scans = [[], []]

                if "merchant_counts" not in self.config:
                    self.config["merchant_counts"] = {"Jester": 0, "Mari": 0, "Rin": 0}
                self.config["merchant_counts"][merchant_name] = self.config["merchant_counts"].get(merchant_name, 0) + 1
                self.save_config()
                self.append_log(f"[Merchant Detection] {merchant_name} count: {self.config['merchant_counts'][merchant_name]}")

                def _process_merchant_slots(item_map, exchange_phase=False):
                    if not isinstance(item_map, dict):
                        item_map = {}

                    def item_key(text):
                        name = merchant_item_name(text)
                        return re.sub(r"[\s']+", "", name) if exchange_phase else name

                    item_keys = {item_name: item_key(item_name) for item_name in item_map}

                    # Keep sent transactions for both passes, but not across
                    # Shop and Exchange. A sent click isn't safe to retry.
                    handled_items = set()
                    handled_slots = set()
                    total_slots = 5 + max(0, merchant_extra_slot)
                    hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
                    rect = get_client_rect_screen(hwnd) if hwnd else None
                    item_title_region = merchant_item_title_region(item_name_ocr_pos)
                    if not item_title_region or (rect and not valid_client_region(item_title_region, rect)):
                        self.append_log("[Merchant] Check Item Name OCR Region in calibration.")
                        return False
                    x, y = first_item_slot_pos
                    if merchant_point_configured(second_item_slot_pos) and second_item_slot_pos[0] > x:
                        step_x, step_y = second_item_slot_pos[0] - x, second_item_slot_pos[1] - y
                    else:
                        step_x = round(193 * rect[2] / 1920) if rect else 193
                        step_y = 0
                    # Both ends share the same screen coordinates. Keep the
                    # material names across pages and slot guards across retries.
                    passes = ((0, 0), (0, 1), (1, 0), (1, 1)) if exchange_phase else ((0, 0), (0, 1))
                    for page, pass_index in passes:
                        if exchange_phase and pass_index == 0:
                            if _cancelled() or (rect and not valid_client_point((x, y), rect)):
                                return False
                            device.mouse_move(x, y, speed=3)
                            if _cancelled():
                                return False
                            device.mouse_wheel("down" if page else "up", scroll_amount)
                            if not wait(0.35 + inventory_click_delay):
                                return False
                        for slot_index in range(total_slots):
                            if _cancelled():
                                return False
                            if self._biome_action_pending():
                                return True

                            slot = x + slot_index * step_x, y + slot_index * step_y
                            if rect and not valid_client_point(slot, rect):
                                break
                            if not click(slot):
                                return False
                            # Give the title more time on the retry in case
                            # the first pass landed during a slow UI update.
                            if not wait((0.55 if pass_index else 0.35) + inventory_click_delay):
                                return False
                            if not self.is_roblox_focused():
                                return False
                            text = self.extract_text_winocr(item_title_region, preserve_lines=True)
                            if not notified and (not exchange_phase or not has_purchases):
                                notify_arrival("exchange" if exchange_phase else "shop")
                            if exchange_phase:
                                visible_keys = {item_key(line) for line in (text or "").splitlines()} - {""}
                                matches = [name for name, key in item_keys.items() if key in visible_keys]
                                item_name = matches[0] if len(matches) == 1 else None
                            else:
                                item_name, label = stock_title(text, merchant_name, catalog)
                                scans[pass_index].append(label)
                                if not item_name:
                                    continue
                                seen_slots[slot_index] = item_name
                            if item_name not in item_keys or (page, slot_index) in handled_slots:
                                continue

                            key = item_keys[item_name]
                            item_vals = item_map[item_name]
                            if (key in handled_items or not isinstance(item_vals, (list, tuple))
                                    or not item_vals or item_vals[0] not in (True, 1)):
                                continue
                            quantity = int(item_vals[1]) if len(item_vals) > 1 else 1
                            buy_all = bool(item_vals[3]) if len(item_vals) > 3 else False
                            action = "Exchange" if exchange_phase else "Buy"
                            count_label = "MAX" if buy_all else quantity
                            self._merchant_detail(f"{merchant_name}: {action} {count_label} x {item_name} (slot {slot_index + 1}).")
                            purchase_amount_button = self.config["purchase_amount_button"]
                            purchase_button = self.config["purchase_button"]
                            max_key = "jester_exchange_set_to_max_button" if exchange_phase else "autobuy_set_to_max_button"
                            max_btn = self.config.get(max_key, [0, 0]) if buy_all else None
                            if max_btn and tuple(max_btn) != (0, 0) and (not rect or valid_client_point(max_btn, rect)):
                                if not click(max_btn):
                                    return False
                                if not wait(0.3):
                                    return False
                            else:
                                if buy_all:
                                    self.append_log(f"[Merchant] Set to Max button not calibrated! Falling back to typing {quantity}")
                                if not click(purchase_amount_button):
                                    return False
                                if not replace_field_text(device.send, self._safe_type_text, str(quantity),
                                                          lambda: not _cancelled() and self.is_roblox_focused()):
                                    return False
                                if not wait(0.23):
                                    return False

                            if _cancelled() or not self.is_roblox_focused():
                                return False
                            if not click(purchase_button):
                                return False
                            # A later focus loss cannot undo an already-sent purchase.
                            cooldowns[merchant_name] = time.time()
                            self._merchant_detail(f"{merchant_name}: {action.lower()} click sent for {item_name}.")
                            handled_items.add(key)
                            handled_slots.add((page, slot_index))
                            if not wait(3.67):
                                return False
                            if exchange_phase and len(handled_items) == len(item_keys):
                                return True

                    if not handled_items:
                        if exchange_phase:
                            self.append_log("[Jester Exchange] No selected material confirmed. Exchange remains due.")
                            return False
                        if seen_slots:
                            self.append_log(f"[Merchant] {merchant_name}: no selected item was submitted.")
                    return True

                # No selected items means detection only: capture the dialogue and leave.
                if not has_purchases and not exchange_items:
                    if not leave_dialogue(photograph=True):
                        return False
                    cooldowns[merchant_name] = time.time()
                    return True

                if has_purchases:
                    if not shop_calibrated(merchant_open_button):
                        self.append_log(f"[Merchant] {merchant_name}: shop calibration is incomplete; reporting dialogue instead.")
                        leave_dialogue(photograph=True)
                        return False
                    if not open_shop(merchant_open_button):
                        return False
                    self._merchant_detail(f"{merchant_name} shop requested. Checking stock.")
                    try:
                        if not _process_merchant_slots(shop_items, False):
                            return False
                    finally:
                        if detailed_log_enabled(self.config, "merchants"):
                            for number, readings in enumerate(scans, 1):
                                self.append_log(f"[Merchant] {merchant_name} pass {number}: {len(readings)}/{5 + max(0, merchant_extra_slot)} slots. "
                                                + " | ".join(readings))
                        if not seen_slots:
                            self.append_log(f"[Merchant] {merchant_name}: no catalog title confirmed. Check item OCR and shop calibration.")
                    if not close_owned_panel(merchant_close_button):
                        return False
                    shop_open = False
                    cooldowns[merchant_name] = time.time()

                if not exchange_items:
                    return True

                count, threshold = exchange_progress(self.config)
                self.config["jester_exchange_count"] = count
                self.save_config()
                if count < threshold:
                    self._merchant_detail(f"Jester: exchange due after {threshold} visits ({count}/{threshold}).")
                    if dialogue_open and not leave_dialogue(photograph=not has_purchases):
                        return False
                    cooldowns[merchant_name] = time.time()
                    return True
                if self._biome_action_pending():
                    return True
                exchange_button = self.config.get("jester_exchange_button", DEFAULT_CONFIG["jester_exchange_button"])
                if not visit_hwnd:
                    self.append_log("[Jester Exchange] Could not verify the original Player window.")
                    return False
                if not shop_calibrated(exchange_button):
                    self.append_log("[Jester Exchange] Exchange calibration is incomplete; exchange remains due.")
                    if dialogue_open:
                        leave_dialogue(photograph=not notified)
                    return False

                self._jester_exchange_running = exchanging = True
                if has_purchases:
                    self._merchant_detail("Jester: shop closed; waiting to reopen dialogue for Exchange.")
                    if not wait(3.0) or not open_dialogue(expected="Jester"):
                        self.append_log("[Jester Exchange] Could not confirm Jester again. Exchange remains due.")
                        return False
                # With Exchange alone selected, use the already-confirmed dialogue.

                if not open_shop(exchange_button):
                    self.append_log("[Jester Exchange] Exchange was not opened.")
                    return False
                self._merchant_detail("Jester: checking exchange materials.")
                scroll_amount = min(60, max(1, int(self.config.get("jester_exchange_scroll_amount", 6))))
                sent = _process_merchant_slots(exchange_items, True)
                if not close_owned_panel(merchant_close_button):
                    return False
                shop_open = False
                cooldowns[merchant_name] = time.time()
                if fishing_override:
                    self._fishing_panel_pending = self._fishing_panel_owner = None
                if not sent or _cancelled():
                    return False
                self.config["jester_exchange_count"] = 0
                self.save_config()
                self.append_log("[Jester Exchange] Submitted the recognized selection.")
                return True
            self.append_log("[Merchant] No merchant dialogue confirmed; skipping shop clicks.")
            return False

        except Exception as e:
            self.error_logging(e,
                               "Error in Merchant_Handler function \n (If it say valueError: not enough values to unpack (expect 3 got 2) then open both mari and jester setting and click save selection again!)")
            return False
        finally:
            # Failed or interrupted UI phases still report their confirmed merchant once, without a false photo.
            notify_arrival()
            self._jester_exchange_running = False
            # A cancelled visit still owns the panel it opened, but never a replacement window.
            if shop_open or dialogue_open:
                try:
                    if shop_open:
                        if close_owned_panel(merchant_close_button):shop_open = False
                    else:
                        leave_dialogue()
                except Exception:
                    pass
            if shop_open or dialogue_open or attempted_e:
                target = tuple(merchant_close_button if shop_open else merchant_leave_button)
                vars(host).setdefault("_unfinished_merchant_panels",{})[visit_hwnd] = (
                    "shop" if shop_open else ("dialogue" if dialogue_open else "attempted_e"),visit_session,cleanup_generation,
                    tuple(merchant_dialogue_box),target,tuple(merchant_name_ocr_pos))
                self._merchant_detail("Visit interrupted; any remaining panel belongs to this Player only.")
            self.on_auto_merchant_state = False

    def _ocr_first_slot_matches(self, expected, *, strict=False):
        if not strict and not self.config.get("enable_ocr_failsafe", False):
            return True
        from .item_labels import slot_matches_item

        try:
            region = tuple(map(int, self.config.get("first_item_slot_ocr_pos", DEFAULT_CONFIG["first_item_slot_ocr_pos"])[:4]))
            return len(region) == 4 and min(region[2:]) > 0 and slot_matches_item(expected, self.extract_text_winocr(region))
        except Exception:
            return False

    def _open_aura_storage(self, point, *, can_input):
        hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
        if not hwnd or not self._ensure_chat_closed_for_aura(hwnd=hwnd, can_input=can_input):
            return False
        return self.Global_MouseClick(*point, before_click=can_input, expected_hwnd=hwnd)

    def _ensure_chat_closed_for_aura(self, *, hwnd=None, can_input=None):
        """Check the chat on the same client that will open Aura Storage."""
        try:
            hwnd = hwnd or self._preferred_main_hwnd(self._find_roblox_hwnds())
            rect = get_client_rect_screen(hwnd) if hwnd else None

            def ready():
                return (bool(rect) and (can_input is None or can_input())
                        and self.is_roblox_focused()
                        and win32gui.GetForegroundWindow() == hwnd
                        and get_client_rect_screen(hwnd) == rect)

            if not ready():
                return False
            keys = ("chat_box_ocr_pos", "chat_tab_ocr_pos", "chat_hover_pos", "chat_close_button")
            box, tabs, hover, close = [tuple(map(int, self.config.get(k, DEFAULT_CONFIG[k]))) for k in keys]
            strip = (min(box[0], tabs[0]), tabs[1], tabs[0] + tabs[2] - min(box[0], tabs[0]), tabs[3])
            if (not valid_client_region(strip, rect) or not valid_client_point(hover, rect)
                    or not valid_client_point(close, rect)):
                self.append_log("[Aura Storage] Chat calibration is missing. Skipping inventory.")
                return False

            def tabs_open():
                for _ in range(2):
                    if not ready():
                        return None
                    text = self.extract_text_winocr(strip, failure=None)
                    if text is None or not ready():
                        return None
                    if fuzzy_match_any(text, ("here", "general", "friends", "server message"), threshold=0.8):
                        return True
                    time.sleep(0.18)
                return False if ready() else None

            autoit.mouse_move(*hover, speed=3)
            time.sleep(0.4)
            opened = tabs_open()
            if opened is True:
                if not ready() or not self.Global_MouseClick(*close, before_click=ready, expected_hwnd=hwnd):
                    return False
                time.sleep(0.45)
                opened = tabs_open()
            if opened is not False:
                self.append_log("[Aura Storage] Couldn't confirm chat was closed. Skipping inventory.")
                return False
            return ready()
        except Exception as exc:
            self.error_logging(exc, "Checking chat before Aura Storage")
            return False

    def close_chat_if_open(self, force=False):
        try:
            if not force and not self.config.get("auto_chat_close", False): return


            chat_hover = self.config.get("chat_hover_pos", DEFAULT_CONFIG["chat_hover_pos"])
            chat_ocr_region = self.config.get("chat_tab_ocr_pos", DEFAULT_CONFIG["chat_tab_ocr_pos"])
            chat_close = self.config.get("chat_close_button", DEFAULT_CONFIG["chat_close_button"])

            if not (chat_hover and chat_hover[0] and chat_close and chat_close[0]):
                self.append_log("[WinOcr] You haven't calibrated chat failsafe so auto close chat will not running (WARNING)")
                return

            for _ in range(3):
                self.activate_roblox_window()
                time.sleep(0.2)

            if not self._park_mouse_in_roblox():
                return
            time.sleep(0.85)
            autoit.mouse_move(chat_hover[0], chat_hover[1], speed=3)
            time.sleep(0.85)

            chat_detected = False
            for attempt in range(1, 4):
                tab_text = self.extract_text_winocr(tuple(chat_ocr_region)).lower()
                # No per-attempt logging: three OCR probes per check flooded
                # the log with identical lines.

                if fuzzy_match_any(tab_text, ["general", "server message", "here"], threshold=0.75):
                    chat_detected = True
                    break

                if attempt < 3:
                    time.sleep(0.45)

            if chat_detected:
                self.append_log("[WinOcr] Chat is open! Closing it...")
                autoit.mouse_click("left", chat_close[0], chat_close[1], 1, speed=3)
                time.sleep(0.45)
            else:
                self.append_log("[WinOcr] Chat already closed! Skipping...")

        except Exception as e:
            self.error_logging(e, "close_chat_if_open error")


    def _park_mouse_in_roblox(self) -> bool:
        from .coordinates import get_client_rect_screen

        hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
        if not self._roblox_input_ready(hwnd):
            return False
        rect = get_client_rect_screen(hwnd)
        if not rect:
            return False
        x, y, width, height = rect
        autoit.mouse_move(x + width // 2, y + height // 2, speed=3)
        return True

    def _arm_rejoin_camera(self):
        if sys.platform != "win32" or not self.config.get("zoom_out_on_reconnect", True):
            return
        with getattr(self, "lock", threading.Lock()):
            current = (getattr(self, "_detection_gen", None), getattr(self, "_reconnect_generation", 0))
            if self.detection_running and current != getattr(self, "_rejoin_camera_ticket", None):
                self._rejoin_camera_ticket = current

    def _adjust_camera_after_rejoin(self):
        """One wheel command, before the reconnect gate opens."""
        from .windows_process import process_session

        guard = getattr(self, "lock", threading.Lock())
        with guard:
            ticket = getattr(self, "_rejoin_camera_ticket", None)
            if ticket is None or getattr(self, "_camera_adjusting", None) is not None:
                return False
            self._camera_adjusting = ticket

        account = self._reconnect_account_key()
        bound = getattr(self, "_reconnect_bound_player", None)
        since = bound[0] if bound else getattr(self, "_reconnect_launcher_started_at", None)
        selected = None
        original = None
        reason = "cancelled"
        sent = False

        def cancelled():
            if (not self.detection_running or not self.reconnecting_state
                    or getattr(self, "_rejoin_camera_ticket", None) is not ticket
                    or ticket != (getattr(self, "_detection_gen", None), getattr(self, "_reconnect_generation", 0))
                    or self._reconnect_account_key() != account):
                return "run or account changed"
            if self.config.get("zoom_out_on_reconnect", True) is not True:
                return "disabled"
            return ""

        def entry():
            if not self.reconnect_logs_state(since):
                return None
            scan = getattr(self, "_client_state_scan", None) or {}
            return (scan["path"], scan.get("identity")) if scan.get("path") else None

        def busy():
            # A queued biome is waiting for this same gate. Only active input competes.
            scheduler = getattr(self, "_action_scheduler", None)
            return (getattr(self, "_fishing_busy", False)
                    or self._macro_busy_reason(exclude="reconnecting", include_scheduler=False)
                    or (scheduler and scheduler._action_active.is_set()))

        def window_identity():
            windows = self._find_roblox_hwnds()
            hwnd = self._preferred_main_hwnd(windows)
            if not hwnd or hwnd not in windows or (not account[0] and len(windows) != 1):
                return None
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            return hwnd, pid, psutil.Process(pid).create_time()

        def attempt():
            nonlocal selected, reason
            if busy():
                reason = "another action still owns input"
                return True
            identity = window_identity()
            if not identity:
                reason = "main Player window unavailable or ambiguous"
                return True
            hwnd, pid, born = identity
            proc = psutil.Process(pid)
            session = process_session()
            user = str(psutil.Process().username() or "").casefold()
            if (not session or process_session(pid) != session or not user or proc.username().casefold() != user
                    or not is_roblox_process({"name": proc.name(), "exe": proc.exe()})):
                reason = "Player or Windows session not verified"
                return False
            if (selected and selected != identity) or (bound and bound[1:3] != (pid, born)):
                reason = "Player changed"
                return False
            selected = identity
            if not self._roblox_input_ready(hwnd):
                reason = "main window not focused or not ready"
                return True
            rect = get_client_rect_screen(hwnd)
            if not rect:
                reason = "Player client area unavailable"
                return True
            x, y, w, h = rect
            point = (x + w // 2, y + h // 2)
            if win32gui.WindowFromPoint(point) != hwnd:
                reason = "main Player window obscured"
                return True
            lock = getattr(getattr(self, "_action_scheduler", None), "_action_lock", None)
            if lock and not lock.acquire(blocking=False):
                reason = "input still busy"
                return True
            try:
                current = self._find_roblox_hwnds()
                if (cancelled() or entry() != original or self._preferred_main_hwnd(current) != hwnd
                        or hwnd not in current or (not account[0] and len(current) != 1)
                        or win32process.GetWindowThreadProcessId(hwnd)[1] != pid
                        or psutil.Process(pid).create_time() != born or process_session(pid) != session):
                    reason = "game session or Player changed"
                    return False
                with guard:
                    if cancelled() or busy() or time.monotonic() >= deadline or not self._roblox_input_ready(hwnd):
                        reason = "game or window no longer ready"
                        return False
                    if win32api.GetCursorPos() != point:
                        autoit.mouse_move(*point, speed=3)
                    if (cancelled() or entry() != original or window_identity() != selected or win32api.GetCursorPos() != point
                            or win32gui.WindowFromPoint(point) != hwnd or not self._roblox_input_ready(hwnd)
                            or get_client_rect_screen(hwnd) != rect):
                        reason = "window or cursor changed before zoom"
                        return False
                    autoit.mouse_wheel("down", 3)
                    return None
            finally:
                if lock:
                    lock.release()

        try:
            reason = cancelled()
            if reason:
                return False
            # Hold the last confirmed log binding across a transient window lookup failure.
            scan = getattr(self, "_client_state_scan", None) or {}
            if scan.get("state") == "in_game" and scan.get("path"):
                original = (scan["path"], scan.get("identity"))
            try:
                selected = window_identity()
            except (OSError, psutil.Error):
                pass
            # Keep the first frames free for resource loading. Never wait for autofocus.
            deadline = time.monotonic() + 4.0
            for ticks in (12, 6, 6, 6):
                for _ in range(ticks):
                    reason = cancelled()
                    if reason:
                        return False
                    time.sleep(0.05)
                reason = cancelled()
                if reason:
                    return False
                if time.monotonic() >= deadline:
                    reason = "Player readiness deadline reached"
                    break
                current = entry()
                if not current:
                    reason = "game entry or log ownership no longer confirmed"
                    if (getattr(self, "_client_state_scan", None) or {}).get("state") == "menu":
                        break
                    continue
                if original and current != original:
                    reason = "game session changed during loading"
                    break
                original = current
                try:
                    retry = attempt()
                except (OSError, psutil.Error):
                    reason = "Player window or process not ready"
                    continue
                if retry is None:
                    sent = True
                    break
                if not retry:
                    break
            return sent
        except Exception:
            reason = "could not verify the Player or send input"
            return False
        finally:
            with guard:
                if getattr(self, "_rejoin_camera_ticket", None) is ticket:
                    self._rejoin_camera_ticket = None
                if getattr(self, "_camera_adjusting", None) is ticket:
                    self._camera_adjusting = None
            self.append_log("[Camera] Zoom-out wheel command sent." if sent else f"[Camera] Zoom-out skipped: {reason}.")

    def _apply_min_graphics_after_reconnect(self):
        from .roblox_graphics import REFERENCE_REGIONS, recognize_words, set_minimum_graphics

        try:
            if not self.is_in_game_now(force=True):
                return
            hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
            rect = get_client_rect_screen(hwnd)
            if not hwnd or not rect:
                return
            region = self.config.get("roblox_graphics_ocr_region")
            if list(region or ()) == [0, 0, 0, 0] or not region:
                region = REFERENCE_REGIONS.get(tuple(rect))
            elif list(self.config.get("_calibration_reference_rect") or ()) != list(rect):
                region = None
            if not valid_client_region(region, rect, minimum=(780, 650)):
                self.append_log("[Graphics] Skipped: match the Roblox viewport or calibrate the Settings panel.")
                return
            left, top, _, _ = map(int, region)
            deadline = time.monotonic() + 32

            def active():
                return (self.detection_running and self.config.get("min_graphics_on_reconnect") is True
                        and win32gui.GetForegroundWindow() == hwnd
                        and get_client_rect_screen(hwnd) == rect)

            def view():
                image = screenshot_region(region)
                return image, recognize_words(image, winocr, asyncio)

            def click(x, y):
                if not active() or time.monotonic() > deadline:
                    return False
                target = left + x, top + y
                if not valid_client_point(target, rect):
                    return False
                autoit.mouse_move(*target, speed=3)
                time.sleep(0.06)
                if not active() or tuple(autoit.mouse_get_pos()) != target:
                    return False
                autoit.mouse_click("left", *target, speed=3)
                # In-game cursor effects can cover the text WinOCR must read.
                if active():
                    autoit.mouse_move(left + 220, top + 8, speed=3)
                return True

            def scroll(direction, x, y):
                if not active() or time.monotonic() > deadline:
                    return False
                autoit.mouse_move(left + x, top + y, speed=3)
                time.sleep(0.06)
                if not active():
                    return False
                autoit.mouse_wheel(direction, 1)
                return True

            def toggle_menu():
                if not active():
                    return False
                autoit.send("{ESC}")
                return True

            def pause():
                time.sleep(0.46)
                return active() and time.monotonic() < deadline

            outcome = set_minimum_graphics(view=view, click=click, scroll=scroll,
                                           toggle_menu=toggle_menu, pause=pause, active=active)
            self.append_log(f"[Graphics] Reconnect: {outcome}.")
        except Exception as error:
            self.error_logging(error, "Minimum Roblox graphics after reconnect")

    def _auto_fullscreen_enabled(self) -> bool:
        return bool(self.config.get("auto_roblox_fullscreen", True)) and not self.config.get("enable_idle_mode", False)

    def _ensure_roblox_window_ready(self):
        return self.ensure_roblox_window_state(reason="reconnect")

    def ensure_roblox_window_state(self, reason: str = "") -> bool:
        window_lock = self.__dict__.setdefault("_roblox_window_lock", threading.RLock())
        with window_lock:
            try:
                hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
                if not hwnd:
                    return False
                if win32gui.IsIconic(hwnd) and not self.config.get("enable_idle_mode", False):
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                    time.sleep(0.3)
                if win32gui.GetForegroundWindow() != hwnd:
                    self._focus_window_hwnd(hwnd, max_attempts=5, sleep_between=0.1)
                if reason == "reconnect" and not self.config.get("enable_idle_mode", False):
                    # Always read the current geometry: Windows can reuse an HWND.
                    self._roblox_window_mode_request = None
                    self._roblox_window_mode_retry = None
                    if not self._confirm_reconnect_window_mode(hwnd):
                        return False
                elif win32gui.GetForegroundWindow() != hwnd:
                    return False
                else:
                    self._apply_roblox_window_mode(hwnd)
                return self._roblox_input_ready(hwnd)
            except Exception as error:
                self.error_logging(error, f"Roblox window validation failed: {reason or 'foreground'}")
                return False

    def _confirm_reconnect_window_mode(self, hwnd) -> bool:
        mode = "fullscreen" if self._auto_fullscreen_enabled() else "windowed"
        # Let the normal, rate-limited F11/Maximize retry run before using
        # coordinates. A resize can take several frames on a busy client.
        for check in range(19):
            if (not self.detection_running or self.config.get("enable_idle_mode", False)
                    or self._auto_fullscreen_enabled() != (mode == "fullscreen")):
                return False
            if win32gui.GetForegroundWindow() != hwnd:
                if not self._roblox_mode_matches(hwnd, mode):
                    self._park_reconnect_for_window_mode(mode)
                return False
            if (self._roblox_mode_matches(hwnd, mode)
                    and win32gui.GetForegroundWindow() == hwnd):
                self._roblox_window_mode_request = (hwnd, mode)
                self._roblox_window_mode_retry = None
                return True
            if check < 18:
                self._apply_roblox_window_mode(hwnd)
                time.sleep(0.25)
        self._park_reconnect_for_window_mode(mode)
        return False

    def _mode_reconnect_is_parked(self) -> bool:
        return bool(getattr(self, "_reconnect_window_parked", False)
                    and self.config.get("enable_idle_mode", False))

    def _park_reconnect_for_window_mode(self, mode):
        if not self.detection_running or self._mode_reconnect_is_parked():
            return
        self.config["enable_idle_mode"] = True
        self._reconnect_window_parked = True
        self._rejoin_camera_ticket = None
        self._offline_watch_retry = False
        self._fishing_rejoin_requested = False
        self._pending_fishing_failsafe_rejoin = False
        self._remote_rejoin_requested = False
        self._scheduled_rejoin_requested = False
        self._join_pending = False
        self.reconnecting_state = False
        requested = "Fullscreen" if mode == "fullscreen" else "maximized Windowed"
        reason = f"Roblox did not switch to {requested}. EndSol entered Idle Mode and left Roblox open."
        self.append_log(f"[Reconnect] {reason}")
        try:
            idle_var = getattr(self, "macro_idle_mode_var", None)
            if idle_var is not None:
                idle_var.set(True)
        except Exception as error:
            self.error_logging(error, "Sync Idle Mode after reconnect")
        try:
            from .config import save_config as save_idle_config
            save_idle_config({"enable_idle_mode": True})
        except Exception as error:
            self.error_logging(error, "Save Idle Mode after reconnect")
        self.set_title_threadsafe(f"EndSol Macro {current_ver} (Idle Mode)")
        self.send_webhook_status_async(reason, color=0xffaa00)
        on_update = getattr(self, "on_stats_update", None)
        if callable(on_update):
            on_update()

    def _roblox_mode_matches(self, hwnd, mode):
        if mode == "fullscreen":
            return self._roblox_monitor_filled(hwnd)
        return (self._roblox_has_caption(hwnd)
                and win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_SHOWMAXIMIZED)

    def _roblox_input_ready(self, hwnd) -> bool:
        return bool(hwnd and win32gui.GetForegroundWindow() == hwnd and self._window_geometry_ready(hwnd))

    def _apply_roblox_window_mode(self, hwnd):
        if self.config.get("enable_idle_mode", False):
            return
        mode = "fullscreen" if self._auto_fullscreen_enabled() else "windowed"
        request = hwnd, mode
        if request == getattr(self, "_roblox_window_mode_request", None):
            return
        completed = getattr(self, "_roblox_window_mode_request", None)
        if completed is not None and completed != request:
            self._roblox_window_mode_request = None
        retry = getattr(self, "_roblox_window_mode_retry", None)
        attempts = 0
        if retry and retry[0] == request:
            attempts = retry[1]
            if attempts >= 2 or time.monotonic() < retry[2]:
                return
        self._match_roblox_fullscreen(hwnd, mode)
        if (mode == "windowed" and not self._auto_fullscreen_enabled()
                and not self.config.get("enable_idle_mode", False) and win32gui.GetForegroundWindow() == hwnd
                and self._roblox_has_caption(hwnd) and win32gui.GetWindowPlacement(hwnd)[1] != win32con.SW_SHOWMAXIMIZED):
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        confirmed = win32gui.GetForegroundWindow() == hwnd and self._roblox_mode_matches(hwnd, mode)
        if confirmed:
            self._roblox_window_mode_request = request
            self._roblox_window_mode_retry = None
        else:
            # One deferred retry for a missed F11 or a delayed resize, never
            # oscillate the user's window on every scheduled action.
            self._roblox_window_mode_retry = (request, attempts + 1, time.monotonic() + 2.0)

    def _match_roblox_fullscreen(self, hwnd, mode):
        if mode == "fullscreen":
            # A caption is positive evidence of Windowed. An indeterminate
            # or transitioning window can already be in fullscreen.
            needs_toggle = self._roblox_has_caption(hwnd)
        else:
            needs_toggle = self._roblox_monitor_filled(hwnd)
        if (not needs_toggle or win32gui.IsIconic(hwnd) or win32gui.GetForegroundWindow() != hwnd
                or self.config.get("enable_idle_mode", False)
                or self._auto_fullscreen_enabled() != (mode == "fullscreen")):
            return
        keyboard.press_and_release("f11")
        for _ in range(10):
            if win32gui.GetForegroundWindow() != hwnd:
                return
            if (self._roblox_monitor_filled(hwnd) if mode == "fullscreen" else self._roblox_has_caption(hwnd)):
                self.append_log(f"[Roblox] Switched to {mode} via F11.")
                return
            time.sleep(0.15)
        self.append_log(f"[Roblox] Could not confirm {mode} after F11.")

    def _window_geometry_ready(self, hwnd) -> bool:
        from .coordinates import get_client_rect_screen

        rect = get_client_rect_screen(hwnd)
        return bool(rect and rect[2] > 1 and rect[3] > 1)

    def _mi_window_mode(self) -> bool:
        """True when the Multiple-Instances preference is on."""
        try:
            return bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False))
        except Exception:
            return False

    def _preferred_main_hwnd(self, hwnds):
        """Pick the window all main-window automation should target.

        In multi-instance mode that is the MAIN window resolved by account
        identity. A secondary window can belong to another account, so it is
        never a fallback target: when the main window cannot be resolved the
        result is None and callers skip the action. Without multiple
        instances it stays the first Roblox window (legacy behavior).
        """
        if not hwnds:
            return None
        if self._mi_window_mode():
            try:
                from . import multi_instance
                main_hwnd = multi_instance.get_main_hwnd()
                if main_hwnd in hwnds and main_hwnd and win32gui.IsWindow(main_hwnd):
                    return int(main_hwnd)
                return None
            except Exception:
                return None
        return hwnds[0]

    def activate_roblox_window(self) -> bool:
        return self.ensure_roblox_window_state(reason="action")

    def _roblox_has_caption(self, hwnd):
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
        return style & win32con.WS_CAPTION == win32con.WS_CAPTION

    def _roblox_monitor_filled(self, window_handle):
        try:
            if self._roblox_has_caption(window_handle):
                return False
            monitor = win32api.MonitorFromWindow(window_handle, 2)
            monitor_rect = win32api.GetMonitorInfo(monitor)["Monitor"]
            rect = get_client_rect_screen(window_handle)
            if not rect:
                return False
            left, top, width, height = rect
            return (
                abs(left - monitor_rect[0]) <= 3
                and abs(top - monitor_rect[1]) <= 3
                and abs(left + width - monitor_rect[2]) <= 3
                and abs(top + height - monitor_rect[3]) <= 3
            )
        except Exception:
            return False

    def _find_roblox_hwnds(self):
        """Visible, enabled Roblox client windows (window-first shared scan).

        Only the few unique window PIDs are classified — never a whole-table
        exe/username sweep, which made the app lag (). Windows of
        Roblox processes running under a DIFFERENT Windows user are skipped
        (same rule as before)."""
        try:
            from .base_support import roblox_top_windows
            wins = roblox_top_windows()
        except Exception:
            return []
        try:
            current_user_norm = str(psutil.Process().username() or "").strip().lower()
        except Exception:
            current_user_norm = ""
        user_by_pid: dict[int, str] = {}
        hwnds = []
        for w in wins:
            pid = int(w["pid"])
            if not in_runtime_session(pid):
                continue
            if current_user_norm:
                if pid not in user_by_pid:
                    try:
                        user_by_pid[pid] = str(psutil.Process(pid).username() or "").strip().lower()
                    except Exception:
                        user_by_pid[pid] = ""
                if user_by_pid[pid] and user_by_pid[pid] != current_user_norm:
                    continue
            hwnds.append(int(w["hwnd"]))
        return hwnds

    def _focus_window_hwnd(self, hwnd, max_attempts=20, sleep_between=0.25):
        attempt = 0
        while self.detection_running and attempt < max_attempts:
            attempt += 1
            try:
                if win32gui.IsIconic(hwnd):
                    try:
                        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                    except Exception:
                        pass
                fg = win32gui.GetForegroundWindow()
                if fg == hwnd:
                    return True
                try:
                    win32gui.SetForegroundWindow(hwnd)
                except Exception:
                    try:
                        fg_hwnd = win32gui.GetForegroundWindow()
                        foreground_tid = win32process.GetWindowThreadProcessId(fg_hwnd)[0]
                        target_tid = win32process.GetWindowThreadProcessId(hwnd)[0]
                        current_tid = ctypes.windll.kernel32.GetCurrentThreadId()
                        try:
                            ctypes.windll.user32.AttachThreadInput(current_tid, foreground_tid, True)
                            ctypes.windll.user32.AttachThreadInput(current_tid, target_tid, True)
                        except Exception:
                            pass
                        try:
                            win32gui.SetForegroundWindow(hwnd)
                        except Exception:
                            pass
                        try:
                            ctypes.windll.user32.AttachThreadInput(current_tid, foreground_tid, False)
                            ctypes.windll.user32.AttachThreadInput(current_tid, target_tid, False)
                        except Exception:
                            pass
                    except Exception:
                        pass
                time.sleep(sleep_between)
                if win32gui.GetForegroundWindow() == hwnd:
                    return True
                try:
                    title = win32gui.GetWindowText(hwnd)
                    if title:
                        try:
                            autoit.win_activate(title)
                        except Exception:
                            pass
                except Exception:
                    pass
                time.sleep(sleep_between)
                if win32gui.GetForegroundWindow() == hwnd:
                    return True
                alt_is_down = False
                try:
                    pyautogui.keyDown('alt')
                    alt_is_down = True
                    pyautogui.press('tab')
                except Exception:
                    pass
                finally:
                    if alt_is_down:
                        try:
                            pyautogui.keyUp('alt')
                        except Exception:
                            pass
                time.sleep(sleep_between)
                if win32gui.GetForegroundWindow() == hwnd:
                    return True
            except Exception:
                pass
        return win32gui.GetForegroundWindow() == hwnd

    def perform_anti_afk_action(self):
        if not self.is_fishing_mode_enabled():
            self._action_scheduler.run_unqueued(self._run_main_anti_afk)

    def _run_main_anti_afk(self):
        """Gate + serialize the MAIN-window Anti-AFK.

        - In multi-instance mode the main window is skipped while its own
          cycle is busy (fishing bite, SC/BR, merchant...) - the main window
          must never lose focus mid-action; the round is simply skipped.
        - The whole focus/jump/restore sequence holds the global
          multi_instance jump lock, so the main Anti-AFK and the secondary
          Anti-AFK loop can never fight over focus (this used to leave the
          focus on a random Roblox window instead of the user's window).
        """
        # The window is live while the client loads and on the menu, but a
        # jump there is wasted input. This also covers the one-shot "Anti-AFK
        # Initial" thread, which runs before the loop's own gate.
        if not self._game_ready_for_actions():
            return
        multi = None
        multi_locked = False
        try:
            from . import multi_instance as multi
        except Exception:
            multi = None
        if multi is not None:
            try:
                if multi.is_enabled():
                    if multi.main_busy(self):
                        try:
                            self.append_log("[Anti-AFK] Main cycle busy (multi-instance) - skipping this round.")
                        except Exception:
                            pass
                        return
                    multi.jump_lock().acquire()
                    multi_locked = True
            except Exception:
                multi_locked = False
        try:
            self._perform_anti_afk_action_impl()
        finally:
            if multi_locked:
                try:
                    multi.jump_lock().release()
                except Exception:
                    pass

    def _perform_anti_afk_action_impl(self):
        try:
            if not getattr(self, "anti_afk_var", None) or not self.anti_afk_var.get():
                return

            deadline = time.monotonic() + 15.0

            def ready():
                return (self.detection_running and not getattr(self, "reconnecting_state", False)
                        and time.monotonic() < deadline)

            while ready():
                if not getattr(self, "anti_afk_var", None) or not self.anti_afk_var.get():
                    return

                if not self.check_roblox_procs():
                    time.sleep(1.0)
                    continue

                target = None
                while ready() and not target:
                    roblox_hwnds = self._find_roblox_hwnds()
                    if not roblox_hwnds:
                        for t in gw.getAllTitles():
                            if "Roblox" in (t or ""):
                                wins = gw.getWindowsWithTitle(t)
                                if wins:
                                    try:
                                        if hasattr(wins[0], '_hWnd'):
                                            roblox_hwnds.append(wins[0]._hWnd)
                                        else:
                                            h = win32gui.FindWindow(None, t)
                                            if h:
                                                roblox_hwnds.append(h)
                                    except Exception:
                                        pass
                    if roblox_hwnds:
                        # Multi-instance mode: the main Anti-AFK always jumps
                        # the MAIN window, never a secondary one (secondary
                        # windows are handled by the multi-instance loop).
                        target = self._preferred_main_hwnd(roblox_hwnds)
                        break
                    time.sleep(1.0)

                if not ready() or not target:
                    return

                try:
                    hwnd_before = win32gui.GetForegroundWindow()
                except Exception:
                    hwnd_before = None
                try:
                    title_before = win32gui.GetWindowText(hwnd_before) if hwnd_before else ""
                except Exception:
                    title_before = ""

                was_roblox_focused = bool(hwnd_before and hwnd_before in roblox_hwnds)
                if not was_roblox_focused and hwnd_before:
                    try:
                        current_title = win32gui.GetWindowText(hwnd_before)
                        if "Roblox" in (current_title or ""):
                            was_roblox_focused = True
                    except Exception:
                        pass

                if self._idle_anti_afk_waits_for_user(target):
                    if not getattr(self, "_idle_anti_afk_deferred", False):
                        self.append_log("[Anti-AFK] Deferred while you are using another window.")
                    self._idle_anti_afk_deferred = True
                    return
                self._idle_anti_afk_deferred = False

                focused = False
                while ready() and not focused:
                    focused = self._focus_window_hwnd(target, max_attempts=4, sleep_between=0.35)
                    if focused:
                        break
                    refreshed_hwnds = self._find_roblox_hwnds()
                    if refreshed_hwnds:
                        target = self._preferred_main_hwnd(refreshed_hwnds)
                    if not target:
                        # Main window unresolved (multi-instance): never jump
                        # a secondary window, retry on the next round.
                        break
                    time.sleep(0.35)

                if not ready():
                    return
                if not focused:
                    continue

                jumps_done = 0
                while ready() and jumps_done < 1:
                    if not target:
                        break
                    if win32gui.GetForegroundWindow() != target:
                        if self.config.get("enable_idle_mode") and self.config.get("idle_anti_afk_respect_input"):
                            return
                        focused = False
                        while ready() and not focused:
                            focused = self._focus_window_hwnd(target, max_attempts=4, sleep_between=0.35)
                            if focused:
                                break
                            refreshed_hwnds = self._find_roblox_hwnds()
                            if refreshed_hwnds:
                                target = self._preferred_main_hwnd(refreshed_hwnds)
                            if not target:
                                break
                            time.sleep(0.35)
                        if not ready():
                            return
                        if not focused:
                            continue

                    if not self._roblox_input_ready(target):
                        if hwnd_before and not was_roblox_focused and win32gui.IsWindow(hwnd_before):
                            win32gui.SetForegroundWindow(hwnd_before)
                        return
                    jump_success = False
                    try:
                        # Hold the key ~0.15 s instead of an instant tap: an
                        # instant press can be missed on low-FPS (<=30) clients.
                        # SCAN-CODE SendInput (KEYEVENTF_SCANCODE): Roblox can
                        # drop VK-only pyautogui presses entirely.
                        from .multi_instance import _send_space_scancode as _space_sc
                        _sc_ok = _space_sc(0.15)
                        jump_success = True
                        if not _sc_ok:
                            # scancode path fell back to pyautogui internally;
                            # try autoit (scan-code based) for a real press.
                            try:
                                autoit.send("{SPACE}")
                            except Exception:
                                pass
                    except Exception:
                        try:
                            pyautogui.keyDown("space")
                            time.sleep(0.15)
                            pyautogui.keyUp("space")
                            jump_success = True
                        except Exception:
                            pass

                    if not jump_success:
                        try:
                            autoit.send("{SPACE}")
                            jump_success = True
                        except Exception:
                            pass

                    if jump_success:
                        jumps_done += 1
                        time.sleep(0.28)
                    else:
                        time.sleep(0.2)

                if jumps_done == 1:
                    if was_roblox_focused:
                        return

                    if not hwnd_before:
                        return

                    # Return focus to previous window, but less aggressively
                    try:
                        if win32gui.IsWindow(hwnd_before) and (
                                not self.config.get("idle_anti_afk_respect_input") or win32gui.GetForegroundWindow() == target):
                            win32gui.SetForegroundWindow(hwnd_before)
                    except Exception:
                        pass
                    return
        except Exception as e:
            try:
                self.error_logging(e, "Error in anti-afk")
            except Exception:
                pass

    def _idle_anti_afk_waits_for_user(self, target):
        if not (os.name == "nt" and self.config.get("enable_idle_mode") and self.config.get("idle_anti_afk_respect_input")):
            return False
        if win32gui.GetForegroundWindow() == target:
            return False
        idle = self._system_idle_seconds()
        return idle is None or idle < 2.0

    def anti_afk_loop(self):
        while self.detection_running:
            try:
                interval_min = float(self.anti_afk_interval_var.get())
            except Exception:
                interval_min = 5.0
            
            interval_min = max(1.0, min(20.0, interval_min))
            deferred = (getattr(self, "_idle_anti_afk_deferred", False)
                        and self.config.get("enable_idle_mode") and self.config.get("idle_anti_afk_respect_input"))
            interval_sec = 20.0 if deferred else interval_min * 60.0
            
            time.sleep(interval_sec)
            
            if not self.detection_running:
                break
            try:
                if self.is_fishing_mode_enabled():
                    continue
                if (getattr(self, "_eden_running", False) or getattr(self, "_potion_thread_active", False)
                        or getattr(self, "_jake_crafting", False)):
                    continue
                # Never jump mid-action: these features click inside the main
                # window and a Space press would break them. Each of them
                # generates its own input, so the game never goes idle anyway.
                if (getattr(self, "_obby_running", False) or getattr(self, "_br_sc_running", False)
                        or getattr(self, "_mm_session_active", False) or getattr(self, "auto_pop_state", False)
                        or getattr(self, "reconnecting_state", False)):
                    continue
                self.perform_anti_afk_action()
            except Exception as e:
                try:
                    self.error_logging(e, "Error in anti_afk_loop")
                except Exception:
                    pass

    def autoit_hold_left_click(self, posX, posY, holdTime=1):
        for _ in range(5):
            autoit.mouse_click("left", posX, posY, 2, speed=2)
            time.sleep(0.1)

    def _get_auto_pop_biome_entry(self, biome_name):
        try:
            all_biomes = self.config.get("auto_pop_biomes", {})
            if not isinstance(all_biomes, dict):
                return {"enabled": False, "buffs": {}}
            entry = all_biomes.get(biome_name, {})
            if not isinstance(entry, dict):
                return {"enabled": False, "buffs": {}}
            buffs = entry.get("buffs", {})
            if not isinstance(buffs, dict):
                buffs = {}
            return {
                "enabled": bool(entry.get("enabled", False)),
                "buffs": buffs,
                "order": entry.get("order", []) if isinstance(entry.get("order", []), list) else [],
            }
        except Exception:
            return {"enabled": False, "buffs": {}}

    def _build_auto_pop_buffs_to_use(self, buff_config, manual_order=None):
        buffs_to_use = []
        priority_order = [
            "Xyz Potion",
            "Transcendent Potion",
            "Warp Potion",
            "Rune of Everything",
            "Heavenly Potion",
            "Godlike Potion",
            "Potion of bound",
            "Oblivion Potion",
        ]

        if not isinstance(buff_config, dict):
            return buffs_to_use

        def _read_buff_state(raw_value):
            try:
                if isinstance(raw_value, (list, tuple)) and len(raw_value) >= 2:
                    return bool(raw_value[0]), max(1, int(raw_value[1]))
            except Exception:
                pass
            return False, 1

        # A biome can provide an explicit first-to-last order. Every enabled
        # item is still appended exactly once, including newly added custom items.
        candidate_order = []
        if isinstance(manual_order, list):
            candidate_order.extend(name for name in manual_order if isinstance(name, str))
        candidate_order.extend(priority_order)
        candidate_order.extend(name for name in buff_config if isinstance(name, str))

        seen = set()
        for buff_name in candidate_order:
            if buff_name in seen or buff_name not in buff_config:
                continue
            seen.add(buff_name)
            enabled, amount = _read_buff_state(buff_config.get(buff_name))
            if enabled:
                buffs_to_use.append((buff_name, amount))

        return buffs_to_use

    def auto_pop_buffs_for_current_biome(self, target_biome=None):
        target_biome = target_biome or self.current_biome
        self._action_scheduler.set_biome_action(
            lambda: self._auto_pop_buffs_for_current_biome_impl(target_biome=target_biome)
        )

    def _auto_pop_buffs_for_current_biome_impl(self, target_biome=None):
        self.auto_pop_state = True
        if target_biome is None:
            target_biome = self.current_biome
        try:
            if not target_biome or target_biome == "NORMAL" or target_biome != self.current_biome:
                return
            if self.config.get("enable_idle_mode", False): return
            # Buffs are applied through the inventory UI - only inside a live
            # game session.
            if not self._game_ready_for_actions(): return

            biome_entry = self._get_auto_pop_biome_entry(target_biome)
            if not biome_entry.get("enabled", False): return

            buffs_to_use = self._build_auto_pop_buffs_to_use(
                biome_entry.get("buffs", {}),
                biome_entry.get("order", []),
            )
            if not buffs_to_use: return

            warp_enabled = any(buff in ("Warp Potion", "Transcendent Potion") for buff, _ in buffs_to_use)

            self.activate_roblox_window()
            time.sleep(0.12)

            for buff, amount in buffs_to_use:
                if not self.detection_running or self.reconnecting_state: return
                if self.current_biome != target_biome:
                    self.append_log(f"[Auto Pop] Biome changed to {self.current_biome}, stopping auto pop...")
                    threading.Thread(target=self.send_webhook_status,
                                     args=(f"Biome changed to {self.current_biome}, stopping auto pop...",),
                                     kwargs={"color": 0x34ebab}, daemon=True).start()
                    return

                self.append_log(f"[Auto Pop] Preparing {buff} x{amount} in {target_biome}")

                additional_wait_time = 0
                if buff == "Oblivion Potion":
                    additional_wait_time = 0.85 * amount
                    if warp_enabled:
                        additional_wait_time *= 0.12

                def allowed():
                    return (self.detection_running and not self.reconnecting_state
                            and not self.config.get("enable_idle_mode", False)
                            and self.current_biome == target_biome and self._game_ready_for_actions())

                lock = self.__dict__.setdefault("_inventory_item_lock", threading.Lock())
                if not lock.acquire(blocking=False):
                    return
                try:
                    submitted = self._use_inventory_item_locked(
                        buff, allowed=allowed, replace=replace_field_text,
                        fishing=self._owns_fishing_callback(), quantity=amount)
                finally:
                    lock.release()
                if not submitted:
                    if not allowed():
                        return
                    continue
                self.append_log(f"[Auto Pop] Sent Use for {buff} x{amount} in {target_biome}")
                threading.Thread(target=self.send_webhook_status,
                                 args=(f"Sent Use for x{amount} {buff} in {target_biome}",),
                                 kwargs={"color": 0x34ebab}, daemon=True).start()

                if additional_wait_time > 0:
                    time.sleep(additional_wait_time)

        except Exception as e:
            self.error_logging(e, "Error in auto_pop_buffs_for_current_biome function")
        finally:
            self.auto_pop_state = False

    def auto_pop_buffs(self):
        self.auto_pop_buffs_for_current_biome()

    def auto_pop_buffs_individual(self):
        self.auto_pop_buffs_for_current_biome()
