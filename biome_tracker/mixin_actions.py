from .base_support import *
import numpy as np
from PIL import Image
import io

class ActionsMixin:
    def initialize_paths_and_files(self):
        try:
            paths_folder = os.path.join(os.getcwd(), "paths")
            os.makedirs(paths_folder, exist_ok=True)

            try:
                from biome_tracker.config import get_base_path
                import shutil
                source_paths = os.path.join(str(get_base_path()), "paths")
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

    def _safe_type_text(self, text):
        text = str(text)
        if not self.config.get("azerty_mode", False):
            autoit.send(text)
            return
        try:
            import win32clipboard
            win32clipboard.OpenClipboard()
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
            win32clipboard.CloseClipboard()
            autoit.send("^v")
        except Exception:
            autoit.send(text)

    def extract_text_winocr(self, region):
        try:
            x, y, width, height = region
            screenshot = pyautogui.screenshot(region=(x, y, width, height))
            pil_image = screenshot.convert("RGB")

            ocr_lock = getattr(self, "_easyocr_lock", None)
            if ocr_lock is None:
                ocr_lock = threading.Lock()
                self._easyocr_lock = ocr_lock

            buf = io.BytesIO()
            pil_image.save(buf, format="PNG")

            with ocr_lock:
                try:
                    w, h = pil_image.size
                    image_ocr = pil_image.resize((w * 3, h * 3), Image.BICUBIC)
                    loop = asyncio.new_event_loop()
                    try:
                        result = loop.run_until_complete(winocr.recognize_pil(image_ocr, "en"))
                    finally:
                        loop.close()

                    if result and result.text:
                        raw = result.text.strip()
                        final_text = "".join(c if ord(c) < 128 else "" for c in raw).strip()
                        # No per-call logging: OCR runs on every chat /
                        # daily-event / auto-roll check - per-call lines
                        # flooded the log.
                        return final_text
                    else:
                        return ""
                except ImportError:
                    if not getattr(self, "_winocr_missing_logged", False):
                        self._winocr_missing_logged = True
                        self.append_log("[WinOCR] winocr not installed.")
                except Exception as winocr_err:
                    if not getattr(self, "_winocr_error_logged", False):
                        self._winocr_error_logged = True
                        self.append_log(f"[WinOCR] Failed: {winocr_err}")

                return ""

        except Exception as e:
            try:
                self.error_logging(e, "Error extracting text with WinOCR")
            except (UnicodeEncodeError, UnicodeDecodeError):
                self.error_logging(e, "Error extracting text with WinOCR (unicode)")
            return ""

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

    def is_roblox_focused(self):
        try:
            hwnd = win32gui.GetForegroundWindow()
            if not hwnd: return False
            try:
                _, fg_pid = win32process.GetWindowThreadProcessId(hwnd)
                if fg_pid:
                    my_session = ctypes.c_ulong()
                    ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(my_session))
                    their_session = ctypes.c_ulong()
                    ctypes.windll.kernel32.ProcessIdToSessionId(fg_pid, ctypes.byref(their_session))
                    if my_session.value != their_session.value: return False
            except Exception: pass
            title = (win32gui.GetWindowText(hwnd) or "").lower()
            if "roblox" in title: return True
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid:
                    proc = psutil.Process(pid)
                    pname = (proc.name() or "").lower()
                    if "roblox" in pname: return True
            except Exception: pass
            return False
        except Exception: return False

    def _is_fishing_blocked(self) -> bool:
        try:
            return (
                bool(self.is_fishing_mode_enabled())
                and not bool(getattr(self, "_remote_running", False))
                and not bool(getattr(self, "_fishing_br_sc_override", False))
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
                and not bool(getattr(self, "auto_pop_state", False)))

    def daily_event_check_loop(self):
        """Claim Sol's Daily Check-In right after the daily reset.

        The reset happens at 00:00 UTC (= 03:00 MSK). All waiting is
        computed in UTC so the schedule is correct on any PC; user-facing
        log lines show the local PC time instead of a hardcoded timezone.
        """
        while getattr(self, "detection_running", False):
            try:
                if not self.config.get("collect_daily_event_checkin", False):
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
            if not manual and not self.config.get("collect_daily_event_checkin", False):
                return {"success": False, "reason": "Daily Rewards automation is disabled."}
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
            self.activate_roblox_window()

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
        # Auto-update disabled — original Coteab repo URL removed.
        # To re-enable, set ENDSOL_UPDATE_API_URL env var to your own repo.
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

    def _release_already_applied(self, version):
        """True when this exact release was already installed.

        The macro version and the release tag are two different things: a
        fix release can ship under a new tag ("v1.1.1-fix") while the macro
        itself keeps its version ("v1.1.1"). Comparing only the macro
        version would then show the update prompt forever, because the two
        never become equal. The tag of the applied release is stored in the
        config instead, so the prompt appears once per release.
        """
        if not version:
            return False
        applied = ""
        try:
            cfg = getattr(self, "config", None)
            if isinstance(cfg, dict):
                applied = str(cfg.get("last_applied_release") or "")
        except Exception:
            applied = ""
        if not applied:
            return False
        return self._normalize_version(applied) == self._normalize_version(version)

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
            response = safe_get(self._get_update_api_url(), timeout=12)
            response.raise_for_status()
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

        preferred = {
            "endsolmacro.exe",
            "endsol macro.exe",
            "endsol_macro.exe",
            "endsol-macro.exe",
        }
        exe_candidates = []
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name", "")).strip()
            url = str(asset.get("browser_download_url", "")).strip()
            if not name or not url:
                continue
            lower_name = name.lower()
            if lower_name in preferred:
                return name, url
            if lower_name.endswith(".exe"):
                exe_candidates.append((name, url))

        if exe_candidates:
            return exe_candidates[0]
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
        """sha256 of the asset from the CURRENT release metadata, if published
        (GitHub exposes `digest: sha256:<hex>` on release assets). None when
        metadata cannot be fetched at all — the host allowlist is then the
        only guard. When metadata IS available but does not list this URL,
        the download is refused (the asset is not part of the release)."""
        try:
            release = self._fetch_latest_release()
        except Exception as e:
            print(f"Update hash lookup failed: {e}")
            return None
        if not isinstance(release, dict):
            return None
        assets = release.get("assets", [])
        if not isinstance(assets, list) or not assets:
            return None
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
            return None
        raise RuntimeError("Update asset is not listed in the current release metadata")

    def _verify_download_sha256(self, file_path, expected_sha256):
        if not expected_sha256:
            return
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
        temp_exe = os.path.join(current_dir, "EndSolMacro1.exe")

        try:
            if os.path.exists(temp_exe):
                os.remove(temp_exe)
        except Exception:
            pass

        response = safe_get(download_url, timeout=120, stream=True)
        response.raise_for_status()

        with open(temp_exe, "wb") as f:
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)

        if not os.path.exists(temp_exe) or os.path.getsize(temp_exe) <= 0:
            raise RuntimeError("Downloaded update file is empty")

        self._verify_download_sha256(temp_exe, expected_sha256)

        canonical_exe = os.path.join(current_dir, "EndSolMacro.exe")
        args = [
            "--endsol-finalize-update",
            "--endsol-target",
            canonical_exe,
            "--endsol-old-pid",
            str(os.getpid()),
        ]
        if not self._spawn_detached_exe(temp_exe, args):
            raise RuntimeError("Failed to launch downloaded update executable")
        # The release tag is remembered so the update prompt does not come
        # back for a release that is already installed (a fix release can
        # carry a different tag than the macro version).
        self._mark_release_applied(version)
        return True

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
        try:
            if not getattr(sys, "frozen", False):
                return False

            current_exe = os.path.abspath(sys.executable)
            current_dir = os.path.dirname(current_exe)
            current_name = os.path.basename(current_exe)
            if not current_name.lower().endswith(".exe"):
                return False

            canonical_raw = str(canonical_target or "EndSolMacro.exe").strip() or "EndSolMacro.exe"
            if not canonical_raw.lower().endswith(".exe"):
                canonical_raw += ".exe"

            canonical_path = canonical_raw if os.path.isabs(canonical_raw) else os.path.join(current_dir, canonical_raw)
            canonical_path = os.path.abspath(canonical_path)

            if current_exe.lower() == canonical_path.lower():
                return False

            deadline = time.monotonic() + 120.0
            while time.monotonic() < deadline:
                if old_pid and self._is_pid_alive(old_pid):
                    time.sleep(0.2)
                    continue

                try:
                    if os.path.exists(canonical_path):
                        os.remove(canonical_path)
                except Exception:
                    pass

                try:
                    os.replace(current_exe, canonical_path)
                    self._spawn_detached_exe(canonical_path)
                    return True
                except Exception:
                    time.sleep(0.25)

            print("Failed to rename current executable to canonical name within timeout.")
            return False
        except Exception as e:
            print(f"Failed to normalize executable name: {e}")
            return False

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

        response = safe_get(download_url, timeout=120, stream=True)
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

            latest_release = self._fetch_latest_release()
            if not latest_release:
                return False

            latest_version = str(latest_release.get("tag_name", "")).strip()
            if not latest_version or self._is_same_version(latest_version, current_ver):
                return False
            if self._is_this_build_the_release(latest_version):
                return False
            if self._release_already_applied(latest_version):
                return False

            asset_name, download_url = self._pick_update_exe_asset(latest_release)
            if not download_url:
                print("Update available, but no .exe asset was found in latest release.")
                return False

            print("Downloading EndSol Macro update...")
            if self._download_and_stage_exe_update(download_url, asset_name=asset_name,
                                                   version=latest_version):
                print(f"Update {latest_version} downloaded. Restarting into the new executable...")
                return True
            return False
        except Exception as e:
            print(f"Startup auto-update failed: {e}")
            return False

    def _is_this_build_the_release(self, release_tag):
        """True when the newest release IS the build that is running.

        A fix release keeps the macro version but is published under its own
        tag ("v1.1.1-fix"). The build carries that tag, so it can tell that
        the newest release is the one it already is — otherwise the update
        prompt would show up on the very build that is the update.
        """
        if not release_tag:
            return False
        tag = str(release_tag).strip()
        if not tag:
            return False
        try:
            build_tag = str(current_release_tag or "").strip()
        except Exception:
            build_tag = ""
        if build_tag and self._is_same_version(tag, build_tag):
            return True
        # A build without its own tag (older EXE) can still be recognised by
        # the release it was made from.
        applied = ""
        try:
            cfg = getattr(self, "config", None)
            if isinstance(cfg, dict):
                applied = str(cfg.get("last_applied_release") or "")
        except Exception:
            applied = ""
        if applied and self._is_same_version(tag, applied):
            return True
        return False

    def check_for_updates(self):
        current_version = current_ver

        try:
            latest_release = self._fetch_latest_release()
            if not latest_release:
                return

            latest_version = str(latest_release.get("tag_name", "")).strip()
            if latest_version and not self._is_same_version(latest_version, current_version):
                if self._is_this_build_the_release(latest_version):
                    return
                if self._release_already_applied(latest_version):
                    return
                asset_name, download_url = self._pick_update_exe_asset(latest_release)
                if not download_url:
                    return

                if hasattr(self, "on_update_available") and callable(self.on_update_available):
                    self.on_update_available(latest_version, download_url)

        except Exception as e:
            print(f"Failed to check for updates: {e}")

    def download_and_apply_update(self, download_url, version=""):
        try:
            if not download_url:
                if hasattr(self, "on_update_status") and callable(self.on_update_status):
                    self.on_update_status("failed")
                return False

            if hasattr(self, "on_update_status") and callable(self.on_update_status):
                self.on_update_status("downloading")

            guessed_name = os.path.basename(str(download_url).split("?", 1)[0]) or "EndSolMacro.exe"
            if getattr(sys, "frozen", False):
                self._download_and_stage_exe_update(download_url, asset_name=guessed_name,
                                                   version=version)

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
                self._mark_release_applied(version)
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

            for _ in range(4):
                self.activate_roblox_window()
                time.sleep(0.35)

            search_bar = self.config.get("search_bar", [855, 358])
            inventory_menu = self.config.get("inventory_menu", [36, 535])
            items_tab = self.config.get("items_tab", [1272, 329])
            inventory_close_button = self.config.get("inventory_close_button", [1418, 298])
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
                screenshot_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "EndSolMacro", "images")
                os.makedirs(screenshot_dir, exist_ok=True)
                filename = os.path.join(screenshot_dir, f"inventory_screenshot_{int(time.time())}.png")
                img = pyautogui.screenshot()
                img.save(filename)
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
            while True:
                if not self.detection_running or self.reconnecting_state:
                    return
                if not self._macro_busy_reason() and not self.config.get("enable_potion_crafting", False):
                    break
                time.sleep(0.67)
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

    def _reset_on_rare_impl(self):
        try:
            if self.config.get("enable_idle_mode", False):
                return
            if not self.detection_running or self.reconnecting_state:
                return
            # Esc / R / Enter reset the CHARACTER, so it must be in the game;
            # on the menu the same keys do nothing useful.
            if not self._game_ready_for_actions():
                return
            if getattr(self, "enable_potion_crafting_var", None) and self.enable_potion_crafting_var.get(): return
            for _ in range(4):
                if not self.detection_running:
                    return
                self.activate_roblox_window()
                time.sleep(0.15)
            # A rare-biome reset MUST land on a properly sized, focused
            # client: if Roblox restarted small / minimized / in the wrong
            # window mode, fix it before sending Esc / R / Enter.
            self.ensure_roblox_window_state(reason="rare biome reset")
            if not self.is_roblox_focused():
                self.append_log("[Rare Biome] Roblox lost focus during reset preparation, retrying focus.")
                self.activate_roblox_window()
            # Extra settle between the reset keys: on low-FPS clients the
            # Esc menu / reset prompt renders late and a fast R / Enter
            # lands on nothing.
            keyboard.press_and_release('esc')
            time.sleep(0.6)
            keyboard.press_and_release('r')
            time.sleep(0.6)
            keyboard.press_and_release('enter')
        except Exception:
            pass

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


    def perform_quest_claim_sequence_sync(self):
        try:
            self._action_scheduler.enqueue_action(self._perform_quest_claim_sequence_impl, name="quest_claim", priority=5)
        except Exception:
            try:
                self._perform_quest_claim_sequence_impl()
            except Exception:
                pass

    def _perform_quest_claim_sequence_impl(self):
        try:
            if self.config.get("enable_idle_mode", False):
                return
            if self._is_fishing_blocked():
                return
            if not getattr(self, "auto_claim_quests_var", None) or not self.auto_claim_quests_var.get():
                return
            if (getattr(self, "_eden_running", False) or getattr(self, "_potion_thread_active", False)):
                return
            if getattr(self, "enable_potion_crafting_var", None) and self.enable_potion_crafting_var.get(): return
            if not self.check_roblox_procs():
                return
            # The sequence clicks the quest menu; on the loading screen or the
            # place menu those clicks land in the menu.
            if not self._game_ready_for_actions():
                return
            self.activate_roblox_window()
            quest_menu = self.config.get("quest_menu", [0, 0])
            quest1 = self.config.get("quest1_button", [0, 0])
            quest2 = self.config.get("quest2_button", [0, 0])
            quest3 = self.config.get("quest3_button", [0, 0])
            claim_btn = self.config.get("claim_quest_button", [0, 0])

            for _ in range(4):
                if not self.detection_running or self._is_fishing_blocked():
                    return
                self.activate_roblox_window()
                if not self._sleep_with_cancel(0.15):
                    return

            if quest_menu and quest_menu[0]:
                try:
                    autoit.mouse_click("left", quest_menu[0], quest_menu[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(quest_menu[0], quest_menu[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.5):
                    return

            try:
                screenshot_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "EndSolMacro", "images")
                os.makedirs(screenshot_dir, exist_ok=True)
                filename = os.path.join(screenshot_dir, f"quest_screenshot_{int(time.time())}.png")
                img = pyautogui.screenshot()
                img.save(filename)
                self.send_quest_screenshot_webhook(filename)
            except Exception as e:
                self.error_logging(e, "Error taking/sending quest screenshot")

            if not self._sleep_with_cancel(0.5):
                return

            if quest1 and quest1[0]:
                try:
                    autoit.mouse_click("left", quest1[0], quest1[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(quest1[0], quest1[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.5):
                    return
            if claim_btn and claim_btn[0]:
                try:
                    autoit.mouse_click("left", claim_btn[0], claim_btn[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(claim_btn[0], claim_btn[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.5):
                    return

            if quest2 and quest2[0]:
                try:
                    autoit.mouse_click("left", quest2[0], quest2[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(quest2[0], quest2[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.5):
                    return
            if claim_btn and claim_btn[0]:
                try:
                    autoit.mouse_click("left", claim_btn[0], claim_btn[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(claim_btn[0], claim_btn[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.5):
                    return

            if quest3 and quest3[0]:
                try:
                    autoit.mouse_click("left", quest3[0], quest3[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(quest3[0], quest3[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.5):
                    return
            if claim_btn and claim_btn[0]:
                try:
                    autoit.mouse_click("left", claim_btn[0], claim_btn[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(claim_btn[0], claim_btn[1])
                    except Exception:
                        pass
                if not self._sleep_with_cancel(0.5):
                    return
            inventory_close_button = self.config.get("inventory_close_button", [1418, 298])
            try:
                if inventory_close_button and inventory_close_button[0]:
                    try:
                        autoit.mouse_click("left", inventory_close_button[0], inventory_close_button[1], 1, speed=3)
                    except Exception:
                        try:
                            self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
                        except Exception:
                            pass
                    self._sleep_with_cancel(0.3)
            except Exception:
                pass

        except Exception as e:
            self.error_logging(e, "Error in perform_quest_claim_sequence_sync")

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
                    self._macro_busy_reason()):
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
            start_x = exit_collections_button[0] if exit_collections_button and exit_collections_button[0] else 500
            start_y = exit_collections_button[1] if exit_collections_button and exit_collections_button[1] else 500

            autoit.mouse_move(start_x, start_y, 0)
            autoit.mouse_down("right")
            if not self._sleep_with_cancel(0.1):
                return
            autoit.mouse_move(start_x, start_y + 75, 0)
            if not self._sleep_with_cancel(0.1):
                return
            autoit.mouse_up("right")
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
                            self.config.get("search_bar", [834, 364]),
                        )
                        close_btn = self.config.get("inventory_close_button", [0, 0])

                        if aura_menu and aura_menu[0] > 0:
                            self.Global_MouseClick(aura_menu[0], aura_menu[1])
                            if not self._sleep_with_cancel(0.7 + inventory_click_delay):
                                return

                            if search_bar and search_bar[0] > 0:
                                self.Global_MouseClick(search_bar[0], search_bar[1])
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
                                if first_aura_slot and first_aura_slot[0] > 0:
                                    self.Global_MouseClick(first_aura_slot[0], first_aura_slot[1])
                                    if not self._sleep_with_cancel(0.5 + inventory_click_delay):
                                        return

                                    # Click "Equip" button
                                    equip_btn = self.config.get("equip_aura_button", [0, 0])
                                    if equip_btn and equip_btn[0] > 0:
                                        self.Global_MouseClick(equip_btn[0], equip_btn[1])
                                        if not self._sleep_with_cancel(0.3 + inventory_click_delay):
                                            return

                            if close_btn and close_btn[0] > 0:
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

    # ---- FREE custom paths with their own triggers --------------------
    # A free custom path (saved WITHOUT a feature assignment) can replay
    # itself on its own trigger:
    #   - interval: every N minutes while the macro runs;
    #   - biome: once every time the configured biome becomes active.
    # Runs are serialized through the shared ActionScheduler and never start
    # while a "full" feature holds the window (the same guard set the obby
    # loop uses). Rare-biome handling is untouched: whatever the main
    # detector queues for a rare biome keeps its priority.

    def _custom_paths_triggered(self) -> list[dict]:
        """Enabled auto-trigger paths (10 s cached directory read)."""
        now = time.time()
        cache = getattr(self, "_cp_cache", None)
        if cache is None or now - float(cache[0]) > 10.0:
            try:
                from .custom_path_manager import list_triggered_paths
                cache = (now, list_triggered_paths())
            except Exception:
                cache = (now, [])
            self._cp_cache = cache
        return cache[1]

    def _macro_busy_reason(self, include_scheduler: bool = True, include_remote: bool = True,
                           exclude: str = "") -> str:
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
        checks = (
            ("reconnecting", getattr(self, "reconnecting_state", False)),
            ("auto-pop", getattr(self, "auto_pop_state", False)),
            ("auto merchant", getattr(self, "on_auto_merchant_state", False)),
            ("Eden", getattr(self, "_eden_running", False)),
            ("potion crafting", getattr(self, "_potion_thread_active", False)),
            ("obby path", getattr(self, "_obby_running", False)),
            ("BR/SC sequence", getattr(self, "_br_sc_running", False)),
            ("merchant teleporter", getattr(self, "_mt_running", False)),
            ("portable crack", getattr(self, "_portable_crack_running", False)),
            ("remote action", getattr(self, "_remote_running", False)),
            ("Memory Match", getattr(self, "_mm_session_active", False)),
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
                except Exception:
                    pass
        return ""

    def _custom_paths_busy(self) -> bool:
        """Same 'full feature' guard set obby_path_loop uses."""
        return bool(
            self._macro_busy_reason()
            or getattr(self, "_custom_path_running", False)
            or (getattr(self, "config", {}) or {}).get("enable_potion_crafting", False)
        )

    def custom_paths_loop(self):
        """Ticker for free custom paths.

        One tick every ~3 s: for every enabled path, its interval trigger
        (due every N minutes) and/or its biome trigger (current biome ==
        configured biome, fired once per biome stay) may enqueue ONE
        scheduled replay. The run itself goes through the ActionScheduler,
        so it waits for any current action to finish instead of
        interrupting it."""
        ensure_english_layout_silent()
        self._custom_path_running = False
        self._cp_biome_fired: dict[str, str] = {}
        while self.detection_running:
            try:
                if self.is_fishing_mode_enabled() or self._custom_paths_busy():
                    time.sleep(3)
                    continue
                now = time.time()
                cur_biome = str(getattr(self, "current_biome", "") or "").upper()
                for p in self._custom_paths_triggered():
                    pid = str(p.get("id") or "")
                    if not pid:
                        continue
                    try:
                        interval = float(p.get("interval_min") or 0.0)
                    except Exception:
                        interval = 0.0
                    biome = str(p.get("biome") or "").upper()
                    run = False
                    if interval > 0:
                        last = float((getattr(self, "_cp_last_run", {}) or {}).get(pid, 0.0))
                        if now - last >= interval * 60.0:
                            run = True
                    if biome:
                        if cur_biome == biome:
                            if self._cp_biome_fired.get(pid) != cur_biome:
                                run = True
                        else:
                            # biome left: re-arm so the next entry fires again
                            self._cp_biome_fired.pop(pid, None)
                    if not run:
                        continue
                    if not hasattr(self, "_cp_last_run"):
                        self._cp_last_run = {}
                    self._cp_last_run[pid] = now
                    if biome:
                        self._cp_biome_fired[pid] = cur_biome
                    from .custom_path_manager import get_custom_path
                    data = get_custom_path(pid) or {}
                    events = data.get("events") or []
                    if not events:
                        continue
                    meta = data.get("meta") or {}
                    label = str(meta.get("label") or pid)
                    self.append_log(f"[CustomPaths] Triggered path '{label}'"
                                    + (f" (biome {biome})" if biome and cur_biome == biome else "")
                                    + ".")
                    self._action_scheduler.enqueue_action(
                        lambda ev=events, m=meta, n=pid: self._perform_custom_path_impl(ev, m, n),
                        name=f"custom_path_{pid}",
                        priority=0,
                    )
            except Exception as e:
                self.error_logging(e, "Error in custom_paths_loop")
            time.sleep(3)

    def _perform_custom_path_impl(self, events, meta: dict | None = None, path_id: str = ""):
        """Replay one free custom path (queued ActionScheduler job)."""
        events = events or []
        if not events:
            return
        try:
            if self._is_fishing_blocked():
                return
            if not self.check_roblox_procs():
                return
            # A path replays real input; it must start from a live game
            # session, not from the loading screen or the place menu.
            if not self._game_ready_for_actions():
                return
            self._custom_path_running = True
            try:
                non_vip_now = bool(self.config.get("non_vip_movement_path", False))
                mult = None
                try:
                    from .custom_path_manager import resolve_walk_multiplier
                    mult = resolve_walk_multiplier(meta or {}, non_vip_now)
                except Exception:
                    mult = None
                if mult is None:
                    # Legacy paths (no walk-speed stamp): stretch when
                    # Non-VIP mode is on (same fallback the obby loop uses).
                    mult = 1.22 if non_vip_now else 1.0
                from .mixin_memory_match import _replay_walk_path
                self.activate_roblox_window()
                self._sleep_with_cancel(0.3)
                should_continue = lambda: bool(
                    getattr(self, "detection_running", False)
                    and not self._is_fishing_blocked()
                )
                can_run = lambda: True
                _replay_walk_path(events, self._sleep_with_cancel, should_continue, can_run, mult)
                self.append_log(
                    f"[CustomPaths] Path '{(meta or {}).get('label') or path_id or 'custom'}' "
                    f"finished ({len(events)} events).")
            finally:
                self._custom_path_running = False
        except Exception as e:
            self._custom_path_running = False
            self.error_logging(e, "Error in _perform_custom_path_impl")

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

            print("[Obby] Macro finished successfully yatta")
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
        if custom_events is not None:
            all_events = list(custom_events)
        else:
            try:
                with open(json_file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception as e:
                self.error_logging(e, f"Failed to load eden macro from {json_file_path}")
                return

            if isinstance(data, dict) and "events" in data:
                all_events = data["events"]
            elif isinstance(data, list):
                all_events = data
            else:
                print("[Eden] eden.json has unexpected format. Skipping.")
                return

        _ALLOWED_KEYS = {"w", "a", "s", "d", "space"}
        events = [
            e for e in all_events
            if e.get("type") in ("key_down", "key_up") and str(e.get("key", "")).lower() in _ALLOWED_KEYS
        ]
        if not events:
            print("[Eden] No movement events found in eden.json.")
            return

        events.sort(key=lambda ev: float(ev.get("t", 0.0)))
        base_t = float(events[0].get("t", 0.0))

        def _cancelled():
            return not self.detection_running

        # Walk-speed handling: custom paths carry a recorded_nonvip stamp
        # (same as obby); legacy paths stretch when Non-VIP mode is on.
        if walk_mult is None:
            non_vip = bool(self.config.get("non_vip_movement_path", False))
            speed_multiplier = 1.22 if non_vip else 1.0
        else:
            speed_multiplier = float(walk_mult)

        pressed_keys = set()
        start_wall = time.time()

        print(f"[Eden] Playback ({len(events)} events, speed_mult={speed_multiplier:.2f})...")

        try:
            for ev in events:
                if _cancelled():
                    print("[Eden] Cancelled during playback.")
                    return

                ev_t = float(ev.get("t", base_t)) - base_t
                if speed_multiplier != 1.0:
                    ev_t *= speed_multiplier
                target_wall = start_wall + ev_t

                now = time.time()
                if target_wall > now:
                    if target_wall - now > 0.02:
                        time.sleep((target_wall - now) - 0.015)
                    while time.time() < target_wall:
                        if _cancelled():
                            print("[Eden] Cancelled during wait.")
                            return

                typ = str(ev.get("type", ""))
                k = str(ev.get("key", "")).lower().strip()
                
                if k:
                    try:
                        if typ == "key_down":
                            keyboard.press(k)
                            pressed_keys.add(k)
                        elif typ == "key_up":
                            keyboard.release(k)
                            pressed_keys.discard(k)
                    except Exception:
                        pass

            print("[Eden] Macro finished successfully!")
        finally:
            if pressed_keys:
                print(f"[Eden] Releasing {len(pressed_keys)} stuck keys...")
                for k in list(pressed_keys):
                    try:
                        keyboard.release(k)
                    except Exception:
                        pass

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

                if (self._macro_busy_reason() or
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

            chat_hover = self.config.get("chat_hover_pos", [272, 252])
            chat_ocr_region = self.config.get("chat_tab_ocr_pos", [341, 83, 210, 40])
            chat_close = self.config.get("chat_close_button", [174, 40])

            if not (chat_hover and chat_hover[0] and chat_close and chat_close[0]):
                self.append_log("[EdenOCR] Chat positions are not calibrated (chat hover / chat button) — skipping Eden OCR check.")
                return

            for _ in range(3):
                self.activate_roblox_window()
                time.sleep(0.15)

            sw = pyautogui.size()
            autoit.mouse_move(sw.width // 2, sw.height // 2, speed=3)
            time.sleep(0.6)

            def _tab_says_open() -> bool:
                try:
                    tab_text = self.extract_text_winocr(tuple(chat_ocr_region)).lower()
                except Exception:
                    return False
                return fuzzy_match_any(tab_text, ["server message", "here", "general"], threshold=0.8)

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

            # 4. Chat is confirmed open — check the message now.
            text = self.extract_text_winocr(tuple(chat_box_region)).lower()
            if not text: return
            
            _PLAYER_TAGS = [
                "[fan]", "[vip]", "[vip+]", "[donator]", "[contributor]",
                "[cm]", "[dev]", "[moderator]", "[admin]", "[owner]",
                "[og]", "[tester]", "[youtuber]", "[rolls]"
            ]
            _TAG_LOOKBACK = 100

            def _is_player_message(match_pos: int) -> bool:
                start = max(0, match_pos - _TAG_LOOKBACK)
                prefix = text[start:match_pos]
                return any(tag in prefix for tag in _PLAYER_TAGS)

            _EDEN_FUZZY_THRESHOLD = 0.8
            fuzzy_target = "devourer of the void, eden has appeared"

            found_eden = False
            
            exact_pos = text.find(fuzzy_target)
            if exact_pos != -1:
                if not _is_player_message(exact_pos):
                    found_eden = True
                else:
                    print("[Eden OCR] Ignoring false positive from player message.")
                    self.append_log("[Eden OCR] 'Eden' exact string detected but matched a player message, skipping.")
            else:
                win_len = len(fuzzy_target)
                if win_len <= len(text):
                    for i in range(len(text) - win_len + 1):
                        window = text[i:i + win_len]
                        ratio = difflib.SequenceMatcher(None, fuzzy_target, window).ratio()
                        if ratio >= _EDEN_FUZZY_THRESHOLD:
                            if not _is_player_message(i):
                                found_eden = True
                            else:
                                print("[Eden OCR] Ignoring repeated false positive from player message.")
                                self.append_log("[Eden OCR] 'Eden' fuzzy string detected but matched a player message, skipping.")
                            break

            if not found_eden: return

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
                    x, y, w, h = int(chat_box_region[0]), int(chat_box_region[1]), int(chat_box_region[2]), int(chat_box_region[3])
                    img = pyautogui.screenshot(region=(x, y, w, h))
                    screenshot_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "EndSolMacro", "images")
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
                if chat_was_open or chat_toggled_by_us:
                    chat_close = self.config.get("chat_close_button", [174, 40])
                    if chat_close and chat_close[0]:
                        autoit.mouse_click("left", chat_close[0], chat_close[1], 1, speed=3)
                        time.sleep(0.4)
            except Exception:
                pass
            self._eden_checking = False
            self._eden_checking_pending = False


    def merchant_ocr_check_loop(self):
        last_check = time.monotonic()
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

                if (time.monotonic() - last_check) < interval_sec:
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

                if (self._macro_busy_reason() or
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

    def _scheduled_merchant_ocr_check(self):
        try:
            # Chat/maneuver clicks: never start the check on the loading
            # screen or the place menu.
            if not self._game_ready_for_actions():
                return
            self._merchant_checking = True
            print("[Merchant OCR] Starting merchant ocr check")
            chat_box_region = self.config.get("chat_box_ocr_pos", [0, 0, 0, 0])
            if not chat_box_region or len(chat_box_region) < 4: return
            if chat_box_region[2] <= 0 or chat_box_region[3] <= 0: return

            chat_hover = self.config.get("chat_hover_pos", [272, 252])
            chat_ocr_region = self.config.get("chat_tab_ocr_pos", [341, 83, 210, 40])
            chat_close = self.config.get("chat_close_button", [174, 40])

            if not (chat_hover and chat_hover[0] and chat_close and chat_close[0]): return

            for _ in range(3):
                self.activate_roblox_window()
                time.sleep(0.15)

            sw = pyautogui.size()
            autoit.mouse_move(sw.width // 2, sw.height // 2, speed=3)
            time.sleep(0.6)
            autoit.mouse_move(chat_hover[0], chat_hover[1], speed=3)
            time.sleep(0.6)

            # Check if chat is already open
            chat_is_open = False
            for attempt in range(1, 3):
                tab_text = self.extract_text_winocr(tuple(chat_ocr_region)).lower()
                if fuzzy_match_any(tab_text, ["general", "server message"], threshold=0.8):
                    chat_is_open = True
                    break
                if attempt < 2:
                    time.sleep(0.35)

            if not chat_is_open:
                autoit.mouse_click("left", chat_close[0], chat_close[1], 1, speed=3)
                time.sleep(0.8)

                autoit.mouse_move(chat_hover[0], chat_hover[1], speed=3)
                time.sleep(0.5)

                for attempt in range(1, 3):
                    tab_text = self.extract_text_winocr(tuple(chat_ocr_region)).lower()
                    if fuzzy_match_any(tab_text, ["general", "server message"], threshold=0.8):
                        chat_is_open = True
                        break
                    if attempt < 2:
                        time.sleep(0.35)

            if not chat_is_open:
                self.append_log("[Merchant OCR] Could not confirm chat is open. Skipping OCR check.")
                return

            text = self.extract_text_winocr(tuple(chat_box_region)).lower()
            if not text: return
            
            _PLAYER_TAGS = [
                "[fan]", "[vip]", "[vip+]", "[donator]", "[contributor]",
                "[cm]", "[dev]", "[moderator]", "[admin]", "[owner]",
                "[og]", "[tester]", "[youtuber]", "[rolls]"
            ]
            _TAG_LOOKBACK = 100

            def _is_player_message(match_pos: int) -> bool:
                start = max(0, match_pos - _TAG_LOOKBACK)
                prefix = text[start:match_pos]
                return any(tag in prefix for tag in _PLAYER_TAGS)

            _MARI_FUZZY = "[merchant]: mari has arrived on the island..."
            _JESTER_FUZZY = "[merchant]: jester has arrived on the island!!"
            _RIN_FUZZY = "[merchant]: rin has arrived on the island!!"
            _NON_MERCHANT_NAMES = {"lime"}
            found_merchant = ""

            for target in [_MARI_FUZZY, _JESTER_FUZZY, _RIN_FUZZY]:
                expected_name = target.split(":")[1].strip().split(" ")[0].lower()
                exact_pos = text.find(target)
                if exact_pos != -1:
                    if not _is_player_message(exact_pos):
                        found_merchant = expected_name
                        break
                else:
                    win_len = len(target)
                    if win_len <= len(text):
                        for i in range(len(text) - win_len + 1):
                            window = text[i:i + win_len]
                            ratio = difflib.SequenceMatcher(None, target, window).ratio()
                            if ratio >= 0.8:
                                if not _is_player_message(i):
                                    try:
                                        actual_name = window.split(":")[1].strip().split(" ")[0].lower()
                                    except (IndexError, AttributeError):
                                        actual_name = ""
                                    if actual_name in _NON_MERCHANT_NAMES: break  # just gottta skip non-merchant NPC name like lime
                                    name_ratio = difflib.SequenceMatcher(None, expected_name, actual_name).ratio()
                                    if name_ratio >= 0.6: found_merchant = expected_name
                                break

            if not found_merchant: return

            # Skip if merchant recently found
            _MERCHANT_OCR_COOLDOWN_SEC = 1500 # 25 mins
            last_merchant_time = getattr(self, "_last_merchant_ocr_found_time", 0)
            now = time.monotonic()
            if (now - last_merchant_time) < _MERCHANT_OCR_COOLDOWN_SEC: return
            self._last_merchant_ocr_found_time = now

            print(f"[Merchant OCR] {found_merchant.title()} spawn detected!")
            self.append_log(f"[Merchant OCR] {found_merchant.title()} spawn detected!")
            screenshot_path = None
            try:
                if self.is_roblox_focused():
                    x, y, w, h = int(chat_box_region[0]), int(chat_box_region[1]), int(chat_box_region[2]), int(chat_box_region[3])
                    img = pyautogui.screenshot(region=(x, y, w, h))
                    screenshot_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "EndSolMacro", "images")
                    os.makedirs(screenshot_dir, exist_ok=True)
                    screenshot_path = os.path.join(screenshot_dir, f"merchant_ocr_{int(time.time())}.png")
                    img.save(screenshot_path)
            except Exception as e:
                print(f"[Merchant OCR] Failed to take chat screenshot: {e}")
                screenshot_path = None

            try:
                if hasattr(self, "send_merchant_webhook"):
                    threading.Thread(target=self.send_merchant_webhook, args=(found_merchant.title(),), kwargs={"screenshot_path": screenshot_path, "source": "ocr"}, daemon=True).start()
                    if hasattr(self, "last_merchant_sent"): self.last_merchant_sent[(found_merchant.title(), 'ocr')] = time.time()

            except Exception as e:
                print(f"[Merchant OCR] Failed to send webhook: {e}")

        except Exception as e:
            self.error_logging(e, "Error in _scheduled_merchant_ocr_check")
        finally:
            try:
                chat_close = self.config.get("chat_close_button", [174, 40])
                if chat_close and chat_close[0]:
                    autoit.mouse_click("left", chat_close[0], chat_close[1], 1, speed=3)
            except Exception:
                pass
            self._merchant_checking = False
            self._merchant_checking_pending = False


    def perform_quest_reroll(self, quest_index):
        ensure_english_layout_silent()
        try:
            if not getattr(self, "auto_claim_quests_var", None):
                pass
            if not self.check_roblox_procs():
                return
            for _ in range(4):
                if not self.detection_running:
                    return
                self.activate_roblox_window()
                time.sleep(0.15)
            quest_menu = self.config.get("quest_menu", [0, 0])
            quest1 = self.config.get("quest1_button", [0, 0])
            quest2 = self.config.get("quest2_button", [0, 0])
            quest3 = self.config.get("quest3_button", [0, 0])
            reroll_btn = self.config.get("quest_reroll_button", [0, 0])
            if quest_menu and quest_menu[0]:
                try:
                    autoit.mouse_click("left", quest_menu[0], quest_menu[1], 1, speed=3)
                except Exception:
                    try:
                        self.Global_MouseClick(quest_menu[0], quest_menu[1])
                    except Exception:
                        pass
                time.sleep(0.5)
            try:
                qbtn = quest1
                if str(quest_index) == "2":
                    qbtn = quest2
                elif str(quest_index) == "3":
                    qbtn = quest3
                if qbtn and qbtn[0]:
                    try:
                        autoit.mouse_click("left", qbtn[0], qbtn[1], 1, speed=3)
                    except Exception:
                        try:
                            self.Global_MouseClick(qbtn[0], qbtn[1])
                        except Exception:
                            pass
                    time.sleep(0.4)
                if reroll_btn and reroll_btn[0]:
                    try:
                        autoit.mouse_click("left", reroll_btn[0], reroll_btn[1], 1, speed=3)
                    except Exception:
                        try:
                            self.Global_MouseClick(reroll_btn[0], reroll_btn[1])
                        except Exception:
                            pass
                    time.sleep(0.45)

                inventory_close_button = self.config.get("inventory_close_button", [1418, 298])
                try:
                    if inventory_close_button and inventory_close_button[0]:
                        try:
                            autoit.mouse_click("left", inventory_close_button[0], inventory_close_button[1], 1, speed=3)
                        except Exception:
                            try:
                                self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
                            except Exception:
                                pass
                        time.sleep(0.3)
                except Exception:
                    pass
            except Exception:
                pass
        except Exception as e:
            try:
                self.error_logging(e, "Error in perform_quest_reroll")
            except Exception:
                pass

    def quest_claim_loop(self):
        last_claim_time = datetime.min
        while self.detection_running:
            try:
                if self.is_fishing_mode_enabled():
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
                with self.lock:
                    if not self.detection_running:
                        break
                    self._action_scheduler.enqueue_action(self.perform_periodic_aura_screenshot_sync, name="periodical:aura", priority=2)
                    time.sleep(0.5)
                    self._action_scheduler.enqueue_action(self.perform_periodic_inventory_screenshot_sync, name="periodical:inventory", priority=3)
                    time.sleep(0.5)
                    self._action_scheduler.enqueue_action(self.perform_quest_claim_sequence_sync, name="periodic:quest_claim", priority=4)
                    last_claim_time = datetime.now()
            except Exception as e:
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
            return self.detection_running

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
                self.activate_roblox_window()
                time.sleep(0.15)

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
            start_x = exit_collections_button[0] if exit_collections_button and exit_collections_button[0] else 500
            start_y = exit_collections_button[1] if exit_collections_button and exit_collections_button[1] else 500

            autoit.mouse_move(start_x, start_y, 0)
            autoit.mouse_down("right")
            if not _eden_sleep(0.45): return
            autoit.mouse_move(start_x, start_y + 75, 0)
            if not _eden_sleep(0.45): return
            autoit.mouse_up("right")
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
                    print("[Eden Pathing] Using custom Eden path.")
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
            contract_btn = self.config.get("eden_contract_button", [0, 0])
            # Optional extra click points (up to 2): the user may not have
            # calibrated the main point exactly on the contract button, so
            # every calibrated point is clicked in sequence each round.
            extra_points = []
            for _key in ("eden_contract_extra1_button", "eden_contract_extra2_button"):
                _p = self.config.get(_key, None)
                try:
                    if (isinstance(_p, (list, tuple)) and len(_p) == 2
                            and float(_p[0]) > 0 and float(_p[1]) > 0):
                        extra_points.append((int(_p[0]), int(_p[1])))
                except Exception:
                    pass
            points = []
            if contract_btn and contract_btn[0] > 0 and contract_btn[1] > 0:
                points.append((int(contract_btn[0]), int(contract_btn[1])))
            points.extend(extra_points)
            if extra_points:
                print(f"[Eden] Contract click points: {len(points)} (main + {len(extra_points)} extra).")

            for _ in range(4):
                if not self.detection_running: return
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

                if self.is_fishing_mode_enabled() or self._macro_busy_reason():
                    time.sleep(2)
                    continue

                go_to_eden = self.config.get("go_to_eden_spawn", False)
                auto_contract = self.config.get("auto_eden_contract", False)
                
                if not go_to_eden and not auto_contract:
                    time.sleep(2)
                    continue

                if (getattr(self, "_auto_merchant_running", False) or
                    getattr(self, "_fishing_busy", False) or
                    self._macro_busy_reason()):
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
                        self.perform_eden_path_sync()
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

    def _potion_prep_sequence(self, potion_name: str, cancelled) -> bool:
        """Open Stella's crafting menu and select the potion.

        Shared by the RECORDING mode (replay loop) and the SIMPLE mode
        (Add Everything + Craft). `cancelled` is a callable -> bool; the
        sequence aborts (returns False) the moment it turns True."""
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

            self.activate_roblox_window()
            time.sleep(0.5)

            # Press F 4 times (open crafting menu)
            for _ in range(4):
                if cancelled(): return False
                autoit.send("f")
                time.sleep(0.45)

            # Click items tab 5 times
            if tab_pos and tab_pos[0] > 0:
                for _ in range(5):
                    if cancelled(): return False
                    self.Global_MouseClick(tab_pos[0], tab_pos[1])
                    time.sleep(0.3 + mouse_extra)

            # Search bar: clear and type the potion name
            if search_pos and search_pos[0] > 0:
                if cancelled(): return False
                self.Global_MouseClick(search_pos[0], search_pos[1])
                time.sleep(0.6 + inventory_click_delay + mouse_extra)
                autoit.send("^{a}")
                time.sleep(0.6 + inventory_click_delay)
                autoit.send("{BACKSPACE}")
                time.sleep(0.6 + inventory_click_delay)
                if potion_name:
                    self._safe_type_text(potion_name)
                    time.sleep(0.6 + inventory_click_delay)
                autoit.send("{ENTER}")
                time.sleep(1.5 + inventory_click_delay)

            # Click first potion slot 3 times
            if first_slot_pos and first_slot_pos[0] > 0:
                for _ in range(3):
                    if cancelled(): return False
                    self.Global_MouseClick(first_slot_pos[0], first_slot_pos[1])
                    time.sleep(0.3 + mouse_extra)

            # Click Auto Add button (must happen before opening recipe)
            if auto_btn and auto_btn[0] > 0:
                if cancelled(): return False
                self.Global_MouseClick(auto_btn[0], auto_btn[1])
                time.sleep(0.5 + mouse_extra)
                # Auto Add opens the same confirmation panel as
                # "Add Everything" - it has to be closed again, otherwise it
                # sits on top of the recipe button.
                if cancel_btn and int(cancel_btn[0] or 0) > 0:
                    self.Global_MouseClick(int(cancel_btn[0]), int(cancel_btn[1]))
                    time.sleep(0.5 + mouse_extra)

            # Click recipe button
            if recipe_btn and recipe_btn[0] > 0:
                if cancelled(): return False
                self.Global_MouseClick(recipe_btn[0], recipe_btn[1])
                time.sleep(2.0 + mouse_extra)
        except Exception as e:
            self.error_logging(e, "Potion prep sequence failed")
            return False
        return True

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
                or not self.enable_potion_crafting_var.get()
                or self.is_fishing_mode_enabled()
            )

        if not self._potion_prep_sequence(potion_name, _cancelled):
            return

        # ── Replay loop  ──
        overall_start = time.perf_counter()

        while not _cancelled():
            if stop_after is not None and time.perf_counter() - overall_start >= float(stop_after):
                print("[Potion] Switching interval reached. Stopping for next potion.")
                break

            loop_start = time.perf_counter()
            pressed_keys = set()
            print("[Potion] Starting loop iteration...")

            for ev in events:
                if _cancelled(): break
                if stop_after is not None and time.perf_counter() - overall_start >= float(stop_after):
                    break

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
                            if stop_after is not None and time.perf_counter() - overall_start >= float(stop_after):
                                break
                            time.sleep(0.05)
                        rem = (sleep_ms % 50) / 1000.0
                        if rem > 0:
                            time.sleep(rem)
                    while time.perf_counter() < target_time:
                        pass

                typ = ev.get("type", "")
                try:
                    if typ == "mouse_move":
                        autoit.mouse_move(int(ev.get("x", 0)), int(ev.get("y", 0)), speed=0)
                    elif typ == "mouse_down":
                        autoit.mouse_down(ev.get("button", "left"))
                    elif typ == "mouse_up":
                        autoit.mouse_up(ev.get("button", "left"))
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

            print("[Potion] Loop iteration finished.")
            time.sleep(0.1)

    # ── SIMPLE craft mode (new Eon 1-23 crafting UI) ───────────────
    #
    # The game's Auto button has THREE states that CYCLE on every click:
    # 1) auto-add (ON, green) ->
    # 2) auto-add + auto-craft (ON+CRAFT, dark turquoise) ->
    # 3) OFF (dark neutral) -> back to 1. Clicking an already-active
    # state eventually turns it OFF, so the macro never clicks blindly:
    # the current state is classified from the calibrated
    # `potion_auto_state_region` (median color; rule-based, with the
    # captured reference colors as a fallback) and only the missing clicks
    # towards the TARGET state are performed.
    #
    # Owner note: the Auto mode works on ONE selected item only - it cannot
    # be armed on several potions at once, so the state is re-ensured after
    # EVERY potion selection.
    _POTION_AUTO_ORDER = ("off", "on", "on_craft")

    def _potion_region_mean_rgb(self, region):
        """Median RGB of a screen region (the Auto-state sampler)."""
        try:
            import pyautogui as _pg
            x, y, w, h = (int(v) for v in region)
            if w <= 0 or h <= 0:
                return None
            img = _pg.screenshot(region=(x, y, w, h)).convert("RGB")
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
            if len(region) != 4 or any(float(v) <= 0 for v in region):
                return None
            rgb = self._potion_region_mean_rgb(region)
            if rgb is None:
                return None
            return self._potion_classify_auto_rgb(rgb)
        except Exception:
            return None

    def _ensure_potion_auto_state(self, target: str) -> bool:
        """Bring the crafting Auto button to `target` ('on' or 'on_craft').

        The button CYCLES through off -> on -> on_craft on every click, so
        the number of clicks is derived from the DETECTED current state and
        every click is verified afterwards. An unknown current state is
        never clicked blindly (that could disable the user's auto-add)."""
        try:
            target = str(target or "on").strip().lower()
            if target not in self._POTION_AUTO_ORDER:
                target = "on"
            auto_btn = self.config.get("potion_auto_add_button",
                                       self.config.get("potion_auto_button", [0, 0]))
            if not auto_btn or int(auto_btn[0] or 0) <= 0:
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
            clicks = (self._POTION_AUTO_ORDER.index(target)
                      - self._POTION_AUTO_ORDER.index(state)) % 3
            for _ in range(max(1, clicks)):
                self.Global_MouseClick(int(auto_btn[0]), int(auto_btn[1]))
                time.sleep(0.6)
                new_state = self._potion_auto_state()
                if new_state == target:
                    return True
                if new_state is None or new_state == state:
                    # The click did not move the state as expected - stop
                    # before the button cycles somewhere unintended.
                    self.append_log(
                        f"[Potion] Auto state did not move to '{target}' as expected "
                        f"(now: {new_state}) - stopping Auto management for safety.")
                    return False
                state = new_state
            return self._potion_auto_state() == target
        except Exception as e:
            try:
                self.error_logging(e, "ensure_potion_auto_state")
            except Exception:
                pass
            return False

    def _potion_simple_session(self, potion_name: str, duration=None, cancelled=None,
                               manage_flag: bool = True) -> None:
        """One SIMPLE crafting session: prep -> Auto state -> Add Everything + Craft loop.

        Works for BOTH Auto states the user may target: with plain auto-add
        the clicks do the crafting, and on top of ON+AUTOCRAFT they are
        harmless (: keep cycling anyway). `manage_flag=False`
        lets a caller (the scheduled session) own _potion_thread_active so
        the exclusivity also covers the walk to/from the station."""
        def _cancelled():
            if callable(cancelled) and cancelled():
                return True
            return (
                not self.detection_running
                or not getattr(self, "enable_potion_crafting_var", None)
                or not self.enable_potion_crafting_var.get()
                or self.is_fishing_mode_enabled()
            )

        try:
            if manage_flag:
                self._potion_thread_active = True
            add_btn = self.config.get("potion_add_everything_button", [0, 0])
            craft_btn = self.config.get("potion_craft_button", [0, 0])
            cancel_btn = self.config.get("potion_add_cancel_button", [0, 0])
            if (not add_btn or int(add_btn[0] or 0) <= 0
                    or not craft_btn or int(craft_btn[0] or 0) <= 0):
                self.append_log(
                    "[Potion] SIMPLE mode needs the 'Add Everything' and 'Craft' "
                    "button calibrations (Calibration -> Potion Crafting).")
                return
            try:
                add_wait = max(0.3, float(self.config.get("potion_add_wait", "1.0") or 1.0))
            except (TypeError, ValueError):
                add_wait = 1.0
            try:
                craft_wait = max(1.0, float(self.config.get("potion_craft_wait", "4.0") or 4.0))
            except (TypeError, ValueError):
                craft_wait = 4.0

            print(f"[Potion] SIMPLE session for {potion_name} starting")
            if not self._potion_prep_sequence(potion_name, _cancelled):
                return
            self._ensure_potion_auto_state(
                str(self.config.get("potion_auto_target_state", "on") or "on"))

            session_start = time.perf_counter()
            cycle = 0
            while not _cancelled():
                if duration is not None and time.perf_counter() - session_start >= float(duration):
                    print("[Potion] Session duration reached.")
                    break
                cycle += 1
                self.Global_MouseClick(int(add_btn[0]), int(add_btn[1]))
                time.sleep(add_wait)
                # The game asks to confirm the addition - the panel stays open
                # over the Craft button, so it has to be closed again first.
                if cancel_btn and int(cancel_btn[0] or 0) > 0:
                    self.Global_MouseClick(int(cancel_btn[0]), int(cancel_btn[1]))
                    time.sleep(add_wait)
                self.Global_MouseClick(int(craft_btn[0]), int(craft_btn[1]))
                time.sleep(craft_wait)
                if cycle % 10 == 1:
                    print(f"[Potion] SIMPLE: {cycle} craft cycle(s) done for {potion_name}")
                # Periodic Auto-state re-check: the state must never silently
                # drift (one stray click disables auto-add entirely).
                if cycle % 10 == 0:
                    if self._potion_auto_state() not in (
                            None, str(self.config.get("potion_auto_target_state", "on") or "on")):
                        self._ensure_potion_auto_state(
                            str(self.config.get("potion_auto_target_state", "on") or "on"))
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

    def _potion_partial_session(self) -> None:
        """Scheduled visit: walk to the station (paths/potion_station.json),
        craft for potion_partial_duration_min, then reset the character to
        return to spawn (no walk back recorded)."""
        def _cancelled():
            return (
                not self.detection_running
                or not getattr(self, "enable_potion_crafting_var", None)
                or not self.enable_potion_crafting_var.get()
                or self.is_fishing_mode_enabled()
                or bool(getattr(self, "reconnecting_state", False))
            )
        try:
            # The session starts with movement input from the island.
            if not self._game_ready_for_actions():
                self.append_log("[Potion] Scheduled session skipped: client is not in the game.")
                return
            potion_name = str(self.config.get("potion_simple_name", "") or "").strip()
            if not potion_name:
                file_name = self.config.get("selected_potion_file", "").strip()
                potion_name = os.path.splitext(os.path.basename(file_name))[0] if file_name else ""
            if not potion_name:
                self.append_log("[Potion] Scheduled session skipped: no potion name set.")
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
            self._potion_thread_active = True
            try:
                non_vip_now = bool(self.config.get("non_vip_movement_path", False))
                try:
                    from .fishing import NON_VIP_WALK_SPEED_MULTIPLIER as _nv
                    _nv = float(_nv)
                except Exception:
                    _nv = 1.22

                def _walk_mult(meta):
                    # Custom paths carry a walk-speed stamp (recorded_nonvip):
                    # play back exactly as recorded in the same mode, stretch /
                    # compress only on a mismatch (same as Memory Match).
                    base = _nv if non_vip_now else 1.0
                    if meta is not None:
                        try:
                            from .custom_path_manager import resolve_walk_multiplier
                            eff = resolve_walk_multiplier(meta, non_vip_now)
                            if eff is not None:
                                base = eff
                        except Exception:
                            pass
                        try:
                            # Per-path timing tweak (meta.speed_multiplier, also
                            # editable in the JSON): >1 stretches (slower walk),
                            # <1 compresses (faster walk). Same direction the
                            # other path players use.
                            sm = float(meta.get("speed_multiplier", 1.0) or 1.0)
                            if sm > 0.0:
                                base *= sm
                        except Exception:
                            pass
                    return base

                from .mixin_memory_match import _replay_walk_path
                # Same deterministic prelude as every other path feature
                # (Memory Match / Quest Board): reset the character so the
                # recorded walk starts from spawn, close leftover UI and
                # align the camera. Without it the path replayed from
                # wherever the character happened to stand (fishing, obby,
                # merchant...) and missed the crafting station.
                if not self._feature_walk_prelude("PotionStation"):
                    return
                self.activate_roblox_window()
                time.sleep(0.3)
                self.append_log("[Potion] Walking to the crafting station (scheduled session).")
                _replay_walk_path(station, self._sleep_with_cancel, lambda: not _cancelled(),
                                  lambda: True, _walk_mult(station_meta))
                if _cancelled():
                    return
                craft_mode = str(self.config.get("potion_craft_mode", "recording") or "recording")
                recipe_file = str(self.config.get("selected_potion_file", "") or "").strip()
                if craft_mode != "simple" and recipe_file and recipe_file.lower() != "none":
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
                if not _cancelled():
                    # No walk back needed — a character reset returns to spawn.
                    self.append_log("[Potion] Resetting character (back to spawn).")
                    try:
                        from .fishing import _run_respawn_sequence
                        _run_respawn_sequence(
                            sleep_interruptible=self._sleep_with_cancel,
                            should_continue=lambda: not _cancelled(),
                            can_run=lambda: True,
                            activate_roblox_cb=self.activate_roblox_window,
                        )
                    except Exception as e:
                        try:
                            self.error_logging(e, "potion_partial_reset")
                        except Exception:
                            pass
            finally:
                self._potion_thread_active = False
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
                if (not getattr(self, "enable_potion_crafting_var", None)
                        or not self.enable_potion_crafting_var.get()
                        or str(self.config.get("potion_occupancy", "full") or "full") != "partial"):
                    time.sleep(10)
                    continue
                if self.is_fishing_mode_enabled() or getattr(self, "reconnecting_state", False):
                    time.sleep(10)
                    continue
                if self._macro_busy_reason():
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
                last_run = time.time()
                self.append_log("[Potion] Scheduled crafting session starting.")
                self._action_scheduler.enqueue_action(
                    self._potion_partial_session, name="potion:partial_session", priority=4)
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
                        if not getattr(self, "enable_potion_crafting_var", None) or not self.enable_potion_crafting_var.get():
                            time.sleep(1)
                            continue

                        if (self._macro_busy_reason() or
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
                            self._potion_simple_session(potion_name)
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
                            while self.detection_running and self.enable_potion_crafting_var.get() and self._potion_gen == my_gen:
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
                                    self._potion_simple_session(
                                        potion_name,
                                        duration=interval,
                                        cancelled=lambda: (
                                            not self.detection_running
                                            or not getattr(self, "enable_potion_crafting_var", None)
                                            or not self.enable_potion_crafting_var.get()
                                            or not bool(self.config.get("enable_potion_switching", False))
                                            or self.is_fishing_mode_enabled()
                                        ),
                                    )
                                else:
                                    print(f"[Potion] Starting Auto Craft: {target_file} (Index: {current_index})")
                                    self._potion_thread_launcher(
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
                            self._potion_thread_launcher(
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
                                       callback=lambda region: self.update_coordinates(config_key, region, coord_vars))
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
                "- Share link: https://www.roblox.com/share?code=1234567899abcdefxyz&type=Server\n"
                "- Private server code link: https://www.roblox.com/games/15532962292/Sols-RNG?privateServerLinkCode=xxxxxxxx"
            )
            return

        self.save_config()

    def validate_private_server_link(self, link):
        try:
            from urllib.parse import parse_qs, urlparse

            raw_link = str(link or "").strip()
            if not raw_link:
                return False

            # Backward compatible support for old raw PS-code format
            if re.search(r"privateserverlinkcode=", raw_link, flags=re.IGNORECASE):
                return True

            parsed = urlparse(raw_link)
            if parsed.scheme not in ("http", "https"):
                return False

            host = (parsed.netloc or "").lower()
            if host not in ("roblox.com", "www.roblox.com"):
                return False

            path = parsed.path or ""
            query = parse_qs(parsed.query)
            query_ci = {str(k).strip().lower(): v for k, v in query.items()}

            # Private-server-code links
            if query_ci.get("privateserverlinkcode") and str(query_ci["privateserverlinkcode"][0]).strip():
                return True

            # Share links
            if path.startswith("/share"):
                has_code = bool(query_ci.get("code") and str(query_ci["code"][0]).strip())
                link_type = str(query_ci.get("type", [""])[0]).strip().lower()
                return has_code and link_type in ("", "server")

            return False
        except Exception:
            return False

    def _build_reconnect_deep_links(self, link):
        try:
            from urllib.parse import parse_qs, quote, urlparse

            raw_link = str(link or "").strip()
            if not raw_link:
                return []

            parsed = urlparse(raw_link)
            query = parse_qs(parsed.query)
            query_ci = {str(k).strip().lower(): v for k, v in query.items()}
            path = parsed.path or ""
            is_roblox_protocol = parsed.scheme.lower() == "roblox"
            path_l = path.lower()
            raw_l = raw_link.lower()

            # roblox://placeID=...&linkCode=... does not parse query normally
            raw_place_match = re.search(r"placeID=(\d+)", raw_link, flags=re.IGNORECASE)
            raw_place_id = raw_place_match.group(1) if raw_place_match else ""

            place_match = re.search(r"/games/(\d+)", path, flags=re.IGNORECASE)
            place_id = place_match.group(1) if place_match else (raw_place_id or "15532962292")

            link_code = ""
            source_type = ""
            if query_ci.get("privateserverlinkcode"):
                link_code = str(query_ci["privateserverlinkcode"][0]).strip()
                source_type = "private"
            elif query_ci.get("linkcode"):
                link_code = str(query_ci["linkcode"][0]).strip()
                source_type = "private"
            elif query_ci.get("code"):
                link_type = str(query_ci.get("type", [""])[0]).strip().lower()
                if link_type in ("", "server"):
                    link_code = str(query_ci["code"][0]).strip()
                    source_type = "share"

            # Backward-compat support for old raw format:
            # Sols-RNG?privateServerLinkCode=xxxxxxxx
            if not link_code:
                m = re.search(r"privateServerLinkCode=([^&\s]+)", raw_link, flags=re.IGNORECASE)
                if m:
                    link_code = str(m.group(1)).strip()
                    source_type = "private"
            if not link_code:
                m = re.search(r"linkCode=([^&\s]+)", raw_link, flags=re.IGNORECASE)
                if m:
                    link_code = str(m.group(1)).strip()
                    source_type = "private"
            if not link_code:
                m = re.search(r"code=([^&\s]+)", raw_link, flags=re.IGNORECASE)
                if m:
                    link_code = str(m.group(1)).strip()
                    if "navigation/share_links" in raw_l or path_l.startswith("/share"):
                        source_type = "share"

            # Keep explicit roblox:// input as the first launch candidate.
            candidates = []
            if is_roblox_protocol:
                candidates.append(raw_link)

            if not link_code:
                return candidates

            encoded_code = quote(link_code, safe="")
            share_deep_link = f"roblox://navigation/share_links?code={encoded_code}&type=Server"
            private_deep_link = f"roblox://placeID={place_id}&linkCode={encoded_code}"
            if source_type == "private":
                candidates.extend([private_deep_link, share_deep_link])
            else:
                candidates.extend([share_deep_link, private_deep_link])

            deduped = []
            for candidate in candidates:
                if candidate not in deduped:
                    deduped.append(candidate)
            return deduped
        except Exception:
            return []

    # ── Reconnect policy (v2) ────────────────────────────────────────────
    # After a disconnect the game's OWN auto-rejoin (its automatic Start press)
    # gets a full two-minute window. Only when no successful join happened does the macro run its reconnect cycle, and
    # that cycle NEVER starts without a verified internet connection: no
    # internet -> macro OFF with a background connection watcher that starts
    # the macro and rejoins once the line is stable again.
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
    OFFLINE_STABLE_DELAY = 10.0      # gap between the quality probe rounds
    IN_GAME_PROBE_INTERVAL = 20.0    # client-state scan cadence while the client runs
    IN_GAME_START_GRACE = 180.0      # load + Start window after start / rejoin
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

    def _wait_for_self_rejoin(self, window_seconds=None) -> bool:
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
            log_file = getattr(self, "_disconnect_log_file", None)
            offset = int(getattr(self, "_disconnect_line_offset", 0) or 0)
            if not log_file or not os.path.exists(log_file):
                return False
            deadline = time.time() + float(window_seconds or self.REJOIN_WAIT_SECONDS)
            announced = False
            while self.detection_running and time.time() < deadline:
                try:
                    with open(log_file, "rb") as f:
                        f.seek(offset)
                        data = f.read()
                except OSError:
                    data = b""
                text = data.decode("utf-8", errors="ignore").lower()
                # the equipped-aura RPC: the game is fully loaded again
                if '"state":"equipped' in text:
                    self._consume_disconnect_tail(offset, len(data))
                    return True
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
                time.sleep(self.REJOIN_POLL_SECONDS)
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
            from .base_support import is_network_available
            return bool(is_network_available(
                rounds=2, delay=4.0, require_roblox=True, min_hosts=2, timeout=6))
        except Exception:
            return True

    def _internet_stable(self) -> bool:
        """Connection-quality check used before trusting a restored line:
        three successful probe rounds with a gap between them."""
        try:
            from .base_support import is_network_available
            return bool(is_network_available(
                rounds=3, delay=self.OFFLINE_STABLE_DELAY,
                require_roblox=True, min_hosts=2, timeout=6))
        except Exception:
            return False

    def _enter_offline_mode(self, reason=None):
        """Park the macro until the internet is usable again.

        The macro stays logically "started" (the panel keeps the Stop button,
        F2 cancels the wait); only the detection loops are suspended. Nothing
        is sent to Discord here on purpose — the line is down, so a webhook
        cannot leave the machine and every attempt costs a full connection
        timeout. The outage is reported when the connection returns."""
        try:
            if getattr(self, "_offline_watch_active", False):
                return
            self._offline_watch_active = True
            self._offline_since_ts = time.time()
            # A fresh event per outage: a previous watcher's cleanup must not
            # erase a cancel that belongs to this wait.
            self._offline_cancel = threading.Event()
            # Keep the reconnect gate closed until detection has actually
            # stopped. Clearing it here left every feature unblocked for the
            # whole offline webhook retry (Discord timeouts made that ~150 s
            # on 2026-10-29) and Anti-AFK jumped into the disconnected menu.
            self.reconnecting_state = True
            self._reconnect_in_progress = False
            msg = reason or "Internet connection is down - macro paused."
            self.append_log(f"[Offline] {msg}")
            self.append_log(
                "[Offline] Discord notification skipped - no connection. "
                "The outage will be reported when the internet comes back.")
            self.set_title_threadsafe(f"EndSol Macro {current_ver} (Offline - waiting for internet)")
            threading.Thread(
                target=self._offline_network_watch_loop, name="OfflineNetWatch", daemon=True
            ).start()
        except Exception as e:
            self.error_logging(e, "_enter_offline_mode")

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
        self.append_log("[Offline] Internet is back and verified stable - starting the macro and rejoining the game.")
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
            self.send_webhook_status(
                f"Internet is back.{detail} Starting the macro and rejoining the game.",
                color=0x4aff65)
        except Exception:
            pass
        self._offline_since_ts = None

    def _offline_network_watch_loop(self):
        try:
            # Stop the macro cleanly first; this watcher deliberately lives
            # outside the detection thread list and keeps polling.
            try:
                self.stop_detection()
            except Exception:
                pass
            # Detection is off, so the reconnect gate can drop: the watcher
            # owns the client from here and _restart_after_offline raises the
            # gate again before the relaunch.
            self.reconnecting_state = False
            while not getattr(self, "detection_running", False):
                if self._offline_cancel.is_set():
                    # cancel_offline_wait() already logged the user action;
                    # only an externally raised cancel needs its own line.
                    if getattr(self, "_offline_watch_active", False):
                        self.append_log("[Offline] Stopped by the user while waiting for the internet.")
                    return
                if self._internet_stable():
                    self._report_offline_restored()
                    if self._restart_after_offline():
                        return
                    if getattr(self, "_offline_watch_retry", False):
                        # the line died again during the rejoin - park and
                        # keep watching instead of leaving the macro stopped
                        self._offline_watch_retry = False
                        continue
                    return
                for _ in range(int(self.OFFLINE_POLL_SECONDS)):
                    if self._offline_cancel.is_set():
                        break
                    if getattr(self, "detection_running", False):
                        break  # the user started the macro manually
                    time.sleep(1)
        except Exception as e:
            self.error_logging(e, "_offline_network_watch_loop")
        finally:
            self._offline_watch_active = False
            self._offline_since_ts = None

    def _restart_after_offline(self):
        """The line is back: start the macro first, then walk into the game
        again through the reconnect cycle."""
        # Detection runs during the relaunch so the tracker/UI stay alive,
        # but features must stay blocked until the cycle confirms the game -
        # otherwise anti-AFK, items and fishing click into the menu.
        self._join_pending = True
        self.reconnecting_state = True
        try:
            # The offline watcher is the only caller allowed to start while
            # the wait is active (see start_detection).
            self._offline_restart_allowed = True
            self.start_detection()
        except Exception as e:
            self.error_logging(e, "_restart_after_offline: start_detection")
            self._join_pending = False
            return
        finally:
            self._offline_restart_allowed = False
        if not getattr(self, "detection_running", False):
            self._join_pending = False
            return
        time.sleep(3.0)
        try:
            ok = self._run_reconnect_cycle()
        except Exception as e:
            self.error_logging(e, "_restart_after_offline: reconnect cycle")
            ok = False
        self._join_pending = False
        if ok:
            return True
        if getattr(self, "_offline_watch_active", False) and not self._network_ready_for_reconnect():
            # The line died again while the client was being closed/relaunched.
            # Hand control back to the watcher instead of stopping the macro
            # until the user notices it.
            self.append_log(
                "[Offline] The connection dropped again during the rejoin - "
                "waiting for a stable line before trying again.")
            self._offline_watch_retry = True
            try:
                self.stop_detection()
            except Exception:
                pass
            return False
        if not ok:
            # The cycle gave up. Do not pretend the macro is running: every
            # feature would click into the main menu (fishing included).
            self.append_log(
                "[Offline] The macro could not rejoin the game automatically - "
                "stopping instead of running blind.")
            try:
                self.send_webhook_status(
                    "Internet is back, but the game could not be rejoined. "
                    "The macro was stopped - use Auto Reconnect or start it again.",
                    color=0xff0000)
            except Exception:
                pass
            try:
                self.stop_detection()
            except Exception:
                pass
        return False

    def _run_reconnect_cycle(self, current_attempt=1) -> bool:
        """Close the Roblox window, wait 30 seconds, start the deep link again
        and get into the game through the Start button.

        Returns True when the game was reached. Only call this with a verified
        connection — every attempt checks the network again first and parks in
        offline mode if the line died mid-cycle."""
        if getattr(self, "_reconnect_in_progress", False):
            return False
        self._reconnect_in_progress = True
        # The whole close-wait-relaunch window is a reconnect: features must
        # not click into the menu while the client is closed or loading.
        self.reconnecting_state = True
        try:
            private_server_link = self.config.get("private_server_link")
            reconnect_deep_links = self._build_reconnect_deep_links(private_server_link)
            if not reconnect_deep_links:
                self.append_log(
                    "[Reconnect] No private server link configured - cannot relaunch Roblox automatically.")
                return False
            max_retries = 4
            attempt = current_attempt
            for attempt in range(current_attempt, max_retries + 1):
                if not self.detection_running:
                    break
                if not self._network_ready_for_reconnect():
                    self._enter_offline_mode("Internet connection lost during the reconnect cycle.")
                    return False
                # A relaunch while the old client lives makes the deep link
                # reuse it: no new log, Start-click into the old session.
                # MI mode kills the main only, so secondaries don't count.
                mi_mode = bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False))
                old_main_pid = self._farmed_main_pid() if mi_mode else None
                self.terminate_roblox_processes()
                # MI with no farmed client running: nothing of ours to close,
                # and other accounts' windows must not hold the close wait.
                if not (mi_mode and old_main_pid is None):
                    close_deadline = time.time() + 15.0
                    while self.detection_running and time.time() < close_deadline:
                        if not self._main_client_alive(old_main_pid):
                            break
                        time.sleep(0.5)
                    if self._main_client_alive(old_main_pid):
                        self.append_log(
                            "[Reconnect] The old Roblox client is still running after the close request - retrying.")
                        continue
                self.append_log("[Reconnect] Roblox client closed. Relaunching in 30 seconds.")
                # Closing the client and instantly relaunching races the old
                # instance's shutdown — the game asked for a 30s breather.
                time.sleep(self.RECONNECT_CLOSE_DELAY)
                if not self._network_ready_for_reconnect():
                    self._enter_offline_mode("Internet connection was lost while waiting to relaunch Roblox.")
                    return False
                self.send_webhook_status(f"Reconnecting to your server. hold on bro", color=0xffff00)
                self.set_title_threadsafe(
                    f"""EndSol Macro {current_ver} (Reconnecting)""")
                launched = False
                launch_err = None
                # Only a log born after this moment can prove the relaunched
                # client reached the game. The previous session's log still
                # contains "Equipped" and used to be read as success.
                launch_started_at = time.time()
                for deep_link in reconnect_deep_links:
                    try:
                        os.startfile(deep_link)
                        launched = True
                        break
                    except Exception as e:
                        launch_err = e

                if not launched:
                    if launch_err is not None: self.error_logging(launch_err, "Failed to launch reconnect link")
                    time.sleep(2)
                    continue

                wait_timeout = 180
                wait_start = time.time()
                roblox_opened = False
                while time.time() - wait_start < wait_timeout:
                    if not self.detection_running: break
                    if self._main_client_window_up(old_main_pid):
                        roblox_opened = True
                        break
                    time.sleep(2)

                if roblox_opened:
                    self.send_webhook_status("Roblox opened. Loading into the games...", color=0x4aff65)
                    if not self._network_ready_for_reconnect():
                        self._enter_offline_mode(
                            "Internet connection is not stable - leaving Roblox in the menu.")
                        return False
                    # Proof of a fresh client: every launch writes a NEW log.
                    # Without one the deep link joined the old process, and
                    # clicking Start cannot succeed.
                    new_log = None
                    new_log_deadline = time.time() + 20.0
                    while self.detection_running and time.time() < new_log_deadline:
                        new_log = self.get_log_created_since(launch_started_at)
                        if new_log:
                            break
                        time.sleep(1)
                    if not new_log:
                        self.append_log(
                            "[Reconnect] No new Roblox log after the launch - the deep link reused "
                            "an old client. Retrying the relaunch.")
                        continue
                    # The log is written before the window exists. Wait for the
                    # relaunched client's window first: relaunching again while
                    # it is still booting would open a second client.
                    window_deadline = time.time() + 60.0
                    while self.detection_running and time.time() < window_deadline:
                        if self._main_client_window_up(old_main_pid):
                            break
                        time.sleep(2)
                    if not self._main_client_window_up(old_main_pid):
                        self.append_log(
                            "[Reconnect] The relaunched client did not open a window - retrying.")
                        continue
                    # The new client is up now: resolve/focus/restore the MAIN
                    # window (in MI mode the secondary windows exist already
                    # and must not be mistaken for the relaunched client).
                    if not self._ensure_roblox_window_ready():
                        self.append_log("[Reconnect] Roblox window is not usable after launch; retrying.")
                        continue
                    self.has_sent_disconnected_message = False
                    if not self.reconnect_check_start_button(new_log_since=launch_started_at):
                        # Offline mode already told the user why the macro
                        # paused; a second "stuck in menu" alert would only
                        # contradict it.
                        if not getattr(self, "_offline_watch_active", False):
                            self.send_webhook_status(
                                "Stuck in 'In Main Menu' for too long. I might reconnect bro back to server again",
                                color=0xff0000)
                        continue
                    self._resume_timer_after_reconnect()
                    self._disconnect_handled = False
                    return True
                time.sleep(1)

            if attempt >= max_retries:
                if not self.check_roblox_procs() or getattr(self, "_disconnect_handled", True):
                    self.terminate_roblox_processes()
                    self.send_webhook_status("Max retries reached but failed to rejoin the game. Macro stopped", color=0xff0000)
                    time.sleep(2)
                    self.stop_detection()
            return False
        except Exception as e:
            self.error_logging(e, "_run_reconnect_cycle")
            return False
        finally:
            self._reconnect_in_progress = False
            self._join_pending = False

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
                    new_lines = data[:cut + 1].decode("utf-8", errors="ignore").splitlines()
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

            for line in reversed(new_lines):
                low = (line or "").lower()
                if any(pat in low for pat in self._disconnect_log_patterns()):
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
                    self.append_log(f"[Disconnect] Detected client disconnect in logs: {line.strip()}")
                    self._last_disconnect_time = time.time()
                    self._disconnect_handled = True
                    self._disconnect_line_offset = self._last_position_disconnect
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
        if self._macro_busy_reason():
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

    def check_disconnect_loop(self, current_attempt=1):
        if not hasattr(self, 'has_sent_disconnected_message'):
            self.has_sent_disconnected_message = False

        while self.detection_running:
            try:
                # A reconnect cycle (possibly started by the offline watcher)
                # owns Roblox right now — keep the detector quiet.
                if getattr(self, "_reconnect_in_progress", False):
                    time.sleep(1)
                    continue

                is_process_dead = not self.check_roblox_procs()
                main_closed = False
                log_disconnect = False
                menu_stuck = False
                if not is_process_dead:
                    main_closed = self._mi_main_closed()
                    if not main_closed:
                        log_disconnect = self._check_disconnect_in_logs()
                    if not main_closed and not log_disconnect:
                        menu_stuck = self._menu_stuck_detected()

                if is_process_dead or main_closed or log_disconnect or menu_stuck:
                    if is_process_dead:
                        reason = "Roblox instance closed!"
                    elif main_closed:
                        reason = "Roblox main window closed!"
                    elif log_disconnect:
                        reason = "Disconnected from server (detected in Roblox logs)"
                    else:
                        reason = "Roblox is running but not in the game (main menu) - reconnecting."
                    self._pause_timer_for_disconnect(reason)
                    time.sleep(4.5)

                    # Phase 1 (log disconnects only): a dead process has no
                    # client that could recover, but a live client that lost
                    # the server recovers through its own auto-rejoin — give
                    # it the full two-minute window before touching anything.
                    if log_disconnect and self._wait_for_self_rejoin():
                        self.append_log("[Disconnect] Roblox client rejoined by itself - macro reconnect not needed.")
                        self._resume_timer_after_reconnect()
                        self._disconnect_handled = False
                        time.sleep(1)
                        continue

                    if self.config.get("auto_reconnect"):
                        # Phase 2: reconnect cycle — NEVER without a verified
                        # connection. No internet -> the macro stays started
                        # but parked (offline watcher), and resumes + rejoins
                        # by itself once the line is stable again.
                        if not self._network_ready_for_reconnect():
                            self._enter_offline_mode("Reconnect needed but the internet connection is down.")
                            return
                        try:
                            if not self._build_reconnect_deep_links(self.config.get("private_server_link")):
                                self.append_log(
                                    "[Reconnect] No private server link configured - "
                                    "the macro cannot rejoin automatically. Macro stopped.")
                                self.stop_detection()
                                return
                        except Exception:
                            pass
                        try:
                            cooldown = float(self.config.get("auto_reconnect_interval", "30") or 30)
                        except (ValueError, TypeError):
                            cooldown = 30.0
                        cooldown = max(10.0, cooldown)
                        # A cycle that comes back False did NOT confirm the
                        # game. Keep every feature blocked and try again
                        # instead of letting fishing/actions run in the menu.
                        cycle_ok = False
                        cycle_round = 0
                        while self.detection_running and not getattr(self, "_offline_watch_active", False):
                            cycle_round += 1
                            cycle_ok = bool(self._run_reconnect_cycle(current_attempt))
                            if cycle_ok or getattr(self, "_offline_watch_active", False):
                                break
                            if not self.detection_running:
                                break
                            self.append_log(
                                f"[Reconnect] Cycle {cycle_round} did not confirm the game - "
                                f"retrying in {int(cooldown)}s.")
                            for _ in range(int(cooldown)):
                                if not self.detection_running or getattr(self, "_offline_watch_active", False):
                                    break
                                time.sleep(1)
                        if cycle_ok:
                            time.sleep(1)
                            continue
                        return
                    else:
                        if menu_stuck or main_closed:
                            self.append_log(
                                "[Disconnect] The client is not in the game and Auto Reconnect is off - "
                                "stopping the macro instead of running blind.")
                            self.stop_detection()
                            return
                        while self.detection_running and not self.check_roblox_procs():
                            time.sleep(1)
                        if self.check_roblox_procs() and self._ensure_roblox_window_ready():
                            self._resume_timer_after_reconnect()
                            self._disconnect_handled = False
                else:
                    time.sleep(1.0)
            except Exception as e:
                self.error_logging(e, "Error in check_disconnect_loop function.")
                time.sleep(1)

    def reconnect_check_start_button(self, new_log_since=None):
        try:
            self.set_title_threadsafe(
                f"""EndSol Macro {current_ver} (Reconnecting - In Main Menu)""")
            reconnect_start_button = self.config.get("reconnect_start_button", [954, 876])

            for _ in range(10):
                if not self.detection_running: return False
                self.activate_roblox_window()
                time.sleep(0.5)

            # The client either joins right after the deep link or never
            # does. Three minutes is past the measured load time (45-130 s)
            # and short enough to relaunch before the user notices.
            deadline = time.time() + self.IN_GAME_START_GRACE
            click_interval = 4.0
            while time.time() < deadline:
                if not self.detection_running: return False

                # Check first: when the place starts the game on its own, the
                # Start click would land in the game UI instead.
                if self.reconnect_logs_state(new_log_since=new_log_since):
                    self.send_webhook_status("Clicked 'Start' button and you are in the game now!!", color=0x4aff65)
                    print("Game has started, exiting click loop.")
                    self.detection_running = True
                    self.set_title_threadsafe(f"""EndSol Macro {current_ver} (Running)""")
                    return True  # weii joins!!!!!!!!!!

                self.activate_roblox_window()
                time.sleep(0.3)
                self.Global_MouseClick(reconnect_start_button[0], reconnect_start_button[1])
                time.sleep(click_interval)

            self.append_log(
                f"Timed out waiting for the in-game state (\"state\":\"Equipped\") after "
                f"{int(self.IN_GAME_START_GRACE)}s.")
            # A client that never reached the game is usually a dead line,
            # not a dead client: verify the connection before relaunching it.
            if not self._network_ready_for_reconnect():
                self._enter_offline_mode(
                    "Could not join the game and the internet connection is down.")
            return False

        except Exception as e:
            self.error_logging(e, "Error in reconnect_check_start_button function.")

        return False

    def reconnect_logs_state(self, new_log_since=None):
        try:
            if new_log_since:
                # The relaunch's own log only. get_latest_log_file can still
                # point at the previous session while the new client boots.
                log_file_path = self.get_log_created_since(new_log_since)
            else:
                log_file_path = self.get_latest_log_file()
            if not log_file_path or not os.path.exists(log_file_path):
                return False

            # Every Roblox launch creates a NEW .log file, so an offset makes
            # no sense here — the whole current file is read.
            with open(log_file_path, "rb") as f:
                data = f.read()
            lines = data.decode("utf-8", errors="ignore").splitlines()

            for line in reversed(lines):
                low = (line or "").lower()
                # "state":"Equipped" (setrichpresence) appears ONLY after the
                # Start button was pressed. It is the reliable marker of a
                # real transition into the game.
                if re.search(r'"state":"Equipped', line):
                    return True
                # "Entered play session." is the entry into the place BEFORE
                # Start is pressed and is NOT proof of a successful Start
                # click, so it is not used here. The same goes for
                # "[FLog::SessionTransitionFSM] Entered play session.".

        except Exception as e:
            self.error_logging(e, "Error in reconnect_logs_state function.")

        return False

    def _pause_timer_for_disconnect(self, reason=None):
        try:
            if not getattr(self, "timer_paused_by_disconnect", False):
                if self.start_time:
                    now = datetime.now()
                    elapsed = int((now - self.start_time).total_seconds())
                    self.saved_session += elapsed
                    self.start_time = None
                self.timer_paused_by_disconnect = True
                self.pause_reason = reason
            self.reconnecting_state = True
            self.set_title_threadsafe(
                f"""EndSol Macro {current_ver} (Roblox Disconnected :c )""")
            if reason and not getattr(self, 'has_sent_disconnected_message', False):
                try:
                    self.send_webhook_status(reason, color=0xff0000)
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
            return self.check_roblox_procs(force=True)

    def _pid_identity(self, pid) -> tuple[str, str]:
        """(userid, username) named in that PID's own client log."""
        try:
            from . import multi_instance as _mi
            mapped = _mi._map_logs_to_pids([int(pid)]) or {}
            return _mi._log_identity(mapped.get(int(pid)) or "")
        except Exception:
            return "", ""

    def _farmed_main_pid(self):
        """MI: PID of the farmed account's client, None when it is not running.

        get_main_pid() falls back to another account's window once ours is
        gone; that fallback must never be closed or waited on.
        """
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
                if multi_instance.identity_matches(uid, name, target_uid, target_name) is False:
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
            return True

    def terminate_roblox_processes(self):
        try:
            # Multi-instance mode: kill ONLY the main window's process so the
            # secondary windows survive a reconnect / fishing failsafe. After
            # the main client relaunches, its fresh log makes it the newest
            # log again and get_main_pid() re-resolves it automatically.
            main_pid = None
            try:
                if bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
                    from . import multi_instance
                    main_pid = multi_instance.get_main_pid()
            except Exception:
                main_pid = None
            if main_pid:
                try:
                    proc = psutil.Process(int(main_pid))
                    # get_main_pid() falls back to the newest window when the
                    # main account has no client. Killing that fallback closes
                    # a secondary account's window, so a resolved PID whose
                    # own log belongs to another account (userid) is left alone.
                    farm = str((getattr(self, "config", {}) or {}).get(
                        "roblox_username", "") or "").strip().lower()
                    if farm:
                        from . import multi_instance as _mi
                        target_uid, target_name = _mi.get_configured_identity()
                        uid, name = self._pid_identity(main_pid)
                        owner = name or _mi.account_name_for_userid(uid)
                        if _mi.identity_matches(uid, name, target_uid, target_name) is False:
                            owner = owner or f"userid {uid or '?'}"
                            print(f"terminate_roblox_processes: PID {main_pid} is {owner}, not @{farm} - spared")
                            self.append_log(
                                f"[Roblox kill] Main window PID {main_pid} belongs to {owner}, "
                                f"not @{farm} - left running.")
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
                    if not is_target:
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
            search_bar = self.config.get("search_bar", [855, 358])
            inventory_menu = self.config.get("inventory_menu", [36, 535])
            items_tab = self.config.get("items_tab", [1272, 329])
            inventory_close_button = self.config.get("inventory_close_button", [1418, 298])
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
                screenshot_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "EndSolMacro", "images")
                os.makedirs(screenshot_dir, exist_ok=True)
                filename = os.path.join(screenshot_dir, f"inventory_screenshot_{int(time.time())}.png")
                img = pyautogui.screenshot()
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

    # How often the pre-action window guard may run its probe at all. The
    # probe is a few cheap win32 calls, but there is no reason to repeat it
    # on every single click of a long sequence.
    _PREACTION_CHECK_INTERVAL = 10.0

    def _ensure_main_window_before_action(self, force: bool = False):
        """Guard for the MAIN Roblox window: focus + geometry must be
        correct before actions on the main window - with AND without
        multiple-instance mode.

        THROTTLED: the full probe (window enum + geometry) runs at most once
        per _PREACTION_CHECK_INTERVAL seconds; `force=True` (once per
        feature session, e.g. Memory Match cycle start) bypasses the
        throttle. The repair path (restore / focus / maximize / fullscreen)
        only runs when the window is actually wrong. Never raises."""
        try:
            now = time.time()
            if not force and now - getattr(self, "_preaction_last_check", 0.0) < self._PREACTION_CHECK_INTERVAL:
                return
            self._preaction_last_check = now
            hwnds = self._find_roblox_hwnds()
            if not hwnds:
                return
            hwnd = self._preferred_main_hwnd(hwnds)
            if hwnd is None:
                return
            if (win32gui.GetForegroundWindow() == hwnd
                    and not win32gui.IsIconic(hwnd)
                    and self._window_geometry_ready(hwnd)):
                return
            self.ensure_roblox_window_state(reason="pre-action check")
        except Exception:
            pass

    def Global_MouseClick(self, x, y, click=1):
        try:
            self._ensure_main_window_before_action()
        except Exception:
            pass
        time.sleep(0.335)
        autoit.mouse_click("left", x, y, click, speed=3)

    def use_portable_crack(self):
        try:
            self._action_scheduler.enqueue_action(self._teleport_crack_impl, name="teleport_crack", priority=8)
        except Exception:
            try:
                self._teleport_crack_impl()
            except Exception:
                pass

    def _teleport_crack_impl(self, ignore_eden=False):
        self._portable_crack_running = True
        fishing_override = bool(getattr(self, "_fishing_br_sc_override", False))
        try:
            def _cancelled():
                if fishing_override:
                    return (
                        not self.detection_running
                        or self.reconnecting_state
                    )
                return (
                    not self.detection_running
                    or self.reconnecting_state
                    or self.auto_pop_state
                    or self.on_auto_merchant_state
                    or (self.is_fishing_mode_enabled() if ignore_eden else self._is_fishing_blocked())
                    or self.config.get("enable_potion_crafting")
                    or ((not ignore_eden and getattr(self, "_eden_running", False)) or getattr(self, "_potion_thread_active", False))
                    or (getattr(self, "enable_potion_crafting_var", None) and self.enable_potion_crafting_var.get())
                )

            def _do_sleep(seconds):
                if fishing_override or ignore_eden:
                    time.sleep(max(0.0, seconds))
                    return not _cancelled()
                return self._sleep_with_cancel(seconds)

            if _cancelled(): return
            # The crack is used from the inventory UI - only reachable in game.
            if not self._game_ready_for_actions(): return
            if not _do_sleep(1.3): return

            inventory_click_delay = int(self.config.get("inventory_click_delay", "0")) / 1000.0
            inventory_menu = self.config.get("inventory_menu", [36, 535])
            items_tab = self.config.get("items_tab", [1272, 329])
            search_bar = self.config.get("search_bar", [855, 358])
            first_item_slot = self.config.get("first_item_inventory_slot_pos", [845, 460])
            amount_box = self.config.get("amount_box", [594, 570])
            use_button = self.config.get("use_button", [710, 573])
            inventory_close_button = self.config.get("inventory_close_button", [1418, 298])

            for _ in range(3):
                if _cancelled(): return
                self.activate_roblox_window()
                if not _do_sleep(0.15): return

            self.append_log("Using Portable Crack")

            self.Global_MouseClick(inventory_menu[0], inventory_menu[1])
            if not _do_sleep(0.2 + inventory_click_delay): return
            self.Global_MouseClick(items_tab[0], items_tab[1])
            if not _do_sleep(0.23): return
            self.Global_MouseClick(items_tab[0], items_tab[1])
            if not _do_sleep(0.23): return
            self.Global_MouseClick(search_bar[0], search_bar[1])
            if not _do_sleep(0.2 + inventory_click_delay): return
            if _cancelled(): return

            self.Global_MouseClick(search_bar[0], search_bar[1])
            if not _do_sleep(0.23): return
            self.Global_MouseClick(search_bar[0], search_bar[1])
            if not _do_sleep(0.23): return
            self.Global_MouseClick(search_bar[0], search_bar[1])
            if not _do_sleep(0.2 + inventory_click_delay): return
            if _cancelled(): return
            self._safe_type_text("crack")
            if not _do_sleep(0.4 + inventory_click_delay): return
            self.Global_MouseClick(first_item_slot[0], first_item_slot[1])
            if not _do_sleep(0.4 + inventory_click_delay): return
            try:
                if not self._ocr_first_slot_matches("crack"):
                    self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
                    _do_sleep(0.15 + inventory_click_delay)
                    return
            except Exception:
                pass
            self.Global_MouseClick(first_item_slot[0], first_item_slot[1])
            if not _do_sleep(0.4 + inventory_click_delay): return
            self.Global_MouseClick(first_item_slot[0], first_item_slot[1])
            if not _do_sleep(0.3 + inventory_click_delay): return

            if _cancelled(): return
            self.Global_MouseClick(amount_box[0], amount_box[1])
            if not _do_sleep(0.16 + inventory_click_delay): return
            autoit.send("^{a}")
            if not _do_sleep(0.13 + inventory_click_delay): return
            autoit.send("{BACKSPACE}")
            if not _do_sleep(0.13 + inventory_click_delay): return
            self._safe_type_text('1')
            if not _do_sleep(0.13 + inventory_click_delay): return

            if _cancelled(): return
            self.Global_MouseClick(use_button[0], use_button[1])
            if not _do_sleep(0.22 + inventory_click_delay): return

            if _cancelled(): return
            self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
            _do_sleep(0.22 + inventory_click_delay)

        except Exception as e:
            self.error_logging(e, "Error in _teleport_crack_impl function.")
        finally:
            self._portable_crack_running = False

    def br_sc_blocked_reason(self, fishing_override=False):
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
            if self.current_biome in ("GLITCHED", "DREAMSPACE", "CYBERSPACE"):
                return f"biome {self.current_biome}"
            if self.current_biome in self.config.get("disabled_biomes_br_sc", []):
                return f"biome {self.current_biome} disabled"
            if not fishing_override:
                if self.auto_pop_state:
                    return "auto pop running"
                if self.on_auto_merchant_state:
                    return "merchant running"
                if self._is_fishing_blocked():
                    return "fishing active"
                if self.config.get("enable_potion_crafting"):
                    return "potion crafting"
                if getattr(self, "enable_potion_crafting_var", None) and self.enable_potion_crafting_var.get():
                    return "potion crafting"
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
                        if _scheduler._action_active.is_set():
                            return "scheduled action running"
                    except Exception:
                        pass
            return None
        except Exception:
            return None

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

    def _use_br_sc_impl(self, item_name):
        self._br_sc_running = True
        fishing_override = bool(getattr(self, "_fishing_br_sc_override", False))
        _inventory_opened = False
        try:
            # Single source of truth: same conditions as the item scheduler's
            # pre-check (br_sc_blocked_reason), so state cannot drift apart.
            def _cancelled():
                return self.br_sc_blocked_reason(fishing_override) is not None

            # When called from fishing loop
            def _do_sleep(seconds):
                if fishing_override:
                    time.sleep(max(0.0, seconds))
                    return not _cancelled()
                return self._sleep_with_cancel(seconds)

            if _cancelled():
                return
            if not _do_sleep(1.3):
                return

            inventory_click_delay = int(self.config.get("inventory_click_delay", "0")) / 1000.0
            inventory_menu = self.config.get("inventory_menu", [36, 535])
            items_tab = self.config.get("items_tab", [1272, 329])
            search_bar = self.config.get("search_bar", [855, 358])
            first_item_slot = self.config.get("first_item_inventory_slot_pos", [845, 460])
            amount_box = self.config.get("amount_box", [594, 570])
            use_button = self.config.get("use_button", [710, 573])
            inventory_close_button = self.config.get("inventory_close_button", [1418, 298])

            for _ in range(5):
                if _cancelled():
                    return
                self.activate_roblox_window()
                if not _do_sleep(0.15):
                    return

            print(f"Using {item_name.capitalize()}")

            self.Global_MouseClick(inventory_menu[0], inventory_menu[1])
            _inventory_opened = True
            if not _do_sleep(0.2 + inventory_click_delay):
                return
            self.Global_MouseClick(items_tab[0], items_tab[1])
            if not _do_sleep(0.23):
                return
            self.Global_MouseClick(items_tab[0], items_tab[1])
            if not _do_sleep(0.23):
                return
            self.Global_MouseClick(search_bar[0], search_bar[1])
            if not _do_sleep(0.2 + inventory_click_delay):
                return
            if _cancelled():
                return

            self.Global_MouseClick(search_bar[0], search_bar[1])
            if not _do_sleep(0.23):
                return
            self.Global_MouseClick(search_bar[0], search_bar[1])
            if not _do_sleep(0.23):
                return
            self.Global_MouseClick(search_bar[0], search_bar[1])
            if not _do_sleep(0.2 + inventory_click_delay):
                return
            if _cancelled():
                return
            self._safe_type_text(item_name)
            if not _do_sleep(0.4 + inventory_click_delay):
                return
            self.Global_MouseClick(first_item_slot[0], first_item_slot[1])
            if not _do_sleep(0.4 + inventory_click_delay):
                return
            try:
                if not self._ocr_first_slot_matches(item_name):
                    inventory_close_button = self.config.get("inventory_close_button", [1418, 298])
                    self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
                    _do_sleep(0.15 + inventory_click_delay)
                    return
            except Exception:
                pass
            self.Global_MouseClick(first_item_slot[0], first_item_slot[1])
            if not _do_sleep(0.4 + inventory_click_delay):
                return
            self.Global_MouseClick(first_item_slot[0], first_item_slot[1])
            if not _do_sleep(0.3 + inventory_click_delay):
                return
            if _cancelled():
                return
            self.Global_MouseClick(amount_box[0], amount_box[1])
            if not _do_sleep(0.16 + inventory_click_delay):
                return
            autoit.send("^{a}")
            if not _do_sleep(0.13 + inventory_click_delay):
                return
            autoit.send("{BACKSPACE}")
            if not _do_sleep(0.13 + inventory_click_delay):
                return
            self._safe_type_text('1')
            if not _do_sleep(0.13 + inventory_click_delay):
                return

            if _cancelled():
                return
            self.Global_MouseClick(use_button[0], use_button[1])
            if not _do_sleep(0.22 + inventory_click_delay):
                return

            if _cancelled():
                return
            self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
            _do_sleep(0.22 + inventory_click_delay)
            _inventory_opened = False

        except Exception as e:
            self.error_logging(e, "Error in use_br_sc function.")
        finally:
            if _inventory_opened:
                try:
                    _inv_close = self.config.get("inventory_close_button", [1418, 298])
                    self.Global_MouseClick(_inv_close[0], _inv_close[1])
                    time.sleep(0.35)
                except Exception:
                    pass
            self._br_sc_running = False

    def Merchant_Handler(self):
        try:
            fishing_override = bool(getattr(self, "_fishing_br_sc_override", False))
            def _cancelled():
                if fishing_override:
                    return (
                        not self.detection_running
                        or self.reconnecting_state
                    )
                return (
                    not self.detection_running
                    or self.reconnecting_state
                    or self.auto_pop_state
                    or self._is_fishing_blocked()
                    or self.config.get("enable_potion_crafting")
                    or (getattr(self, "_eden_running", False) or getattr(self, "_potion_thread_active", False))
                    or self.current_biome in ("GLITCHED", "DREAMSPACE", "CYBERSPACE")
                )

            if _cancelled():
                return False

            self.on_auto_merchant_state = True
            merchant_name_ocr_pos = self.config["merchant_name_ocr_pos"]
            merchant_open_button = self.config["merchant_open_button"]
            first_item_slot_pos = self.config.get("first_item_merchant_slot_pos", [954, 696])
            item_name_ocr_pos = self.config["item_name_ocr_pos"]
            merchant_dialogue_box = self.config["merchant_dialogue_box"]
            merchant_extra_slot = int(self.config.get("merchant_extra_slot", "0"))

            merchant_name = ""
            ocrMisdetect_Key = {
                "heavenly potion": "heavenly potion",
                "rune of galaxy": "rune of galaxy",
                "rune of rainstorm": "rune of rainstorm",
                "strange potion": "strange potion",
                "stella's candle": "stella's candle",
                "merchant tracker": "merchant tracker",
                "random potion sack": "random potion sack",
                "gear a": "gear a",
                "Genr A": "gear a",
                "gear b": "gear b",
                "lucky potion": "lucky potion",
                "void coin": "void coin",
                "lucky penny": "lucky penny",
                "mixed potion": "mixed potion",
                "lucky potion l": "lucky potion l",
                "lucky potion xl": "lucky potion xl",
                "speed potion": "speed potion",
                "speed potion l": "speed potion l",
                "speed potion xl": "speed potion xl",
                "oblivion potion": "oblivion potion",
                "potion of bound": "potion of bound",
                "rune of everything": "rune of everything",
                "rune of dust": "rune of dust",
                "rune of nothing": "rune of nothing",
                "rune of corruption": "rune of corruption",
                "rune of hell": "rune of hell",
                "rune of frost": "rune of frost",
                "rune of wind": "rune of wind"
            }

            if not hasattr(self, 'last_merchant_interaction'):
                self.last_merchant_interaction = 0

            if not hasattr(self, 'last_merchant_sent'):
                self.last_merchant_sent = {}

            merchant_cooldown_time = 300
            current_time = time.time()

            if current_time - self.last_merchant_interaction < merchant_cooldown_time:
                return False

            for _ in range(6):
                if _cancelled():
                    return
                autoit.send("e")
                if not self._sleep_with_cancel(0.55):
                    return

            if not self._sleep_with_cancel(0.65):
                return

            # Click through merchant dialogue (no hold)
            for _ in range(8):
                if _cancelled():
                    return
                autoit.mouse_click("left", merchant_dialogue_box[0], merchant_dialogue_box[1], 2, speed=2)
                if not self._sleep_with_cancel(0.55):
                    return

            for _ in range(6):
                if _cancelled():
                    return

                x, y, w, h = merchant_name_ocr_pos
                screenshot = pyautogui.screenshot(region=(x, y, w, h))
                merchant_name_text = self.extract_text_winocr((x, y, w, h)).strip()

                mari_candidates = ["Mari", "Mori", "Marl", "Mar1", "MarI", "Mar!", "Maori"]
                jester_candidates = ["Jester", "Dester", "Jostor", "Jestor", "Joster", "Destor", "Doster", "Dostor", "jester", "dester"]
                rin_candidates = ["Rin", "R1n", "R1N", "RIN", "RiN"]
                try:
                    if fuzzy_match_any(merchant_name_text, mari_candidates, threshold=0.75):
                        merchant_name = "Mari"
                        print("[Merchant Detection]: Mari name found!")
                        break
                    elif fuzzy_match_any(merchant_name_text, jester_candidates, threshold=0.75):
                        merchant_name = "Jester"
                        print("[Merchant Detection]: Jester name found!")
                        break
                    elif fuzzy_match_any(merchant_name_text, rin_candidates, threshold=0.75):
                        merchant_name = "Rin"
                        print("[Merchant Detection]: Rin name found!")
                        break
                except Exception as e:
                    try:
                        if any(name in merchant_name_text for name in mari_candidates):
                            merchant_name = "Mari"
                            print("[Merchant Detection - fallback]: Mari name found!")
                            break
                        if any(name in merchant_name_text for name in jester_candidates):
                            merchant_name = "Jester"
                            print("[Merchant Detection - fallback]: Jester name found!")
                            break
                        if any(name in merchant_name_text for name in rin_candidates):
                            merchant_name = "Rin"
                            print("[Merchant Detection - fallback]: Rin name found!")
                            break
                    except Exception:
                        pass

                if not self._sleep_with_cancel(0.12):
                    return

            if merchant_name:
                last_sent_time = self.last_merchant_sent.get((merchant_name, 'ocr'), 0)
                if current_time - last_sent_time < merchant_cooldown_time:
                    print(f"Merchant {merchant_name} already sent recently, skipping.")
                    return False

                is_jester_exchange = False
                if merchant_name == "Jester":
                    j_count = int(self.config.get("jester_exchange_count", 0)) + 1
                    if self.config.get("enable_jester_exchange", False) and j_count >= int(self.config.get("jester_exchange_threshold", 3)):
                        is_jester_exchange = True

                print(f"Opening merchant interface for {merchant_name}")

                # Always open the merchant shop first.  The exchange button is
                # inside the already-open Jester window; clicking it as the
                # first action skips the shop entirely and makes the slot OCR
                # run against the game world.
                print(f"Opening merchant shop for {merchant_name}")
                autoit.mouse_click("left", merchant_open_button[0], merchant_open_button[1], 3)
                inventory_click_delay = int(self.config.get("inventory_click_delay", "0")) / 1000.0
                if not self._sleep_with_cancel(7 + inventory_click_delay):
                    return

                screenshot_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "EndSolMacro", "images")
                os.makedirs(screenshot_dir, exist_ok=True)

                item_screenshot = pyautogui.screenshot()
                screenshot_path = os.path.join(screenshot_dir,
                                               f"merchant_{merchant_name.lower()}_{int(current_time)}.png")
                item_screenshot.save(screenshot_path)

                threading.Thread(target=self.send_merchant_webhook, args=(merchant_name, screenshot_path), kwargs={"source": "ocr"}, daemon=True).start()
                self.last_merchant_sent[(merchant_name, 'ocr')] = current_time

                if "merchant_counts" not in self.config:
                    self.config["merchant_counts"] = {"Jester": 0, "Mari": 0, "Rin": 0}
                self.config["merchant_counts"][merchant_name] = self.config["merchant_counts"].get(merchant_name, 0) + 1
                self.save_config()
                self.append_log(f"[Merchant Detection] {merchant_name} count: {self.config['merchant_counts'][merchant_name]}")

                def _process_merchant_slots(item_map, exchange_phase=False):
                    if not isinstance(item_map, dict):
                        item_map = {}
                    # Counts are per UI phase. A shop purchase must not make
                    # an identically named exchange material look already sold.
                    purchased_items = {}
                    return_value = True
                    total_slots = 5 + merchant_extra_slot
                    for slot_index in range(total_slots):
                        if _cancelled():
                            return

                        x, y = first_item_slot_pos
                        slot_x = x + (slot_index * 193)
                        autoit.mouse_click("left", slot_x, y, 2)
                        if not self._sleep_with_cancel(0.15):
                            return

                        x, y, w, h = item_name_ocr_pos
                        screenshot = pyautogui.screenshot(region=(x, y, w, h))
                        item_text = self.extract_text_winocr((x, y, w, h)).strip().lower()

                        self.append_log(f"[Merchant Detection - {merchant_name}] Detected item text: {item_text}")

                        corrected_item_name = item_text.split('|')[0].strip()

                        combined_key = dict(ocrMisdetect_Key)
                        if exchange_phase:
                            for ex_name in item_map.keys():
                                combined_key[str(ex_name).lower()] = str(ex_name).lower()

                        corrected_candidate = fuzzy_correct_item_name(corrected_item_name, combined_key, threshold=0.7)
                        if isinstance(corrected_candidate, str) and corrected_candidate != corrected_item_name:
                            print(f"Corrected OCR misdetection: '{item_text}' -> '{corrected_candidate}'")
                            corrected_item_name = corrected_candidate
                        else:
                            for misdetect, correct in combined_key.items():
                                try:
                                    if misdetect in corrected_item_name.lower():
                                        corrected_item_name = correct
                                        print(f"Corrected OCR misdetection (fallback): '{item_text}' -> '{correct}'")
                                        break
                                except Exception:
                                    pass

                        print(f"Detected item text: {item_text} | Corrected: {corrected_item_name}")

                        if exchange_phase and ("void" in item_text or "vold" in item_text or "coin" in item_text):
                            print(f"[Jester Exchange] Void Coin detected! Skipping slot {slot_index}...")
                            continue

                        for item_name, item_vals in item_map.items():
                            if not isinstance(item_vals, (list, tuple)):
                                continue
                            enabled = item_vals[0] if len(item_vals) > 0 else False
                            quantity = int(item_vals[1]) if len(item_vals) > 1 else 1
                            buy_all = bool(item_vals[3]) if len(item_vals) > 3 else False
                        
                            if enabled and corrected_item_name == item_name.lower():
                                purchased_count = purchased_items.get(item_name, 0)

                                if purchased_count == 0:
                                    self.append_log(
                                        f"[Merchant Detection - {merchant_name}] - Item {item_name} found. Proceeding to buy {('MAX' if buy_all else quantity)}")

                                    purchase_amount_button = self.config["purchase_amount_button"]
                                    purchase_button = self.config["purchase_button"]

                                    # "Set to Max"
                                    if buy_all:
                                        if exchange_phase:
                                            max_btn = self.config.get("jester_exchange_set_to_max_button", [0, 0])
                                        else:
                                            max_btn = self.config.get("autobuy_set_to_max_button", [0, 0])
                                        if max_btn and max_btn[0] > 0 and max_btn[1] > 0:
                                            autoit.mouse_click("left", *max_btn)
                                            if not self._sleep_with_cancel(0.3):
                                                return
                                        else:
                                            self.append_log(f"[Merchant] Set to Max button not calibrated! Falling back to typing {quantity}")
                                            autoit.mouse_click("left", *purchase_amount_button)
                                            self._safe_type_text(str(quantity))
                                            if not self._sleep_with_cancel(0.23):
                                                return
                                    else:
                                        autoit.mouse_click("left", *purchase_amount_button)
                                        self._safe_type_text(str(quantity))
                                        if not self._sleep_with_cancel(0.23):
                                            return

                                    autoit.mouse_click("left", *purchase_button, 3)
                                    if not self._sleep_with_cancel(3.67):
                                        return

                                    purchased_items[item_name] = purchased_count + 1
                                    break

                    return return_value

                # Jester's normal shop is always processed first. Exchange is
                # a second UI phase and must never replace the shop scan.
                shop_items = self.config.get(f"{merchant_name}_Items", {})
                if not _process_merchant_slots(shop_items, False):
                    return False

                if is_jester_exchange:
                    # Close the shop, activate Jester's dialogue again, then
                    # enter Exchange. Material cards can extend past the
                    # visible row, so scroll over the material list before
                    # scanning it. This is deliberately a separate phase
                    # from normal item purchases.
                    self.append_log("[Jester Exchange] Shop purchase cycle complete; opening Exchange phase.")
                    merchant_close_button = self.config.get("merchant_close_button", [1086, 342])
                    self.Global_MouseClick(merchant_close_button[0], merchant_close_button[1], click=3)
                    if not self._sleep_with_cancel(0.67):
                        return
                    for _ in range(6):
                        if _cancelled():
                            return
                        autoit.send("e")
                        if not self._sleep_with_cancel(0.55):
                            return
                    if not self._sleep_with_cancel(0.65):
                        return
                    for _ in range(8):
                        if _cancelled():
                            return
                        autoit.mouse_click("left", merchant_dialogue_box[0], merchant_dialogue_box[1], 2, speed=2)
                        if not self._sleep_with_cancel(0.55):
                            return
                    exchange_button = self.config.get("jester_exchange_button", [851, 880])
                    if not exchange_button or exchange_button[0] <= 0 or exchange_button[1] <= 0:
                        self.append_log("[Jester Exchange] Exchange button is not calibrated; skipping exchange safely.")
                        return False
                    autoit.mouse_click("left", exchange_button[0], exchange_button[1], 3)
                    if not self._sleep_with_cancel(4.0 + inventory_click_delay):
                        return
                    material_anchor = self.config.get("first_item_merchant_slot_pos", [954, 696])
                    autoit.mouse_move(material_anchor[0], material_anchor[1], speed=0)
                    try:
                        # Reset to the beginning, then move the horizontal
                        # material strip into view. Roblox handles this row
                        # with the mouse wheel while the cursor is over it.
                        scroll_amount = max(1, int(self.config.get("jester_exchange_scroll_amount", 6)))
                        autoit.mouse_wheel("up", scroll_amount)
                        if not self._sleep_with_cancel(0.15):
                            return
                        autoit.mouse_wheel("down", scroll_amount)
                    except Exception:
                        pass
                    if not self._sleep_with_cancel(inventory_click_delay):
                        return
                    exchange_items = self.config.get("Jester_Exchange_Items", {})
                    if not _process_merchant_slots(exchange_items, True):
                        return False

                merchant_close_button = self.config.get("merchant_close_button", [1086, 342])
                self.Global_MouseClick(merchant_close_button[0], merchant_close_button[1], click=3)
                self.last_merchant_interaction = current_time

                if merchant_name == "Jester":
                    if is_jester_exchange:
                        self.config["jester_exchange_count"] = 0
                    else:
                        self.config["jester_exchange_count"] = j_count
                    self.save_config()

                return True
            else:    
                merchant_close_button = self.config.get("merchant_close_button", [1086, 342])
                self.Global_MouseClick(merchant_close_button[0], merchant_close_button[1], click=3)
                if not self._sleep_with_cancel(0.67): return False
                self.Global_MouseClick(merchant_open_button[0], merchant_open_button[1], click=3)
                return False

        except Exception as e:
            self.error_logging(e,
                               "Error in Merchant_Handler function \n (If it say valueError: not enough values to unpack (expect 3 got 2) then open both mari and jester setting and click save selection again!)")
            return False
        finally:
            self.on_auto_merchant_state = False

    def _ocr_first_slot_matches(self, expected):
        if not self.config.get("enable_ocr_failsafe", False):
            return True
        ocr_pos = self.config.get("first_item_slot_ocr_pos", [0, 0, 80, 80])
        try:
            x, y, w, h = int(ocr_pos[0]), int(ocr_pos[1]), int(ocr_pos[2]), int(ocr_pos[3])
            img = pyautogui.screenshot(region=(x, y, w, h))
            text = self.extract_text_winocr((x, y, w, h)).strip().lower()
        except Exception as e:
            text = ""
        expected_lower = (expected or "").lower()
        if expected_lower and expected_lower in text:
            return True
        tokens = re.findall(r'\w{4,}', expected_lower)
        for t in tokens:
            if t in text:
                return True
        try:
            threshold = float(self.config.get("ocr_failsafe_match_threshold", 0.7))
        except Exception:
            threshold = 0.7
        threshold = max(0.0, min(1.0, threshold))
        candidates = [expected_lower] if expected_lower else []
        candidates.extend(tokens)
        if candidates and fuzzy_match_any(text, candidates, threshold=threshold):
            return True
        return False

    def close_chat_if_open(self, force=False):
        try:
            if not force and not self.config.get("auto_chat_close", False): return

            chat_hover = self.config.get("chat_hover_pos", [272, 252])
            chat_ocr_region = self.config.get("chat_tab_ocr_pos", [341, 83, 210, 40])
            chat_close = self.config.get("chat_close_button", [174, 40])

            if not (chat_hover and chat_hover[0] and chat_close and chat_close[0]):
                self.append_log("[WinOcr] You haven't calibrated chat failsafe so auto close chat will not running (WARNING)")
                return

            for _ in range(3):
                self.activate_roblox_window()
                time.sleep(0.2)

            sw = pyautogui.size()
            autoit.mouse_move(sw.width // 2, sw.height // 2, speed=3)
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


    def _calibration_requires_fullscreen(self) -> bool:
        """True when the active calibration was made in a fullscreen client.

        The bundled preset is Fullscreen, so an old config without the mode
        key is treated the same way. A calibration that names another window
        mode (windowed/borderless) is left in that mode - its normalized
        points were captured against a different client area.
        """
        try:
            mode = str(self.config.get("calibration_preset_mode", "") or "").strip().lower()
        except Exception:
            mode = ""
        if not mode:
            return True
        return "full" in mode

    def _ensure_roblox_window_ready(self, require_fullscreen=False):
        """Restore and validate the active Roblox window after reconnect/startup."""
        try:
            hwnds = self._find_roblox_hwnds()
            if not hwnds:
                self.append_log("[Roblox] Reconnect validation failed: no visible Roblox window.")
                return False
            foreground = win32gui.GetForegroundWindow()
            if self._mi_window_mode():
                hwnd = self._preferred_main_hwnd(hwnds)
            else:
                hwnd = foreground if foreground in hwnds else self._preferred_main_hwnd(hwnds)
            if hwnd is None:
                self.append_log("[Roblox] Reconnect validation failed: the main client window "
                                "(multi-instance) could not be resolved.")
                return False
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                time.sleep(0.3)
            self._focus_window_hwnd(hwnd, max_attempts=5, sleep_between=0.1)
            # The calibration decides the expected window mode. A relaunched
            # client comes back windowed, and a fullscreen calibration would
            # then click into the wrong place even though Auto Fullscreen is
            # off — so fullscreen is restored here too.
            want_fullscreen = (
                bool(self.config.get("auto_roblox_fullscreen", False))
                or bool(require_fullscreen)
                or self._calibration_requires_fullscreen()
            )
            if want_fullscreen:
                self._force_roblox_fullscreen()
                if not self._roblox_monitor_filled(hwnd):
                    # F11 may reach the freshly launched client before it is
                    # ready to accept input; one delayed retry fixes that.
                    time.sleep(0.6)
                    self._force_roblox_fullscreen()
            # A minimized/tiny client is never safe for calibrated coordinates.
            monitor = win32api.MonitorFromWindow(hwnd, 2)
            mr = win32api.GetMonitorInfo(monitor)["Monitor"]
            wl, wt, wr, wb = win32gui.GetWindowRect(hwnd)
            mw, mh = max(1, mr[2] - mr[0]), max(1, mr[3] - mr[1])
            ready = (wr - wl) >= int(mw * 0.80) and (wb - wt) >= int(mh * 0.80)
            if not ready:
                win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
                time.sleep(0.4)
                wl, wt, wr, wb = win32gui.GetWindowRect(hwnd)
                ready = (wr - wl) >= int(mw * 0.80) and (wb - wt) >= int(mh * 0.80)
            fullscreen_ok = self._roblox_monitor_filled(hwnd) if want_fullscreen else True
            if want_fullscreen and not fullscreen_ok:
                self.append_log(
                    "[Roblox] The active calibration expects a fullscreen client, but the window "
                    "is still windowed - calibrated clicks may be off until it is restored.")
            self.append_log(
                f"[Roblox] Window validation after reconnect: {'ready' if ready else 'not ready'} "
                f"({wr-wl}x{wb-wt}, monitor {mw}x{mh}"
                + (", fullscreen" if fullscreen_ok and want_fullscreen else "") + ")")
            return ready
        except Exception as e:
            self.error_logging(e, "Roblox reconnect window validation failed")
            return False

    def ensure_roblox_window_state(self, reason: str = "") -> bool:
        """Full readiness check for calibrated actions: focus + geometry + mode.

        Roblox may restart into a small windowed client, the user may minimize
        or shrink the window (or accidentally leave fullscreen when the
        calibration was made windowed). Before important actions — and
        periodically through activate_roblox_window — this helper verifies the
        target window is foreground and covers its monitor (the calibrated
        geometry), restoring/focusing/maximizing as needed. Never raises.
        """
        try:
            hwnds = self._find_roblox_hwnds()
            if not hwnds:
                return False
            hwnd = self._preferred_main_hwnd(hwnds)
            if hwnd is None:
                return False
            fixed = []
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                time.sleep(0.3)
                fixed.append("restored from minimized")
            if win32gui.GetForegroundWindow() != hwnd:
                self._focus_window_hwnd(hwnd, max_attempts=5, sleep_between=0.1)
                if win32gui.GetForegroundWindow() == hwnd:
                    fixed.append("focused")
            ready = self._window_geometry_ready(hwnd)
            want_fullscreen = (
                bool(self.config.get("auto_roblox_fullscreen", False))
                or self._calibration_requires_fullscreen()
            )
            if not ready:
                if want_fullscreen:
                    self._force_roblox_fullscreen()
                    fixed.append("fullscreen re-applied")
                else:
                    # Windowed calibration: the client must simply fill its
                    # monitor again (maximize), F11 would invalidate geometry.
                    win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
                    time.sleep(0.4)
                    if not self._window_geometry_ready(hwnd):
                        monitor = win32api.MonitorFromWindow(hwnd, 2)
                        left, top, right, bottom = win32api.GetMonitorInfo(monitor)["Monitor"]
                        win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, left, top, right-left, bottom-top, win32con.SWP_SHOWWINDOW | win32con.SWP_FRAMECHANGED)
                        time.sleep(0.35)
                    fixed.append("window maximized")
                ready = self._window_geometry_ready(hwnd)
            elif want_fullscreen and not self._roblox_monitor_filled(hwnd):
                # A maximized windowed client passes the 80% geometry check,
                # but a fullscreen calibration still expects the real
                # fullscreen client area. Snap it back before clicking.
                self._force_roblox_fullscreen()
                fixed.append("fullscreen restored for calibration")
            if fixed:
                try:
                    self.append_log(
                        "[Roblox] Window state fixed"
                        + (f" for {reason}" if reason else "")
                        + f": {', '.join(fixed)} -> {'ready' if ready else 'NOT ready'}"
                    )
                except Exception:
                    pass
            return ready
        except Exception as e:
            try:
                self.error_logging(e, "ensure_roblox_window_state failed")
            except Exception:
                pass
            return False

    def _window_geometry_ready(self, hwnd) -> bool:
        """True when the window covers >=80% of its monitor in both axes."""
        try:
            monitor = win32api.MonitorFromWindow(hwnd, 2)
            mr = win32api.GetMonitorInfo(monitor)["Monitor"]
            wl, wt, wr, wb = win32gui.GetWindowRect(hwnd)
            mw, mh = max(1, mr[2] - mr[0]), max(1, mr[3] - mr[1])
            return (wr - wl) >= int(mw * 0.80) and (wb - wt) >= int(mh * 0.80)
        except Exception:
            return False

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
                if main_hwnd and win32gui.IsWindow(main_hwnd):
                    return int(main_hwnd)
                target_uid, target_name = multi_instance.get_configured_identity()
                if str(target_uid or "").strip() or str(target_name or "").strip():
                    return None
            except Exception:
                return None
        return hwnds[0]

    def activate_roblox_window(self):
        hwnd = None
        try:
            hwnds = self._find_roblox_hwnds()
            if hwnds:
                # Most action sequences call this helper repeatedly.  Re-running
                # the full focus retry loop while Roblox is already foreground
                # adds up to ~2 seconds before every key task.  Keep the focus
                # retries only for an actually inactive window; configured game
                # cooldowns and recorded path timing are untouched.
                foreground = win32gui.GetForegroundWindow()
                if self._mi_window_mode():
                    # In multi-instance mode the foreground window may be a
                    # secondary client of another account; main automation has
                    # to focus the resolved main window instead.
                    hwnd = self._preferred_main_hwnd(hwnds)
                else:
                    hwnd = foreground if foreground in hwnds else self._preferred_main_hwnd(hwnds)
                if hwnd is None:
                    # Main window unresolved: the reconnect path owns this
                    # case, and typing into a foreign window would be worse.
                    return
                if foreground != hwnd:
                    self._focus_window_hwnd(hwnd, max_attempts=3, sleep_between=0.05)
                # Every action goes through this helper, so this is the place
                # to catch a wrong window state (minimized / shrunk client /
                # unexpected window mode) before it breaks calibrated clicks.
                # The probe itself is a few cheap win32 calls, so it runs on
                # EVERY call (no throttle); the full check + repair still
                # only runs when the window is actually wrong.
                try:
                    if not self._window_geometry_ready(hwnd) or win32gui.IsIconic(hwnd):
                        self.ensure_roblox_window_state(reason="routine action check")
                except Exception:
                    pass
        except Exception as e:
            print(f"[activate_roblox_window] hwnd path failed: {e}")

        if hwnd is None:
            # fallback
            try:
                for title in gw.getAllTitles():
                    if "Roblox" in title:
                        win = gw.getWindowsWithTitle(title)[0]
                        win.activate()
                        try:
                            hwnd = win._hWnd
                        except Exception:
                            pass
                        break
            except Exception as e:
                print(f"[activate_roblox_window] gw fallback failed: {e}")

        if hwnd is None:
            print("Roblox window not found.")
            return

        # Auto fullscreen / fullscreen calibration — try on each activate if
        # not yet fullscreened. The cached flag is re-verified at most once a
        # minute, so a manual exit from fullscreen is picked up again without
        # extra F11 spam.
        want_fullscreen = (
            bool(self.config.get("auto_roblox_fullscreen", False))
            or self._calibration_requires_fullscreen()
        )
        if want_fullscreen:
            now_ts = time.time()
            if not getattr(self, "_roblox_fullscreened", False):
                # Do not spam F11 when the last attempt just failed; the
                # helper itself sets this timestamp on every try.
                if now_ts - getattr(self, "_roblox_fullscreen_last_try", 0) > 10:
                    self._force_roblox_fullscreen()
            elif now_ts - getattr(self, "_fs_last_verify", 0) > 60:
                self._fs_last_verify = now_ts
                try:
                    hwnds = self._find_roblox_hwnds()
                    preferred = self._preferred_main_hwnd(hwnds)
                    if hwnds and preferred and not self._roblox_monitor_filled(preferred):
                        self._roblox_fullscreened = False
                        self._force_roblox_fullscreen()
                except Exception:
                    pass

    def _roblox_monitor_filled(self, window_handle):
        """True when the window rectangle covers its monitor (3px tolerance)."""
        try:
            monitor = win32api.MonitorFromWindow(window_handle, 2)
            monitor_rect = win32api.GetMonitorInfo(monitor)["Monitor"]
            left, top, right, bottom = win32gui.GetWindowRect(window_handle)
            return (
                abs(left - monitor_rect[0]) <= 3
                and abs(top - monitor_rect[1]) <= 3
                and abs(right - monitor_rect[2]) <= 3
                and abs(bottom - monitor_rect[3]) <= 3
            )
        except Exception:
            return False

    def _force_roblox_fullscreen(self):
        """Enter fullscreen without toggling an already-fullscreen Roblox window.

        F11 is only pressed when the window does not cover its monitor, and the
        result is verified; a failed toggle is undone before the maximize
        fallback. Sending F11 to an already-fullscreen borderless/Bloxstrap
        window would toggle fullscreen *off* and invalidate calibrations.
        Only the foreground/current Roblox window is considered; secondary
        instances are never resized by this helper.
        """
        try:
            self._roblox_fullscreen_last_try = time.time()
            hwnds = self._find_roblox_hwnds()
            if not hwnds:
                self.append_log("[Roblox] No Roblox window found for fullscreen.")
                return

            foreground = win32gui.GetForegroundWindow()
            if self._mi_window_mode():
                hwnd = self._preferred_main_hwnd(hwnds)
            else:
                hwnd = foreground if foreground in hwnds else self._preferred_main_hwnd(hwnds)
            if hwnd is None:
                self.append_log("[Roblox] Main client window (multi-instance) not resolved "
                                "for fullscreen.")
                return
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                time.sleep(0.2)

            _is_monitor_filled = self._roblox_monitor_filled

            # Never press F11 if Roblox is already filling the monitor.
            if _is_monitor_filled(hwnd):
                self.append_log("[Roblox] Fullscreen already active; no toggle sent.")
                self._roblox_fullscreened = True
                return

            style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
            self._focus_window_hwnd(hwnd, max_attempts=3, sleep_between=0.08)

            # Preferred path: real fullscreen via F11, VERIFIED afterwards.
            # If the toggle did not fill the monitor it is undone immediately,
            # so the window never stays in a half-state between calibrations.
            def _press_f11():
                try:
                    import autoit
                    autoit.send("{F11}")
                except Exception:
                    try:
                        import pyautogui
                        pyautogui.press("f11")
                    except Exception:
                        pass

            if not _is_monitor_filled(hwnd):
                _press_f11()
                time.sleep(1.0)
                if _is_monitor_filled(hwnd):
                    self.append_log("[Roblox] Fullscreen enabled via F11.")
                    self._roblox_fullscreened = True
                    return
                # Undo the failed toggle before trying the windowed fallback.
                _press_f11()
                time.sleep(0.4)

            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
            time.sleep(0.25)
            # Roblox/Bloxstrap may use a borderless but reduced window.
            # Maximize alone does not resize that mode, so explicitly fit the
            # current window to its monitor as the last resort.
            if not _is_monitor_filled(hwnd):
                monitor = win32api.MonitorFromWindow(hwnd, 2)
                left, top, right, bottom = win32api.GetMonitorInfo(monitor)["Monitor"]
                win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, left, top, right-left, bottom-top, win32con.SWP_SHOWWINDOW | win32con.SWP_FRAMECHANGED)
                time.sleep(0.35)

            if _is_monitor_filled(hwnd):
                self.append_log("[Roblox] Roblox fullscreened via safe maximize.")
                self._roblox_fullscreened = True
            else:
                self.append_log("[Roblox] Could not enter fullscreen (F11 and maximize both failed).")
                self._roblox_fullscreened = False
        except Exception as e:
            print(f"[Roblox] _force_roblox_fullscreen error: {e}")
            self._roblox_fullscreened = False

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

            while self.detection_running:
                if not getattr(self, "anti_afk_var", None) or not self.anti_afk_var.get():
                    return

                if not self.check_roblox_procs():
                    time.sleep(1.0)
                    continue

                target = None
                while self.detection_running and not target:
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

                if not self.detection_running:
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

                focused = False
                while self.detection_running and not focused:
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

                if not self.detection_running:
                    return
                if not focused:
                    continue

                jumps_done = 0
                while self.detection_running and jumps_done < 1:
                    if not target:
                        break
                    if win32gui.GetForegroundWindow() != target:
                        focused = False
                        while self.detection_running and not focused:
                            focused = self._focus_window_hwnd(target, max_attempts=4, sleep_between=0.35)
                            if focused:
                                break
                            refreshed_hwnds = self._find_roblox_hwnds()
                            if refreshed_hwnds:
                                target = self._preferred_main_hwnd(refreshed_hwnds)
                            if not target:
                                break
                            time.sleep(0.35)
                        if not self.detection_running:
                            return
                        if not focused:
                            continue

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
                        try:
                            self.append_log(f"[Anti-AFK] Jump {jumps_done}/1")
                        except Exception:
                            pass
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
                        if win32gui.IsWindow(hwnd_before):
                            win32gui.SetForegroundWindow(hwnd_before)
                    except Exception:
                        pass
                    return
        except Exception as e:
            try:
                self.error_logging(e, "Error in anti-afk")
            except Exception:
                pass

    def anti_afk_loop(self):
        while self.detection_running:
            try:
                interval_min = float(self.anti_afk_interval_var.get())
            except Exception:
                interval_min = 5.0
            
            interval_min = max(1.0, min(20.0, interval_min))
            interval_sec = interval_min * 60.0
            
            time.sleep(interval_sec)
            
            if not self.detection_running:
                break
            try:
                if self.is_fishing_mode_enabled():
                    continue
                if (getattr(self, "_eden_running", False) or getattr(self, "_potion_thread_active", False)):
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

    def get_scaled_coordinates(self, original_x, original_y):
        original_width = 1920
        original_height = 1080
        current_width, current_height = pyautogui.size()

        x_scale = current_width / original_width
        y_scale = current_height / original_height
        return int(original_x * x_scale), int(original_y * y_scale)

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
        if target_biome is None:
            target_biome = self.current_biome
        self.auto_pop_state = True
        try:
            self._action_scheduler.enqueue_action(
                lambda: self._auto_pop_buffs_for_current_biome_impl(target_biome=target_biome),
                name="auto_pop_current_biome",
                priority=0,
            )
        except Exception:
            try:
                self._auto_pop_buffs_for_current_biome_impl(target_biome=target_biome)
            except Exception:
                pass

    def _auto_pop_buffs_for_current_biome_impl(self, target_biome=None):
        self.auto_pop_state = True
        if target_biome is None:
            target_biome = self.current_biome
        try:
            if not target_biome or target_biome == "NORMAL": return
            if self.config.get("enable_idle_mode", False): return
            if getattr(self, "enable_potion_crafting_var", None) and self.enable_potion_crafting_var.get(): return
            # Buffs are applied through the inventory UI - only inside a live
            # game session.
            if not self._game_ready_for_actions(): return

            # Wait (bounded) for any direct-run sequence - potion crafting,
            # Eden, obby, remote action... - to release the mouse. Auto-pop is
            # biome-scoped, so give it a short window instead of clicking over
            # an ongoing sequence or skipping the buffs instantly.
            _reason = ""
            _deadline = time.time() + 45
            while time.time() < _deadline:
                _reason = self._macro_busy_reason(include_scheduler=False, exclude="auto-pop")
                if not _reason:
                    break
                time.sleep(1)
            else:
                self.append_log(f"[AutoPop] Skipped for {target_biome}: {_reason} is still running.")
                return

            biome_entry = self._get_auto_pop_biome_entry(target_biome)
            if not biome_entry.get("enabled", False): return

            buffs_to_use = self._build_auto_pop_buffs_to_use(
                biome_entry.get("buffs", {}),
                biome_entry.get("order", []),
            )
            if not buffs_to_use: return

            inventory_click_delay = int(self.config.get("inventory_click_delay", "0")) / 1000.0
            warp_enabled = any(buff in ("Warp Potion", "Transcendent Potion") for buff, _ in buffs_to_use)

            if (
                self.is_fishing_mode_enabled()
                or bool(getattr(self, "on_auto_merchant_state", False))
                or bool(getattr(self, "_mt_running", False))
                or bool(getattr(self, "_br_sc_running", False))
                or bool((getattr(self, "_eden_running", False) or getattr(self, "_potion_thread_active", False)))
            ):
                self.append_log(f"[Auto Pop] Waiting for other actions to finish before popping buffs")
                wait_deadline = time.monotonic() + 50
                while time.monotonic() < wait_deadline:
                    if not self.detection_running or self.reconnecting_state: return
                    if self.current_biome != target_biome: return
                    still_busy = (
                        bool(getattr(self, "_fishing_busy", False))
                        or bool(getattr(self, "on_auto_merchant_state", False))
                        or bool(getattr(self, "_mt_running", False))
                        or bool(getattr(self, "_br_sc_running", False))
                        or bool((getattr(self, "_eden_running", False) or getattr(self, "_potion_thread_active", False)))
                    )
                    if not still_busy: break
                    time.sleep(0.55)
                time.sleep(0.5)

            # Focus Roblox once for the whole loadout. Repeating five focus
            # attempts before every item created a large artificial pause.
            self.activate_roblox_window()
            time.sleep(0.12)

            for buff, amount in buffs_to_use:
                if not self.detection_running or self.reconnecting_state: return
                if self.current_biome != target_biome:
                    self.append_log(f"[Auto Pop] Biome changed to {self.current_biome}, stopping auto pop...")
                    self.send_webhook_status(
                        f"Biome changed to {self.current_biome}, stopping auto pop...",
                        color=0x34ebab,
                    )
                    return

                self.append_log(f"[Auto Pop] Preparing {buff} x{amount} in {target_biome}")

                additional_wait_time = 0
                if buff == "Oblivion Potion":
                    additional_wait_time = 0.85 * amount
                    if warp_enabled:
                        additional_wait_time *= 0.12

                inventory_menu = self.config.get("inventory_menu", [36, 535])
                inventory_close_button = self.config.get("inventory_close_button", [1418, 298])
                items_tab = self.config.get("items_tab", [1272, 329])
                search_bar = self.config.get("search_bar", [855, 358])
                first_item_slot = self.config.get("first_item_inventory_slot_pos", [845, 460])
                amount_box = self.config.get("amount_box", [594, 570])
                use_button = self.config.get("use_button", [710, 573])

                self.Global_MouseClick(inventory_menu[0], inventory_menu[1])
                time.sleep(0.22 + inventory_click_delay)
                self.Global_MouseClick(items_tab[0], items_tab[1])
                time.sleep(0.22 + inventory_click_delay)
                self.Global_MouseClick(search_bar[0], search_bar[1], click=2)
                time.sleep(0.23 + inventory_click_delay)

                if not self.detection_running or self.reconnecting_state:
                    return
                if self.current_biome != target_biome:
                    self.append_log(f"[Auto Pop] Biome changed mid-inventory, closing and stopping")
                    self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
                    time.sleep(0.15 + inventory_click_delay)
                    return

                self._safe_type_text(buff.lower())
                time.sleep(0.22 + inventory_click_delay)
                self.Global_MouseClick(first_item_slot[0], first_item_slot[1])
                time.sleep(0.22 + inventory_click_delay)

                try:
                    if not self._ocr_first_slot_matches(buff):
                        self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
                        time.sleep(0.15 + inventory_click_delay)
                        continue
                except Exception:
                    pass

                self.Global_MouseClick(amount_box[0], amount_box[1])
                time.sleep(0.22 + inventory_click_delay)

                if not self.detection_running or self.reconnecting_state:
                    return

                autoit.send("^{a}")
                time.sleep(0.285 + inventory_click_delay)
                autoit.send("{BACKSPACE}")
                time.sleep(0.285 + inventory_click_delay)
                self._safe_type_text(str(amount))
                time.sleep(0.285 + inventory_click_delay)

                self.Global_MouseClick(use_button[0], use_button[1])
                time.sleep(0.3 + inventory_click_delay)

                self.append_log(f"[Auto Pop] Used {buff} x{amount} in {target_biome}")
                self.send_webhook_status(f"Used x{amount} {buff} in {target_biome}", color=0x34ebab)

                self.Global_MouseClick(inventory_close_button[0], inventory_close_button[1])
                time.sleep(0.32 + inventory_click_delay)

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