from .field_input import replace_field_text
from .base_support import *
from .defaults import DEFAULT_CONFIG, detailed_log_enabled
from .diagnostics import redact_log
from .rejoin_schedule import RejoinSchedule
from .config import APPDATA_BASE, IMAGES_DIR
from .merchant import merchant_point_configured
from .book_catalog import (fandom_wikitext, media_url_allowed, valid_aura_index, valid_biome_index,
                           normalize_season_auras, normalize_season_biomes)
from secrets import token_hex
from urllib.parse import quote
from copy import deepcopy
from queue import Full, Queue

_BIOME_WEBHOOK_WORKER_LOCK = threading.Lock()

_AURA_DETAIL_LOCK = threading.Lock()
_AURA_RECORD_LOCK = threading.Lock()


def _wiki_file_url(filename):
    path = quote(str(filename).strip().replace(" ", "_"), safe="()!$&'*,;=:@-._~")
    return "https://sol-rng.fandom.com/wiki/Special:FilePath/" + path

# Wiki media that are videos or audio, never a still picture. ".mov" and
# ".ogv" are included on purpose: Arachnophobia's opening is a .mov file and
# it used to be picked as the aura's picture.
AURA_VIDEO_EXT = (
    ".mp4", ".webm", ".ogg", ".oga", ".wav", ".mp3", ".mov", ".ogv",
    ".m4v", ".mkv", ".avi", ".flv", ".3gp",
)

IN_GAME_STATE_RE = re.compile(rb'"state"\s*:\s*"([^"\\]*)')
SERVER_ACCEPTED_RE = re.compile(
    rb"^([0-9T:.-]+Z),(?:[^,\r\n]*,){3}Info \[DFLog::NetworkClient\] Connection accepted(?:\s|$)",
    re.MULTILINE,
)
# The first transport timeout can still recover on RakNet. Only the final
# NetworkClient failure is conclusive.
JOIN_FAILURE_RE = re.compile(
    rb"^[0-9T:.-]+Z,(?:[^,\r\n]*,){3}\w+ \[DFLog::NetworkClient\] "
    rb"Failed to connect to server\b[^\r\n]*\bDisconnect code: \d+", re.MULTILINE,
)
IN_GAME_DROP_MARKERS = (
    b"[FLog::Network] Lost connection",
    b"[FLog::Network] Client has been disconnected with reason:",
    b"Client:Disconnect",
    b"[FLog::Network] Sending disconnect",
)

# Incremental client-state scanner used by the disconnect loop. The whole log is
# never re-read: the first pass scans a bounded tail, every later pass reads
# only the bytes appended since the previous one.
CLIENT_STATE_INIT_BYTES = 32 * 1024 * 1024
MENU_AUTO_START_RE = re.compile(
    rb"^([0-9T:.-]+Z),[^\n]*?\[FLog::CreatorOutput\] Hey! Are you there\? "
    rb"We're going to start game automatically after 5 minutes!\r?$",
    re.MULTILINE,
)
CLIENT_STATE_MAX_DELTA = 8 * 1024 * 1024


def _aura_recipe_lines(text):
    """Only read the aura's Recipe table. Crafting lists what consumes it."""
    header = re.search(r"(?im)^={2,4}\s*Recipe\s*={2,4}\s*$", text)
    if not header:
        return []
    section = re.split(r"(?m)^==|^\|\}|</table-progress-tracking>", text[header.end():], maxsplit=1)[0]
    rows = re.split(r"(?m)^\|-\s*$", section)
    if not re.search(r"!\s*(Quantity|Amount)\b", rows[0], re.I):
        return []
    lines = []
    for row in rows[1:]:
        cells = re.split(r"\|\||\n\s*\|", row.strip().lstrip("|"))
        if len(cells) < 2:
            return []
        item = re.search(r"\{\{(?:Aura|Items?)\|([^|{}]+)", cells[0], re.I)
        amount = re.sub(r"</?center>", "", cells[1], flags=re.I).strip()
        if not item or not re.fullmatch(r"[1-9]\d*(?:,\d{3})*", amount):
            return []
        lines.append(f"{amount} × {item[1].strip()}")
    return lines


def _client_session_events(data):
    """Positions are byte offsets, including when a Player log contains non-ASCII text."""
    events = []
    for match in IN_GAME_STATE_RE.finditer(data):
        state = match.group(1).strip().lower()
        if state.startswith(b"equipped"):
            events.append((match.start(), "in_game"))
        elif state == b"in main menu":
            events.append((match.start(), "menu"))
    events.extend((match.start(), "disconnect") for match in JOIN_FAILURE_RE.finditer(data))
    for marker in IN_GAME_DROP_MARKERS:
        pos = data.rfind(marker)
        if pos >= 0:
            events.append((pos, "disconnect"))
    return events


class DetectionMixin:
    def load_logs(self):
        log_path = APPDATA_BASE / "logs" / "macro_logs.txt"
        if log_path.exists():
            with open(log_path, 'r', encoding='utf-8', errors='ignore') as file:
                lines = file.read().splitlines()
                return lines
        return []

    _BIOME_IMAGE_EXT_RE = re.compile(r"\.(png|jpe?g|gif|webp|bmp|svg)$", re.I)
    _BIOME_IMAGE_SKIP_RE = re.compile(r"placeholder", re.I)

    @classmethod
    def _name_matches_biome(cls, text, biome_canon):
        """Filename/caption loosely belongs to the biome ("RadiantForest…"
        matches THE RADIANT FOREST; leading "the" is ignored; light stemming
        keeps "Glitch"/"exampleofglitcheffect" attached to GLITCHED)."""
        canon = re.sub(r"[^a-z0-9]", "", str(text or "").lower())
        target = re.sub(r"[^a-z0-9]", "", str(biome_canon or "").lower())
        if not canon or not target:
            return False

        def stems(s):
            out = {s}
            if s.startswith("the") and len(s) > 5:
                out.add(s[3:])
            for suf in ("ed", "es", "s"):
                if s.endswith(suf) and len(s) - len(suf) >= 4:
                    out.add(s[: -len(suf)])
            return out

        for t in stems(target):
            for c in stems(canon):
                if t and (t in c or c in t):
                    return True
        return False

    @classmethod
    def _known_biome_canons(cls):
        out = set()
        for names in cls._BIOME_CATEGORY_SETS.values():
            for raw in names:
                canon = re.sub(r"[^a-z0-9]", "", raw.lower())
                if canon.startswith("the") and len(canon) > 5:
                    canon = canon[3:]
                # "normal"/"time" are ordinary words — too weak as evidence of
                # ownership; very short names collide with unrelated text.
                if canon and canon not in ("normal", "time") and len(canon) >= 4:
                    out.add(canon)
        return out

    @classmethod
    def _biome_image_ok(cls, file_name, caption, biome_canon):
        """True when a wiki file really pictures THIS biome.

        Unfinished sections carry junk next to their headings: literal
        placeholder files (placeholder.jpeg for Lost Forest), videos used as
        previews (RadiantForestCutscene.mp4) and foreign images (a "Null" gif
        or "SingularityTitle.png" sitting in another biome's zone). Ownership
        is decided by file name OR caption; an asset that names a DIFFERENT
        known biome is dropped, while generic captions and neutral file names
        stay. Wrong art must never leak into the panel — an empty icon is the
        correct state until the wiki has real pictures."""
        name = str(file_name or "").split("|")[0].strip()
        if not name:
            return False
        if cls._BIOME_IMAGE_SKIP_RE.search(name):
            return False
        if not cls._BIOME_IMAGE_EXT_RE.search(name):
            return False  # mp4/webm cutscenes and audio are not pictures
        if cls._name_matches_biome(name, biome_canon) or cls._name_matches_biome(caption, biome_canon):
            return True
        for other in cls._known_biome_canons():
            if cls._name_matches_biome(name, other) or cls._name_matches_biome(caption, other):
                return False  # belongs to a different known biome
        return True

    @classmethod
    def _biome_video_ok(cls, file_name, caption, biome_canon):
        """Cutscene/media clips belong to a biome by caption or file name —
        the zone-before-heading convention alone is not enough, since a
        biome's zone can also hold the PREVIOUS biome's soundtrack file."""
        name = str(file_name or "").split("|")[0].strip()
        if not name or cls._BIOME_IMAGE_SKIP_RE.search(name):
            return False
        if not re.search(r"\.(mp4|webm|mov|ogv)$", name, re.I):
            return False
        cap = str(caption or "").strip()
        if cap and cls._name_matches_biome(cap, biome_canon):
            return True
        return cls._name_matches_biome(name, biome_canon)

    def load_biome_data(self, allow_network: bool = True):
        self._biome_source_status = {"source": "unknown", "reachable": False, "error": None}
        # Sol's RNG Fandom is the authoritative and ONLY remote data source.
        # Everything else comes from the bundled offline snapshot.
        fandom_urls = [
            "https://sol-rng.fandom.com/api.php?action=query&prop=revisions&titles=Biomes&rvprop=content&rvslots=main&format=json&formatversion=2",
            "https://sol-rng.fandom.com/api.php?action=parse&page=Biomes&prop=wikitext&format=json",
            "https://sol-rng.fandom.com/wiki/Biomes?action=raw",
        ]

        # Bundled Fandom snapshot: real wiki data captured offline. This is the
        # offline baseline only — live Fandom (or the last verified cache)
        # always takes precedence over it.
        default_biome_data = {}
        try:
            _snap_path = os.path.join(os.path.dirname(__file__), "biomes_fandom.json")
            with open(_snap_path, "r", encoding="utf-8") as _f:
                _raw_snapshot = json.load(_f)
            for _bn, _bm in _raw_snapshot.items():
                if not isinstance(_bm, dict):
                    continue
                default_biome_data[_bn] = dict(_bm)
        except Exception as exc:
            print(f"Could not load bundled Fandom biome snapshot: {exc}")

        auto_update = self.config.get("auto_update_biome_data", True) if hasattr(self, "config") and isinstance(self.config, dict) else True
        # Same rule as auras: never block the window on a Fandom round-trip.
        auto_update = bool(auto_update) and bool(allow_network)

        metadata_source = "fallback"
        biome_cache_path = APPDATA_BASE / "cache" / "biomes_fandom.json"
        biome_cache_marker = biome_cache_path.with_suffix(".json.ver")

        def read_biome_cache():
            try:
                if biome_cache_marker.read_text(encoding="utf-8").strip() != "2":
                    return {}
                cached = json.loads(biome_cache_path.read_text(encoding="utf-8"))
                if valid_biome_index(cached, default_biome_data):
                    return cached
            except Exception:
                pass
            return {}

        fandom_http_ok = False
        if auto_update:
            # Fandom first: its Biomes page is authoritative. The parser
            # accepts the common infobox/template form used by the wiki.
            data = {}
            try:
                for fandom_url in fandom_urls:
                    if getattr(self, "_offline_watch_active", False):
                        break
                    fandom_response = fandom_get(fandom_url, timeout=15, allow_redirects=False)
                    if fandom_response is None or not fandom_response.ok:
                        continue
                    fandom_http_ok = True
                    wikitext = fandom_wikitext(fandom_response)
                    if not wikitext.strip():
                        continue
                    try:
                        data = self._parse_fandom_biomes_page(wikitext)
                    except Exception as parse_exc:
                        print(f"Fandom biome page parse failed: {parse_exc}")
                        data = {}
                    if valid_biome_index(data, default_biome_data):
                        self._fandom_biome_wikitext = wikitext
                        break
                    data = {}
            except Exception as e:
                data = {}
                print(f"Fandom biome data fetch failed: {e}")
            if data:
                metadata_source = "fandom"
                self._biome_source_status = {"source": "fandom", "reachable": True, "error": None}
                self._fandom_biome_wikitext = wikitext
                try:
                    biome_cache_path.parent.mkdir(parents=True, exist_ok=True)
                    temp_path = biome_cache_path.with_suffix(".json.tmp")
                    temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                    os.replace(temp_path, biome_cache_path)
                    biome_cache_marker.write_text("2", encoding="utf-8")
                except Exception as exc:
                    print(f"Could not save Fandom biome cache: {exc}")
            else:
                # A page with headings but no rates is not fresher than last night's complete copy.
                data = read_biome_cache()
                metadata_source = "fandom_cache" if data else "fandom_snapshot"
                if not data:
                    data = default_biome_data
                self._biome_source_status = {
                    "source": metadata_source,
                    "reachable": fandom_http_ok,
                    "error": "Incomplete Fandom biome data" if fandom_http_ok else "Fandom unavailable",
                }
            # Seasonal event flags are fixed locally; no remote kill-switch.
            events = {"april_fools": False}
        else:
            data = default_biome_data
            events = {"april_fools": False}
            metadata_source = "fandom_snapshot"
            try:
                cached = read_biome_cache()
                if cached:
                    data = cached
                    metadata_source = "fandom_cache"
            except Exception:
                pass
            self._biome_source_status = {"source": metadata_source, "reachable": False, "error": "Live Fandom data not loaded"}

        canonical_data = {}
        for name, entry in sorted(data.items(), key=lambda item: canonical_biome_name(item[0]) == item[0]):
            if isinstance(entry, dict):
                key = canonical_biome_name(name)
                merged = canonical_data.setdefault(key, {})
                merged.update({field: value for field, value in entry.items() if value or field not in merged})
                merged["name"] = key
                if key in CONCERT_NAMES:
                    merged["category"] = "concert"
                    merged["display_name"] = CONCERT_NAMES[key]
        data = normalize_season_biomes(canonical_data)

        if events.get("april_fools"):
            glitched = data.get("GLITCHED", {})
            for biome in data:
                data[biome]["color"] = glitched.get("color", data[biome]["color"])
                data[biome]["thumbnail_url"] = glitched.get("thumbnail_url", data[biome]["thumbnail_url"])

        # Mark provenance so webhook output can refuse to present fallback
        # gameplay metadata as verified facts.
        for meta in data.values():
            if isinstance(meta, dict):
                meta["_metadata_source"] = metadata_source

        # Ensure all biomes have required metadata (spawn_chance, category, duration, how_to_get)
        for biome_name, meta in data.items():
            if biome_name in default_biome_data:
                for key in ["color", "thumbnail_url", "spawn_chance", "category", "duration", "how_to_get", "chat_message"]:
                    if key not in meta or not meta.get(key):
                        meta[key] = default_biome_data[biome_name].get(key, "")

        # Verified biome preview images — each file was visually checked on
        # the wiki. The live parser sometimes picks Discord status icons or
        # cutscene frames (e.g. Glitched's spawn indicator instead of the
        # GlitchedNew scene), so force the verified in-game scene shot here.
        # User custom overrides below still win over this map.
        _PREVIEW_FILES = {
            "NORMAL": "Daytime_img.png",
            "WINDY": "Windy_img(fixed).png",
            "SNOWY": "snowy_img.png",
            "RAINY": "Rainy.png",
            "SAND STORM": "Sand_Storm.png",
            "HELL": "New_Hell_Biome.png",
            "STARFALL": "StarfallInGame.gif",
            "HEAVEN": "HeavenBiomeInGame.png",
            "CORRUPTION": "CorruptionBiomeNew.png",
            "NULL": "Null_daytime.png",
            "DREAMSPACE": "Dreamspace_Biome.png",
            "GLITCHED": "GlitchedNew.png",
            "CYBERSPACE": "CyberspaceNew.png",
            "SINGULARITY": "SingularityBiome.png",
            "TIME": "Daytime_img.png",
            "GRAVEYARD": "Graveyard_Biome.png",
            "PUMPKIN MOON": "Hallowed_Biome.png",
            "BLAZING SUN": "Blazing.gif",
            "BLOOD RAIN": "Bloodrain.png",
            "AURORA": "Aurora_Biome.png",
            "EGGLAND": "Eggland_Biome.jpg",
            "INCINERATOR": "Incinerator.png",
            "THE HYPERSPACE REALM": "AnotherRealmBiome.png",
            "THE NULL'S EXISTENCE": "MastermindBiomeUpdated.png",
            "THE CITADEL OF ORDERS": "CitadelofOrders.png",
            "赤い満月": "NewUnknownBiomePic.png",
        }
        try:
            import hashlib as _hashlib
            from urllib.parse import quote as _urlquote
            # Resolve the verified preview files through the wiki's imageinfo
            # API first: the canonical URL is immune to filename case and
            # underscore mistakes ("snowy_img.png" vs the real "Snowy img.png"
            # produced a dead static.wikia hash link — the grey preview that
            # never loaded). The md5 construction stays as an offline fallback.
            wanted = [(_bn, _file) for _bn, _file in _PREVIEW_FILES.items()
                      if _bn in data and isinstance(data.get(_bn), dict)]
            resolved = {}
            # The imageinfo call is a network round-trip too: skip it when the
            # caller asked for an offline-only load (startup path), and let the
            # md5 fallback below fill the preview URLs.
            if wanted and allow_network and not getattr(self, "_offline_watch_active", False):
                titles = "|".join("File:" + _f.replace(" ", "_") for _bn, _f in wanted)
                resp = fandom_get(
                    "https://sol-rng.fandom.com/api.php?action=query&titles="
                    + _urlquote(titles) + "&prop=imageinfo&iiprop=url&format=json",
                    timeout=30,
                )
                if resp is not None and resp.ok:
                    pages = ((resp.json().get("query") or {}).get("pages") or {}).values()
                    for page in pages:
                        info = (page.get("imageinfo") or [None])[0]
                        if info and info.get("url"):
                            key = str(page.get("title", "")).lower().replace("_", " ")
                            resolved[key] = info["url"]
            for _bn, _file in wanted:
                _fn = _file.replace(" ", "_")
                _url = resolved.get(("file:" + _fn).lower().replace("_", " "))
                if not _url:
                    _h = _hashlib.md5(_fn.encode()).hexdigest()
                    _url = (
                        "https://static.wikia.nocookie.net/sol-rng/images/"
                        + _h[0] + "/" + _h[:2] + "/" + _fn + "/revision/latest"
                    )
                data[_bn]["thumbnail_url"] = _url
        except Exception as _prev_exc:
            print(f"Biome preview map failed: {_prev_exc}")

        # `preview_url` freezes the Fandom in-game view (rectangular biome
        # screenshot) for the Sol's Book info-page preview and the sim
        # banner. The custom overrides below then replace `thumbnail_url`
        # with the square spawn icons used in lists/detail headers — the two
        # roles are deliberately separate.
        for biome_name in list(data.keys()):
            entry = data.get(biome_name)
            if isinstance(entry, dict) and entry.get("thumbnail_url"):
                entry["preview_url"] = entry["thumbnail_url"]

        custom_overrides = self.config.get("custom_biome_overrides", {})
        if isinstance(custom_overrides, dict):
            for biome_name, overrides in custom_overrides.items():
                try:
                    if biome_name in data and isinstance(overrides, dict):
                        for key in ["color", "thumbnail_url", "spawn_chance", "category", "duration", "how_to_get", "start_description", "end_description"]:
                            if key in overrides and overrides[key]:
                                data[biome_name][key] = overrides[key]
                except Exception:
                    pass

        # Ensure ALL biomes from default_biome_data are present in data
        # This handles cases where GitHub data is missing newer biomes
        added_count = 0
        for biome_name, default_meta in default_biome_data.items():
            if biome_name not in data:
                data[biome_name] = default_meta.copy()
                data[biome_name]["_metadata_source"] = "fandom_snapshot"
                added_count += 1
            else:
                # Backfill missing metadata from defaults
                for key in ["color", "thumbnail_url", "spawn_chance", "category", "duration", "how_to_get", "chat_message"]:
                    if key not in data[biome_name] or not data[biome_name].get(key):
                        data[biome_name][key] = default_biome_data[biome_name].get(key, "")
        
        # Only log if we actually added missing biomes (not just backfilled)
        # Missing remote entries are compatibility fallbacks, not a migration.
        # Do not append the same "added missing biomes" message on every startup.

        # Hidden biomes (passive mechanics like TIME) never reach the UI,
        # stats, or webhooks — they stay in the parse output for aura links.
        # The name check also covers stale caches written before the flag.
        data = {
            canonical_biome_name(k): v for k, v in data.items()
            if isinstance(v, dict) and not v.get("hidden")
            and canonical_biome_name(k) not in NON_BIOME_STATES | NON_BIOME_DIMENSIONS | {"TIME"}
        }

        # Final sanitation for icons/previews: the bundled snapshot's older
        # records can backfill a junk URL (the wiki's literal placeholder.jpeg
        # or a cutscene .mp4 used as a thumbnail) right after the parser
        # filtered it out. Those never render as art — an empty value keeps
        # the UI placeholder instead of a grey or broken picture.
        from urllib.parse import unquote as _unquote
        for biome_name, entry in data.items():
            if not isinstance(entry, dict):
                continue
            for key in ("thumbnail_url", "preview_url"):
                url = str(entry.get(key) or "").strip()
                if not url:
                    continue
                path = url.split("?")[0].split("#")[0]
                # "/revision/latest" is a suffix of the URL, not the file name.
                path = re.sub(r"/revision/[^/]*$", "", path)
                file_part = _unquote(path.rsplit("/", 1)[-1])
                if not self._biome_image_ok(file_part, "", biome_name):
                    entry[key] = ""
        return data

    def error_logging(self, exception, custom_message=None, max_log_size=3 * 1024 * 1024):
        try:
            self._write_error_log(exception, custom_message, max_log_size)
        except Exception as error:
            # A locked/full log folder must not take the worker down as well.
            try:
                print(f"[Log] Could not write diagnostics ({type(error).__name__}).")
            except Exception:
                pass

    def _write_error_log(self, exception, custom_message, max_log_size):
        log_file = APPDATA_BASE / "logs" / "error_logs.txt"
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        error_type = type(exception).__name__
        error_message = redact_log(exception)
        stack_trace = redact_log(traceback.format_exc())

        with self._log_lock:
            if not log_file.exists():
                log_file.parent.mkdir(parents=True, exist_ok=True)
                with open(log_file, "w", encoding="utf-8") as log:
                    log.write("Error Log File Created\n")
                    log.write("-" * 40 + "\n")

            if log_file.exists() and log_file.stat().st_size > max_log_size:
                with open(log_file, "r", encoding="utf-8") as log:
                    lines = log.readlines()
                with open(log_file, "w", encoding="utf-8") as log:
                    log.writelines(lines[-1000:])

            with open(log_file, "a", encoding="utf-8") as log:
                log.write(f"\n[{timestamp}] ERROR LOG\n")
                log.write(f"Error Type: {error_type}\n")
                log.write(f"Error Message: {error_message}\n")
                if custom_message:
                    log.write(f"Custom Message: {redact_log(custom_message)}\n")
                log.write(f"Traceback:\n{stack_trace}\n")
                log.write("-" * 40 + "\n")

    def take_aura_screenshot_now(self, force=False):
        try:
            if not force:
                if not getattr(self, "periodical_aura_var", None) or not self.periodical_aura_var.get():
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

            aura_menu = self.config.get("aura_menu", [0, 0])
            search_bar = self.config.get(
                "aura_search_bar",
                self.config.get("search_bar", DEFAULT_CONFIG["search_bar"]),
            )
            inventory_close_button = self.config.get("inventory_close_button", DEFAULT_CONFIG["inventory_close_button"])
            if aura_menu and aura_menu[0]:
                hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())

                def aura_input_ready():
                    return (force or self.detection_running) and not self.reconnecting_state

                if not self._ensure_chat_closed_for_aura(hwnd=hwnd, can_input=aura_input_ready):
                    return
                if not self.Global_MouseClick(*aura_menu, before_click=aura_input_ready, expected_hwnd=hwnd):
                    return
                time.sleep(0.67)
                self.Global_MouseClick(*search_bar, before_click=aura_input_ready, expected_hwnd=hwnd)
                time.sleep(0.67)
                try:
                    screenshot_dir = str(IMAGES_DIR)
                    os.makedirs(screenshot_dir, exist_ok=True)
                    filename = os.path.join(screenshot_dir, f"aura_screenshot_{int(time.time())}.png")
                    sent = False
                    if not self._roblox_input_ready(hwnd):
                        self.append_log("[Aura Screenshot] Roblox not focused, skipping screenshot")
                    else:
                        img = self._capture_game_for_notification()
                        img.save(filename)
                        sent = True
                    if sent and filename and os.path.exists(filename):
                        if force:
                            threading.Thread(target=self.send_aura_screenshot_webhook, args=(filename,), daemon=True).start()
                        else:
                            self.send_aura_screenshot_webhook(filename)
                        self.last_aura_screenshot_time = datetime.now()
                except Exception as e:
                    self.error_logging(e, "Error taking/sending forced aura screenshot")
                finally:
                    if self._roblox_input_ready(hwnd):
                        self.Global_MouseClick(*inventory_close_button, before_click=lambda: self._roblox_input_ready(hwnd), expected_hwnd=hwnd)
                        time.sleep(0.67)
        except Exception as e:
            self.error_logging(e, "Error in take_aura_screenshot_now")

    def open_customize_biome_embed(self):
        # Seasonal event flags are fixed locally; no remote kill-switch.
        events = {"april_fools": False}
        if events.get("april_fools"):
            messagebox.showinfo("April Fools Active", "Embed customization is disabled while the April Fools event is active.")
            return
        win = ttk.Toplevel(self.root)
        win.title("Customize Biome Embed")
        win.geometry("760x560")
        container = ttk.Frame(win)
        container.pack(fill="both", expand=True, padx=8, pady=8)
        canvas = ttk.Canvas(container)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
        scrollbar.pack(side="right", fill="y")
        canvas.configure(yscrollcommand=scrollbar.set)
        inner = ttk.Frame(canvas)
        canvas.create_window((0, 0), window=inner, anchor="nw")
        def on_config(e):
            try:
                canvas.configure(scrollregion=canvas.bbox("all"))
            except Exception:
                pass
        inner.bind("<Configure>", on_config)
        vars_map = {}
        for i, biome in enumerate(self.biome_data.keys()):
            ttk.Label(inner, text=biome).grid(row=i, column=0, sticky="w", padx=6, pady=6)
            color_val = self.biome_data.get(biome, {}).get("color", "")
            thumb_val = self.biome_data.get(biome, {}).get("thumbnail_url", "")
            cvar = ttk.StringVar(value=color_val)
            tvar = ttk.StringVar(value=thumb_val)
            vars_map[biome] = (cvar, tvar)
            ttk.Entry(inner, textvariable=cvar, width=20).grid(row=i, column=1, padx=6, pady=6)
            ttk.Entry(inner, textvariable=tvar, width=60).grid(row=i, column=2, padx=6, pady=6)
        link = "https://www.rapidtables.com/convert/color/index.html"
        link_label = ttk.Label(win, text="Click here to get colour code", foreground="royalblue", cursor="hand2")
        link_label.configure(font=('Segoe UI', 9, 'underline'))
        link_label.pack(side="bottom", pady=8)
        link_label.bind("<Button-1>", lambda e: webbrowser.open_new(link))
        def save_and_close():
            overrides = {}
            for biome, (cvar, tvar) in vars_map.items():
                color_val = cvar.get().strip()
                thumb_val = tvar.get().strip()
                overrides[biome] = {"color": color_val, "thumbnail_url": thumb_val}
                try:
                    if biome in self.biome_data:
                        if color_val:
                            self.biome_data[biome]["color"] = color_val
                        if thumb_val:
                            self.biome_data[biome]["thumbnail_url"] = thumb_val
                except Exception:
                    pass
            try:
                from .config import get_config_file
                config_path = get_config_file()
                cfg = {}
                if config_path.exists():
                    with open(config_path, "r", encoding="utf-8") as f:
                        cfg = json.load(f)
                
                cfg["custom_biome_overrides"] = overrides
                
                # Write back safely via tmp file just to be clean, or directly
                with open(config_path, "w", encoding="utf-8") as f:
                    json.dump(cfg, f, indent=4)
                    
            except Exception as e:
                print(f"Error saving custom_biome_overrides to config: {e}")

            self.config["custom_biome_overrides"] = overrides
            messagebox.showinfo("Saved", "Biome embed customizations saved.")
            win.destroy()
        ttk.Button(win, text="Save & Close", command=save_and_close).pack(side="bottom", pady=6)

    def confirm_biome_popup(self, biome):
        cb = getattr(self, "on_biome_confirm_request", None)
        if callable(cb):
            try:
                result = cb(biome)
                if result is None:
                    return None
                result = bool(result)
                return result
            except Exception as e:
                self.error_logging(e, "Error in confirm_biome_popup callback")
                return None
        return None


    def get_total_session_time(self):
        try:
            now = datetime.now()
            if self.start_time:
                elapsed_time = int((now - self.start_time).total_seconds())
                total_seconds = self.saved_session + elapsed_time
                self.current_session += 1
            else:
                total_seconds = self.saved_session

            if total_seconds >= 86400:
                overflow = total_seconds - 86400
                self.session_window_start = datetime.now()
                self.saved_session = overflow
                if self.start_time:
                    self.start_time = datetime.now()
                self._session_window_reset_performed = True
                total_seconds = overflow

            if total_seconds >= 86400:
                return self.format_seconds_to_hhmmss(86400)

            return self.format_seconds_to_hhmmss(total_seconds)

        except Exception as e:
            self.error_logging(e, "Error in get_total_session_time function.")
            return "00:00:00"

    def parse_session_time(self, session_time_str):
        try:
            if not isinstance(session_time_str, str): session_time_str = str(session_time_str)
            parts = session_time_str.split(":")
            if len(parts) == 3:  # Format: hours:minutes:seconds
                hours, minutes, seconds = map(int, parts)
                return hours * 3600 + minutes * 60 + seconds
            return 0
        except Exception as e:
            self.error_logging(e, "Error parsing session time.")
            return 0  # Return default value in case of error

    def update_session_time(self):
        try:
            session_str = self.get_total_session_time()
            if hasattr(self, "session_label"):
                self.session_label.config(text=f"Running Session: {session_str}")
            if getattr(self, "_session_window_reset_performed", False):
                try:
                    self.save_config()
                except Exception:
                    pass
                self._session_window_reset_performed = False
        except Exception as e:
            self.error_logging(e, "Error in update_session_time function.")

    def display_logs(self, logs=None):
        if not hasattr(self, "logs_text"):
            return
        self.logs_text.config(state="normal")
        self.logs_text.delete(1.0, ttk.END)

        if logs is None:
            logs = self.logs

        last_logs = logs[-10:]

        for log in last_logs:
            self.logs_text.insert(ttk.END, log + "\n")
        self.logs_text.config(state="disabled")

    def filter_logs(self, keyword):
        filtered_logs = [log for log in self.logs if keyword.lower() in log.lower()]
        self.display_logs(filtered_logs)

    def append_log(self, message):
        timestamp = datetime.now().strftime("%d/%m/%y %H:%M:%S")
        stamped = f"[{timestamp}] {redact_log(message)}"
        self.logs.append(stamped)
        # LoggerWriter writes this line and owns the 10 MB rotation; nothing
        # else appends to macro_logs.txt.
        try:
            print(stamped)
        except (UnicodeEncodeError, UnicodeDecodeError):
            print(stamped.encode("ascii", "replace").decode("ascii"))
        if hasattr(self, "logs_text"):
            self.display_logs()
            self.logs_text.see(ttk.END)

    def show_reconnect_info(self):
        messagebox.showinfo(
            "Auto Reconnect Info",
            "(?) This feature only able to reconnect if:\n \n"
            "(1) Your private server link is valid. Supported formats include:\n"
            "    - Private server code links (privateServerLinkCode=...)\n"
            "    - Share links (https://www.roblox.com/share?code=...&type=Server)\n \n"
            "(2) Make sure to calibrate mouse click for 'Start' button in 'Assign Inventory Click' \n \n"
            "(3) If reconnect fails, try a different link format (share link or private server code link). \n \n"
            "(Note: This reconnect feature still on experimental phase, there's a chance it gonna be failed to reconnect back to your server!)"
        )

    def start_detection(self, *, expected_start=None):
        # While the offline watcher owns the session, Start (button or F1)
        # must not begin a second cycle: that used to kill the watcher and
        # leave the macro running blind against a dead line.
        if getattr(self, "_offline_watch_active", False) and not getattr(self, "_offline_restart_allowed", False):
            try:
                self.append_log(
                    "[Offline] Start ignored - the macro is already waiting for the internet. "
                    "Press Stop to cancel the wait.")
            except Exception:
                pass
            return False
        lock = getattr(self, "lock", threading.Lock())
        deadline = time.monotonic() + 4
        while True:
            with lock:
                if (getattr(self, "_remote_idle_ticket", None) is not None
                        or getattr(self, "_remote_app_restart_ticket", None) is not None):
                    return False
                if expected_start is not None and getattr(self, "_panel_start_ticket", None) is not expected_start:
                    return False
                if getattr(self, "_spot_fishing_active", False) or self.config.get("fishing_on_spot") is True:
                    return False
                if self.detection_running:
                    return
                stopping = getattr(self, "_status_stop_pending", None)
                if stopping is None or stopping.is_set():
                    now = datetime.now()
                    self.detection_running = True
                    # An offline handoff already owns the loading screen.
                    self.reconnecting_state = bool(getattr(self, "_join_pending", False))
                    if not getattr(self, "_offline_restart_allowed", False):
                        self._reconnect_launcher_started_at = None
                        self._reconnect_launcher_baseline = None
                        self._reconnect_launcher_retry_sent = False
                        self._rejoin_camera_ticket = None
                    self._reconnect_in_progress = False
                    self._waiting_for_pinned_main = False
                    self._reconnect_wait = None
                    self._parked_retry_state = self._parked_retry_guard = None
                    self._offline_player = self._deferred_outage = self._parked_entry = self._last_play_binding = None
                    self._launcher_reconnect_blocked = False
                    self._reconnect_account = self._reconnect_candidate = self._reconnect_bound_player = None
                    self._pinned_main_auto_due = None
                    self._pinned_main_seen = False
                    self._pinned_main_retry_count = 0
                    self._pinned_main_confirming = False
                    self.has_sent_disconnected_message = False
                    # Old workers leave when they see the new run generation.
                    generation = self._detection_gen = getattr(self, "_detection_gen", 0) + 1
                    run_id = token_hex(6)
                    self._journal_run_id = run_id
                    break
            # Finish local cleanup and queue Stop before a new Start. No
            # Discord response is needed, and another F2 can cancel this start.
            if not stopping.wait(max(0.0, deadline - time.monotonic())):
                self.append_log("[Start] The previous run is still stopping. Press Start again.")
                return False

        with self.lock:
            if not self.detection_running or generation != self._detection_gen:
                return False
            self._daily_begin_runtime()
            self.start_time = now
            self.current_session = 0
        self.has_started_once = True
        self._session_window_reset_performed = False
        self.stop_sent = False

        # reset disconnect tracking so the macro doesnt log old disconnect
        self._disconnect_log_file = None
        self._last_position_disconnect = 0
        self._last_disconnect_time = 0
        self._disconnect_handled = False
        # a disconnect line right after the client came back on its own is
        # the tail of the same event, not a new one
        self._disconnect_recovered_at = 0.0
        self._scheduled_rejoin_requested = False
        self._scheduled_rejoin_note = ""
        self._scheduled_rejoin_retry_at = 0.0
        self._scheduled_launch_guard = None
        self._rejoin_schedule = RejoinSchedule()
        self._rejoin_schedule.reset(self.config)
        if not self.reconnecting_state:
            self.timer_paused_by_disconnect = False
            self.pause_reason = None
        self.has_sent_disconnected_message = False
        # client-state tracking for the menu/home detection in the disconnect loop
        self._client_state_scan = None
        self._client_state_cache = None
        self._in_game_state_cache = None
        self._latest_log_cache = None
        self._no_client_log_since = None
        self._no_client_log_warned = False
        self._quiet_player_log_owner = None
        self._previous_player_account = None
        self._next_visible_menu_check = 0.0
        self._visible_menu_notice = None
        self._ingame_lost_since = 0.0
        self._last_in_game_probe = 0.0
        self._farm_client_seen_at = 0.0
        self._farm_missing_since = 0.0
        self._mi_dead_probe_at = 0.0
        self._roblox_window_mode_request = None
        if not self.config.get("enable_idle_mode", False):
            self.activate_roblox_window()
            if self.is_roblox_focused():
                ensure_english_layout_silent()

        if not self.session_window_start:
            self.session_window_start = now
            self.saved_session = 0
        else:
            try:
                if (now - self.session_window_start).total_seconds() >= 86400:
                    self.session_window_start = now
                    self.saved_session = 0
            except Exception:
                self.session_window_start = now
                self.saved_session = 0

        self.config["session_window_start"] = self.session_window_start.isoformat()
        self.config["macro_last_start"] = now.isoformat()
        self.save_config()
        if not self.detection_running or generation != self._detection_gen:
            return False
        self.set_title_threadsafe(f"""EndSol Macro {current_ver} (Running)""")
        # Never block the cycle start on Discord (see send_webhook_status_async).
        self.send_webhook_status_async("Macro started!", color=0x64ff5e)
        activity_run = self._activity_open(generation)
        # Multi-instance mode: an extra line in the MAIN webhook stream so
        # the user always sees at cycle start that secondary windows are
        # being watched, and how many there are right now.
        try:
            if bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
                from . import multi_instance
                _mi_count = multi_instance.window_count()
                _mi_main = multi_instance.get_main_pid()
                _mi_user = multi_instance.main_username()
                _mi_secondary = max(0, _mi_count - 1)
                self.send_webhook_status_async(
                    f"Multi-instance enabled — {_mi_count} Roblox window(s) detected"
                    + (f" (1 main" + (f" ({_mi_user})" if _mi_user else "") + (f" + {_mi_secondary} secondary" if _mi_secondary else "")
                       if _mi_secondary else " (main only" + (f", account {_mi_user})" if _mi_user else ")"))
                    + (f", main PID {_mi_main})" if _mi_main else ")")
                    + ". Secondary windows are monitored for biomes/auras/disconnects.",
                    color=0x3498db,
                )
        except Exception:
            pass
        # Item usage (Strange Controller, Biome Randomizer, portable crack)
        # is due IMMEDIATELY on every cycle start; the configured intervals
        # apply from this first use onwards.
        # This block must run BEFORE the background threads below
        # are started. Otherwise the item loop can tick before the startup
        # gate exists (firing SC/BR while the window is still settling) and
        # the timer reset below would wipe the cooldown that first fire just
        # set — causing a double fire of the same item seconds apart.
        # Never replay historical log entries: starting the macro must not
        # re-detect auras/biomes that were rolled before it was running
        # (this is how a stale "Celestial" could be announced at startup).
        self._pending_biome_observation = None
        self.last_aura_found = None
        self._aura_session = object()
        try:
            _latest_log = self.get_latest_log_file()
            if _latest_log and os.path.exists(_latest_log):
                self.last_position = os.path.getsize(_latest_log)
                self._last_biome_log = _latest_log
                self.last_position_aura = os.path.getsize(_latest_log)
                self._last_read_log_file_main = _latest_log
                self._last_read_log_file_last_position_aura = _latest_log
        except Exception:
            self.last_position = 0
            self.last_position_aura = 0
        self.last_br_time = datetime.min
        self.last_sc_time = datetime.min
        self.last_crack_time = datetime.min
        # Give fullscreen/focus ~10s to settle before the first item usage.
        self._items_startup_gate = datetime.now() + timedelta(seconds=10)
        self._item_usage_lock = threading.Lock()

        threads = [
            (self.check_disconnect_loop, "Disconnect Check"),
            (self.biome_loop_check, "Biome Check"),
            (self.biome_itemchange_loop, "Item Change"),
            (self.aura_loop_check, "Aura Check"),
            (self.anti_afk_loop, "Anti-AFK"),
            (self.quest_claim_loop, "Quest Claim"),
            (self.daily_event_check_loop, "Daily Check-In"),
            (self.quest_board_loop, "Quest Board"),
            (self.obby_path_loop, "Obby Path"),
            (self.custom_paths_loop, "Custom Paths"),
            (self.jake_craft_loop, "Jake Craft"),
            (self.eden_ocr_check_loop, "Eden OCR Check"),
            (self.merchant_ocr_check_loop, "Merchant OCR Check"),
            (self.eden_contract_loop, "Eden Contract"),
            (self.memory_match_loop, "Memory Match"),
            (self.start_daily_stats_loop, "Daily Stats"),
        ]

        if activity_run is not None:
            threads.append((lambda: self._activity_loop(activity_run), "Activity Quota"))

        def _run_loop(thread_func, name):
            self._register_loop_thread()
            try:
                if self.detection_running and generation == self._detection_gen:
                    thread_func()
            except Exception as error:
                if self.detection_running and generation == self._detection_gen:
                    self.append_log(f"[Session] {name} stopped unexpectedly ({type(error).__name__}).")
                    self.error_logging(error, name)
            finally:
                self._unregister_loop_thread()

        for thread_func, name in threads:
            if not self.detection_running or generation != self._detection_gen:
                return False
            thread = threading.Thread(target=_run_loop, args=(thread_func, name), name=name, daemon=True)
            thread.start()

        # Multi-instance mode: the full detector above runs on the MAIN
        # window; secondary windows get ordered Anti-AFK jumps + the log
        # monitor. The idle loop only starts when the user enabled the mode.
        try:
            if bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
                from . import multi_instance
                multi_instance.set_enabled(True, self)
                multi_instance.start_idle_loop()
        except Exception as e:
            try:
                self.append_log(f"[MultiInstance] Failed to start secondary support: {e}")
            except Exception:
                pass

        if not self.detection_running or generation != self._detection_gen:
            return False
        # Fire one anti-AFK cycle immediately in background so users
        # do not need to wait the first 268s interval. In multi-instance mode
        # this is SKIPPED: the multi idle loop runs its own first cycle
        # immediately, and two concurrent Anti-AFK sequences used to fight
        # over focus (the secondary jump's restore lost the race).
        if not bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
            try:
                threading.Thread(
                    target=self.perform_anti_afk_action,
                    name="Anti-AFK Initial",
                    daemon=True,
                ).start()
            except Exception:
                pass

        # Auto-start the remote Discord bot when it is configured.
        try:
            if self.config.get("remote_access_enabled") and str(self.remote_bot_token_var.get() or "").strip():
                if not (getattr(self, "remote_bot_thread", None) and self.remote_bot_thread.is_alive()):
                    self.start_remote_bot()
        except Exception as e:
            try:
                self.error_logging(e, "remote autostart failed")
            except Exception:
                pass

        if not self.detection_running or generation != self._detection_gen:
            return False
        # Notify the panel about starts that do NOT go through the UI button
        # (auto-start after inactivity, remote bot, hotkey before the panel
        # mounted, ...). Without this the Start(F1)/Stop(F2) button state
        # goes stale until the user presses something.
        if hasattr(self, "on_status_change") and callable(self.on_status_change):
            try:
                self.on_status_change("RUNNING")
            except Exception:
                pass

        self.append_log(f"[Session] [Run {run_id}] Biome detection started.")

    def stop_detection(self):
        with getattr(self, "lock", threading.Lock()):
            self._panel_start_ticket = None
            spot_stop = getattr(self, "_spot_fishing_stop", None)
            if spot_stop is not None:
                spot_stop.set()
                return
            if not getattr(self, "detection_running", False): return
            run_id = getattr(self, "_journal_run_id", "")
            self._status_stop_pending = stopped = threading.Event()
            self.detection_running = False
            self._rejoin_camera_ticket = None
        try:
            self._finish_detection_stop(run_id)
        finally:
            stopped.set()

    def _finish_detection_stop(self, run_id):
        self._activity_finish()
        self._mm_play_pending = False
        scheduler = getattr(self, "_action_scheduler", None)
        if scheduler is not None:
            scheduler.clear_pending()

        # a stopped macro is not reconnecting, the flag would survive
        # Stop -> Start and block every feature
        try:
            self.reconnecting_state = False
            self._waiting_for_pinned_main = False
            self._reconnect_wait = None
            self._parked_retry_state = self._parked_retry_guard = None
            self._offline_player = self._deferred_outage = self._parked_entry = self._last_play_binding = None
            self._launcher_reconnect_blocked = False
            self._reconnect_account = self._reconnect_candidate = self._reconnect_bound_player = None
            self._pinned_main_auto_due = None
            self._pinned_main_seen = False
            self._pinned_main_retry_count = 0
            self._pinned_main_confirming = False
            self._reconnect_in_progress = False
            self._join_pending = False
            self._fishing_rejoin_requested = False
            self._remote_rejoin_requested = False
            self._scheduled_rejoin_requested = False
            self._scheduled_launch_guard = None
            self._pending_fishing_failsafe_rejoin = False
            self._potion_return_to_station = False
            self._jake_return_to_station = False
            self.has_sent_disconnected_message = False
            self._ingame_lost_since = 0.0
        except Exception:
            pass

        # Stop the multi-instance secondary support with the macro cycle.
        try:
            if bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False)):
                from . import multi_instance
                multi_instance.stop_idle_loop()
        except Exception:
            pass

            
        if hasattr(self, "on_status_change") and callable(self.on_status_change):
            try:
                self.on_status_change("IDLE")
            except Exception:
                pass

        try:
            self.append_log(f"[Session] [Run {run_id}] Macro stopped." if run_id else "Macro stopped.")
        except Exception: pass

        now = datetime.now()
        if getattr(self, "timer_paused_by_disconnect", False):
            elapsed_time = 0
            self.timer_paused_by_disconnect = False
        else:
            if self.start_time:
                elapsed_time = int((now - self.start_time).total_seconds())
            else:
                elapsed_time = 0

        rolling_seconds, run_seconds, partial = self._daily_stop_runtime()

        self.saved_session += elapsed_time
        self.start_time = None
        self.stop_sent = True
        self.set_title_threadsafe(f"EndSol Macro {current_ver} (Stopped)")
        self.send_macro_summary(rolling_seconds, session_seconds=run_seconds, partial=partial, _background=True)
        print("closed", self.current_session)
        self.save_config()
        print("Biome detection stopped.")

    def get_latest_log_file(self):
        """Newest usable client log, resolved at most once per 2 s.

        Biome, aura and disconnect loops all ask for it every 0.6-1 s; each
        call used to list the logs directory and stat every .log file, i.e.
        several full directory scans per second for a path that changes only
        when the client (re)launches."""
        now = time.time()
        cached = getattr(self, "_latest_log_cache", None)
        cfg = getattr(self, "config", {}) or {}
        owner = (self._get_target_roblox_username(), bool(cfg.get("multiple_instances_enabled")),
                 cfg.get("multi_instance_main_pid"))
        if (isinstance(cached, tuple) and len(cached) == 3 and cached[2] == owner
                and 0 <= now - float(cached[1]) < (2.0 if cached[0] else 0.75)
                and not self._log_rejected_for(cached[0], owner[0])):
            if not owner[1] or not cached[0]:
                return cached[0]
            from .windows_process import scopes_windows_sessions
            if not scopes_windows_sessions():
                return cached[0]
            from . import multi_instance
            if multi_instance.get_main_log_path() == cached[0]:
                return cached[0]
        try:
            path = self._resolve_latest_log_file()
        except FileNotFoundError:
            path = None
        if path and sys.platform == "win32" and getattr(self, "logs_dir", None):
            path = self._verified_player_log(path)
        self._latest_log_cache = (path, now, owner)
        if path:
            if getattr(self, "_no_client_log_warned", False):
                self.append_log("[Session] Found the Roblox Player log. Checking the game state.")
            self._no_client_log_since = None
            self._no_client_log_warned = False
        elif getattr(self, "detection_running", False) and not getattr(self, "reconnecting_state", False):
            missing = getattr(self, "_no_client_log_since", None)
            if missing is None:
                self._no_client_log_since = now
            elif now - missing >= 10 and not getattr(self, "_no_client_log_warned", False):
                self._no_client_log_warned = True
                self.append_log("[Session] Could not match the open Roblox window to its Player log. "
                                "Check the selected account if you have several clients open.")
        return path

    def _log_rejected_for(self, path, target):
        state = getattr(self, "_log_username_state_map", None)
        return (isinstance(state, dict) and state.get(path) == "rejected"
                and getattr(self, "_log_username_state_target", target) == target)

    def _resolve_latest_log_file(self):
        # Multi-instance mode: the detector MUST read the MAIN window's own
        # log. With several Roblox clients running, "newest mtime" can pick
        # a secondary instance's log and the whole detector would track the
        # wrong window. The main window's log is resolved by PID mapping in
        # multi_instance. When the mapping is late, require a matching account.
        target = self._get_target_roblox_username()
        multiple_instances = bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled", False))
        try:
            if multiple_instances:
                from . import multi_instance
                main_log = multi_instance.get_main_log_path()
                if main_log and os.path.exists(main_log):
                    rejected = self._log_rejected_for(main_log, target)
                    if not rejected and target:
                        target_uid, name = multi_instance.get_configured_identity()
                        uid, username = multi_instance._log_identity(main_log)
                        rejected = multi_instance.identity_matches(
                            uid, username, target_uid if name == target else "", target) is False
                    if rejected:
                        warned = getattr(self, "_mi_rejected_log_warned", None)
                        if warned != main_log:
                            self._mi_rejected_log_warned = main_log
                            self.append_log(
                                "[Log Guard] The MAIN instance log was rejected (account mismatch) - "
                                "detection would be blind. Check 'Main window PID' on the "
                                "Multi-Instances page and the roblox_username setting.")
                        return None
                    return main_log
                from .windows_process import scopes_windows_sessions
                if scopes_windows_sessions():
                    return None
        except Exception:
            if multiple_instances:
                return None
        files = self._client_log_files()
        latest_file = None
        latest_mtime = -1
        for f in files:
            try:
                mt = os.path.getmtime(f)
                if mt > latest_mtime:
                    latest_mtime = mt
                    latest_file = f
            except (FileNotFoundError, OSError):
                continue
        if latest_file is None:
            raise FileNotFoundError("No valid Roblox log files found")
        # Account-aware: with several accounts running, the newest log can
        # belong to a different account than the configured one. With a
        # single client the newest log IS the current session even before the
        # username marker is written - falling back to an older matching log
        # made the detector read a dead session after a relaunch.
        if target and multiple_instances:
            try:
                from . import multi_instance
                target_uid, target_name = multi_instance.get_configured_identity()
                candidates = sorted(
                    (f for f in files if os.path.exists(f)),
                    key=lambda f: os.path.getmtime(f),
                    reverse=True,
                )[:6]
                for f in candidates:
                    if self._log_rejected_for(f, target):
                        continue
                    uid, name = multi_instance._log_identity(f)
                    match = multi_instance.identity_matches(uid, name, target_uid if target_name == target else "", target)
                    if match is True:
                        return f
            except Exception:
                pass
        if multiple_instances or self._log_rejected_for(latest_file, target):
            return None
        return latest_file

    def get_log_created_since(self, since_ts, target_username=None):
        """Newest client log created at/after since_ts, or None.

        Used after a relaunch: only a file born after the launch may prove
        that the NEW client reached the game. CrashHandler reports are never
        considered. A lone new client can appear before its username marker;
        an explicitly different account must never count as a successful join.
        """
        try:
            since = float(since_ts or 0.0)
            target = str(target_username or self._get_target_roblox_username() or "").strip().lower()
            multiple = bool((getattr(self, "config", {}) or {}).get("multiple_instances_enabled"))
            previous = getattr(self, "_logs_before_dispatch", None)
            candidate = getattr(self, "_reconnect_candidate", None)
            active_launch = candidate and candidate[0] == since
            candidates = []
            for f in self._client_log_files():
                if sys.platform == "win32" and "_player_" not in os.path.basename(f).casefold():
                    continue
                if previous and previous[0] == since and (
                        f in previous[1] or os.path.normcase(os.path.abspath(f)) in previous[1]):
                    continue
                if self._log_rejected_for(f, target):
                    continue
                try:
                    ctime = os.path.getctime(f)
                except OSError:
                    continue
                if ctime + 1.0 < since or (active_launch and ctime < candidate[2]):
                    continue
                candidates.append((ctime, f))
            if not candidates:
                return None
            candidates.sort(reverse=True)
            from . import multi_instance
            mapped = multi_instance.get_main_log_path() if multiple else None
            if active_launch:
                if not multiple:
                    mapped = multi_instance._map_logs_to_pids([candidate[1]], require_match=True).get(candidate[1])
                candidates = [(stamp, path) for stamp, path in candidates if path == mapped]
                if not candidates:
                    self._trace_reconnect(since, "wait_ownership",
                                          "Fresh log found, but it does not uniquely match this Player.")
                    return None
            if not target:
                return next((f for _, f in candidates if not multiple or f == mapped), None)
            target_uid = self._log_target_userid(target)
            unmarked = []
            for _, f in candidates:
                if mapped and f != mapped:
                    continue
                uid, name = multi_instance._log_identity(f)
                match = multi_instance.identity_matches(uid, name, target_uid, target)
                if active_launch and match is False:
                    self._trace_reconnect(since, "wait_account_mismatch",
                                          "Fresh log belongs to another account. Input blocked.")
                if match is True:
                    return f
                if match is None and (not multiple or f == mapped):
                    unmarked.append(f)
            return unmarked[0] if len(unmarked) == 1 else None
        except Exception:
            return None

    def _client_log_files(self):
        from . import multi_instance

        try:
            if not getattr(self, "logs_dir", None):
                # Before the log directory is ready, use the open Players' logs.
                pids = [window["pid"] for window in multi_instance._windows()]
                return list(multi_instance._map_logs_to_pids(pids).values())
            # Read new Player logs even before the game window appears.
            return [os.path.join(self.logs_dir, f) for f in os.listdir(self.logs_dir)
                    if multi_instance._is_client_log_name(f)]
        except (AttributeError, OSError):
            return []

    def _get_target_roblox_username(self):
        try:
            raw = self.config.get("roblox_username", "")
            if raw is None:
                return ""
            return str(raw).strip().lower()
        except Exception:
            return ""

    def _log_target_userid(self, target):
        from . import multi_instance
        multiple = bool(self.config.get("multiple_instances_enabled"))
        if multiple or sys.platform != "win32":
            uid, name = multi_instance.get_configured_identity()
        else:
            uid, name = multi_instance.get_configured_identity(self)
            previous = getattr(self, "_previous_player_account", None)
            if uid and previous and uid != previous[2]:
                self._previous_player_account = None
            if (not uid and previous and previous[:2] == (getattr(self, "_detection_gen", None), target)
                    and self._get_target_roblox_username() == target):
                return previous[2]
        return uid if name == target else ""

    def _remember_previous_player(self, pid, born):
        # Offline fallback for a relaunch. Only a paired engine ticket in this
        # exact live Player can identify the account. Never reuse its game state.
        from . import multi_instance
        target = self._get_target_roblox_username()
        if not target or sys.platform != "win32" or self.config.get("multiple_instances_enabled"):
            return
        generation = getattr(self, "_detection_gen", None)
        path = multi_instance._map_logs_to_pids([pid], require_match=True).get(pid)
        if not path or self._log_rejected_for(path, target) or not self._owns_quiet_player_log(path, refresh=True):
            return
        observed, name = multi_instance._log_identity(path)
        if not observed or name != target or psutil.Process(pid).create_time() != born:
            return
        with open(path, "rb") as stream:
            # One bounded read, before closing the old window.
            data = stream.read(1024 * 1024)
        for line in data.splitlines():
            if b"UgcExperienceController" not in line or not multi_instance._engine_ticket(line.decode(errors="ignore")):
                continue
            pair = re.search(rb'UserId"?%3a(\d+)%2c"UserName"?%3a"([A-Za-z0-9_]{1,20})"', line, re.I)
            if (pair and pair[1].decode() == observed and pair[2].decode().lower() == target
                    and generation == getattr(self, "_detection_gen", None)):
                self._previous_player_account = generation, target, observed
                break

    def _owns_quiet_player_log(self, log_path, *, refresh=False, since=None):
        """A sleeping log is usable only with a live, unambiguous owner."""
        if sys.platform != "win32" or not log_path:
            return False
        try:
            from . import multi_instance
            from .windows_process import process_session

            candidates = self._find_roblox_hwnds()
            hwnd = self._preferred_main_hwnd(candidates)
            if hwnd not in candidates:
                return False
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            session = process_session()
            if not session or process_session(pid) != session:
                return False
            player = psutil.Process(pid)
            born = player.create_time()
            who = psutil.Process().username().casefold()
            if not who or player.username().casefold() != who or not player.is_running():
                return False

            key = (os.path.normcase(os.path.abspath(log_path)), pid, born)
            now = time.monotonic()
            cached = getattr(self, "_quiet_player_log_owner", None)
            if since and born < since:
                return False
            candidate = getattr(self, "_reconnect_candidate", None)
            if since and candidate and candidate[0] == since and candidate[1:] != (pid, born):
                return False
            if not refresh and cached and cached[0] == key and 0 <= now - cached[1] < 2:
                return cached[2]

            if (getattr(self, "config", {}) or {}).get("multiple_instances_enabled"):
                matched = multi_instance.get_main_log_path()
            else:
                matched = multi_instance._map_logs_to_pids([pid], require_match=True).get(pid)
            allowed = (bool(matched) and os.path.normcase(os.path.abspath(matched)) == key[0]
                       and win32process.GetWindowThreadProcessId(hwnd)[1] == pid
                       and psutil.Process(pid).create_time() == born)
            self._quiet_player_log_owner = (key, now, allowed)
            return allowed
        except Exception:
            return False

    def _verified_player_log(self, path, since=None, *, refresh=False):
        """Check the selected log against the live Player, including quiet sessions."""
        from .windows_process import scopes_windows_sessions
        if not path or not scopes_windows_sessions():
            return path
        if not self._owns_quiet_player_log(path, refresh=refresh, since=since):
            if since is not None:
                self._trace_reconnect(since, "wait_owner", "Player process and fresh log not uniquely matched.")
            return None
        from . import multi_instance
        target = self._get_target_roblox_username()
        if self._log_rejected_for(path, target):
            return None
        if target:
            uid, username = multi_instance._log_identity(path)
            wanted_uid = self._log_target_userid(target)
            identity = multi_instance.identity_matches(uid, username, wanted_uid, target)
            if identity is False or ((refresh or since is not None) and identity is None):
                if since is not None:
                    if identity is False:
                        self._trace_reconnect(since, "wait_account_mismatch",
                                              "Fresh log belongs to another account. Input blocked.")
                    elif uid and not wanted_uid:
                        self._trace_reconnect(since, "wait_target",
                                              "Player log matched. Waiting to verify the configured account ID.")
                    else:
                        self._trace_reconnect(since, "wait_identity",
                                              "Player log matched. Waiting for the client's account record.")
                return None
        return path

    def is_in_game_now(self, force: bool = False) -> bool:
        """True when the newest client log says the client is in the game.

        The place writes "In Main Menu" while the client sits on the login
        screen and "Equipped ..." only after Start. Both come from the
        place's own rich-presence call, which the client logs as
        [BloxstrapRPC] - the tag does not mean the RPC app is installed.
        Only "Equipped" counts as in-game. The last state wins unless a
        network drop line follows it: after a disconnect the client sits in
        the menu and writes no new state, so a stale "Equipped" must not
        count.
        """
        now = time.time()
        try:
            log_path = self.get_latest_log_file()
        except Exception:
            log_path = None
        cache = getattr(self, "_in_game_state_cache", None)
        scan = getattr(self, "_client_state_scan", None) or {}
        # A newer reconnect poll trumps the one-second shortcut, even when
        # Roblox stays in the same process and keeps writing the same file.
        if (not force and isinstance(cache, tuple) and cache[0] == log_path == scan.get("path")
                and bool(cache[2]) == (scan.get("state") == "in_game")
                and 0 <= now - float(cache[1]) < 1.0):
            return bool(cache[2])
        state = False
        if log_path and os.path.exists(log_path):
            try:
                # A dead log can end in Equipped as well. A live Player may
                # write nothing for minutes, so accept an old log only if
                # it belongs to the window EndSol is actually using.
                fresh = (now - os.path.getmtime(log_path)) <= 600.0
                state = ((fresh or self._owns_quiet_player_log(log_path))
                         and self._scan_client_session_state(log_path) == "in_game")
            except OSError:
                state = False
        try:
            self._in_game_state_cache = (log_path, now, state)
        except Exception:
            pass
        return state

    def client_session_state(self) -> str:
        """'in_game', 'menu' or 'unknown' for the newest client log.

        Fishing and reconnect share one cursor, not two copies of a large
        Player log. 'in_game' requires the place's "Equipped" state;
        'menu' means an explicit "In Main Menu" or a network drop after the
        last Equipped marker; 'unknown' means no evidence either way and the
        caller must NOT act (the client may not have logged its state yet).
        """
        now = time.time()
        cache = getattr(self, "_client_state_cache", None)
        scan = getattr(self, "_client_state_scan", None) or {}
        if (isinstance(cache, tuple) and cache[1] == scan.get("state")
                and 0 <= now - float(cache[0]) < 1.0):
            return str(cache[1])
        state = self._scan_client_session_state()
        try:
            self._client_state_cache = (now, state)
        except Exception:
            pass
        return state

    def _game_ready_for_actions(self) -> bool:
        """True only when the client is demonstrably inside the game.

        Every click/keypress sequence must pass this: the loading screen and
        the place menu are a live Roblox window, but input there does nothing
        or lands in the menu (2026-10-29: Anti-AFK jumped into the login
        screen during a relaunch). 'unknown' is not proof - stay blocked.
        """
        if getattr(self, "reconnecting_state", False) or getattr(self, "_join_pending", False):
            return False
        try:
            return self.client_session_state() == "in_game"
        except Exception:
            return False

    def _scan_client_session_state(self, log_path=None) -> str:
        # A reconnect poll can land in the middle of a fishing check. Read and
        # advance the byte offset together so an older poll can't roll it back.
        lock = getattr(self, "_client_scan_lock", None)
        if lock is None:
            lock = self.__dict__.setdefault("_client_scan_lock", threading.RLock())
        with lock:
            return DetectionMixin._read_client_session_state(self, log_path)

    def _read_client_session_state(self, log_path=None) -> str:
        try:
            log_path = log_path or self.get_latest_log_file()
            if not log_path or not os.path.exists(log_path):
                self._client_state_scan = None
                return "unknown"
            stat = os.stat(log_path)
            size = stat.st_size
            identity = (stat.st_dev, stat.st_ino)
        except Exception:
            self._client_state_scan = None
            return "unknown"

        scan = getattr(self, "_client_state_scan", None)
        reset = (
            not isinstance(scan, dict)
            or scan.get("path") != log_path
            or scan.get("identity", identity) != identity
            or (scan.get("size") == size and scan.get("modified") != stat.st_mtime_ns)
            or size < int(scan.get("offset", 0) or 0)
            or (size - int(scan.get("offset", 0) or 0)) > CLIENT_STATE_MAX_DELTA
        )
        if reset:
            start = max(0, size - CLIENT_STATE_INIT_BYTES)
            scan = {"path": log_path, "offset": start, "state": "unknown"}
            self._client_state_scan = scan
        else:
            start = int(scan.get("offset", 0) or 0)

        if not reset and start >= size:
            return str(scan.get("state") or "unknown")
        try:
            with open(log_path, "rb") as f:
                # The client can truncate and refill the same file between two
                # polls. A larger size and the same inode do not imply append.
                suffix = scan.get("tail", b"")
                if suffix:
                    f.seek(start - len(suffix))
                    if f.read(len(suffix)) != suffix:
                        start = max(0, size - CLIENT_STATE_INIT_BYTES)
                        scan = {"path": log_path, "offset": start, "state": "unknown"}
                        self._client_state_scan = scan
                        self._client_state_cache = None
                        suffix = b""
                scan.update(identity=identity, size=size, modified=stat.st_mtime_ns)
                if start >= size:
                    return str(scan.get("state") or "unknown")
                f.seek(start)
                data = f.read(size - start)
        except OSError:
            self._client_state_scan = None
            return "unknown"

        cut = data.rfind(b"\n")
        if cut < 0:
            return str(scan.get("state") or "unknown")
        data = data[:cut + 1]
        scan["offset"] = start + len(data)
        scan["tail"] = (suffix + data[-96:])[-96:]
        events = _client_session_events(data)
        if detailed_log_enabled(getattr(self, "config", {}) or {}, "reconnect"):
            accepted = SERVER_ACCEPTED_RE.search(data)
            if accepted and "server_accepted_at" not in scan:
                try:
                    from datetime import datetime
                    scan["server_accepted_at"] = datetime.fromisoformat(
                        accepted[1].decode("ascii").replace("Z", "+00:00")
                    ).timestamp()
                except ValueError:
                    pass
        # This is the game's own countdown, not proof that the player is in-game.
        drop_pos = max((pos for pos, event in events if event == "disconnect"), default=-1)
        if drop_pos >= 0:
            scan.pop("menu_auto_start_at", None)
        for notice in MENU_AUTO_START_RE.finditer(data):
            if notice.start() > drop_pos:
                try:
                    from datetime import datetime
                    scan["menu_auto_start_at"] = datetime.fromisoformat(
                        notice.group(1).decode("ascii").replace("Z", "+00:00")
                    ).timestamp()
                except ValueError:
                    pass
        if events:
            events.sort()
            pos, event = events[-1]
            if event == "in_game":
                scan.pop("menu_auto_start_at", None)
            scan["event_offset"] = start + pos
            scan["disconnected"] = event == "disconnect"
            scan["state"] = "menu" if event == "disconnect" else event
            scan["menu_marker"] = (log_path, start + pos) if event == "menu" else None
        return str(scan.get("state") or "unknown")

    def _extract_log_account_userid(self, line):
        """Roblox userid behind a log line ('' when the line has none).

        The account ownership check uses this: the game_join_loadtime report
        and the join ticket carry the userid even when the client never
        writes the account name anywhere.
        """
        try:
            if not line:
                return ""
            if "game_join_loadtime" in line:
                m = re.search(r"userid:(\d+)", line)
                if m:
                    return str(m.group(1) or "")
            # join ticket: "UserId"%3a<id>%2c"UserName"%3a"<name>"
            m = re.search(r'UserId"?%3a(\d+)', line, re.IGNORECASE)
            return str(m.group(1) or "") if m else ""
        except Exception:
            return ""

    def _extract_log_account_username(self, line):
        """Account name written into a log line ('' when the line has none).

        The join ticket carries the name URL-encoded. The game_join_loadtime
        report only has the userid, so that path is resolved through the
        users API and is a display fallback, not an ownership check.
        """
        try:
            if not line:
                return ""
            m = re.search(r'UserName"?%3a"([A-Za-z0-9_]{1,20})"', line, re.IGNORECASE)
            if m:
                return str(m.group(1) or "").strip().lower()
            if "game_join_loadtime" not in line:
                return ""
            m = re.search(r"userid:(\d+)", line)
            if not m:
                return ""
            from .multi_instance import _username_for_userid
            return str(_username_for_userid(str(m.group(1))) or "").strip().lower()
        except Exception:
            return ""

    def _consume_log_username_validation(self, log_file_path, lines=None):
        try:
            target_username = self._get_target_roblox_username()
            if not target_username:
                return True
            try:
                from .multi_instance import identity_matches
                target_uid = self._log_target_userid(target_username)
            except Exception:
                identity_matches = None
                target_uid = ""
            if not log_file_path:
                return False

            state_map = getattr(self, "_log_username_state_map", None)
            if not isinstance(state_map, dict):
                state_map = {}
                self._log_username_state_map = state_map

            last_guard_username = getattr(self, "_log_username_state_target", None)
            if last_guard_username != target_username:
                state_map.clear()
                self._log_username_state_target = target_username
                # The per-file scan offsets belong to the old username
                # target as well.
                scan_pos_map = getattr(self, "_log_username_scan_pos", None)
                if isinstance(scan_pos_map, dict):
                    scan_pos_map.clear()

            state = state_map.get(log_file_path)
            if state == "rejected":
                return False
            if state == "accepted":
                return True
            if state is None:
                state_map[log_file_path] = "pending"

            # BOUNDED INCREMENTAL SCAN. While a file is pending, every
            # poll used to readlines() the WHOLE file - the MAIN instance's
            # log is the oldest and largest (hundreds of MB after a long
            # session), so each detection tick turned into a multi-megabyte
            # read burst that lagged the panel and kept Antimalware Service
            # Executable busy (the same problem multi_instance._log_username
            # already fixed for its own scan). Now at most ~1 MB
            # is scanned per call, starting where the previous attempt
            # stopped; a hit decides immediately and the tail is picked up
            # as it appears. The join report is written at client startup,
            # so the decision is normally reached within the first chunk.
            if lines is not None:
                lines_to_scan = lines
            else:
                pos_map = getattr(self, "_log_username_scan_pos", None)
                if not isinstance(pos_map, dict):
                    pos_map = {}
                    self._log_username_scan_pos = pos_map
                try:
                    size = os.path.getsize(log_file_path)
                except OSError:
                    size = 0
                scan_pos = int(pos_map.get(log_file_path, 0) or 0)
                if scan_pos > size:
                    scan_pos = 0  # truncated / rotated - start over
                chunk_end = min(size, scan_pos + 1048576)
                data = b""
                if chunk_end > scan_pos:
                    try:
                        with open(log_file_path, "rb") as f:
                            f.seek(scan_pos)
                            data = f.read(chunk_end - scan_pos)
                    except Exception:
                        data = b""
                cut = data.rfind(b"\n")
                if cut == -1:
                    if len(data) == (chunk_end - scan_pos) and chunk_end > scan_pos:
                        # The whole chunk is ONE huge line - skip it (no
                        # join report is ever this long);
                        # without this a pathologic line would stall the
                        # scan at the same offset forever.
                        pos_map[log_file_path] = chunk_end
                    lines_to_scan = []  # no complete line yet
                else:
                    pos_map[log_file_path] = scan_pos + cut + 1
                    lines_to_scan = [raw.decode("utf-8", errors="ignore")
                                     for raw in data[:cut + 1].split(b"\n")]

            for line in (lines_to_scan or []):
                found_uid = self._extract_log_account_userid(line)
                # The name is only a fallback for the mismatch message and
                # old logs; a line with a userid decides by the userid alone.
                found_username = "" if found_uid else self._extract_log_account_username(line)
                if not found_uid and not found_username:
                    continue
                if identity_matches is not None:
                    match = identity_matches(found_uid, found_username, target_uid, target_username)
                else:
                    match = (found_username == target_username) if found_username else None
                if match is None:
                    continue
                if match:
                    state_map[log_file_path] = "accepted"
                    return True

                state_map[log_file_path] = "rejected"
                try:
                    self.append_log(
                        f"[Log Guard] Ignoring log file due to account mismatch. "
                        f"Expected '{target_username}' (userid {target_uid or 'unknown'}), "
                        f"got '{found_username or 'unknown'}' (userid {found_uid or 'unknown'})."
                    )
                except Exception:
                    pass
                return False

            if len(state_map) > 200:
                state_map.clear()
                state_map[log_file_path] = "pending"
            return True
        except Exception as e:
            self.error_logging(e, "Error validating log username guard")
            return True

    def read_log_file(self, log_file_path):
        if not os.path.exists(log_file_path):
            print(f"Log file not found: {log_file_path}")
            return []

        def is_chat_log(line):
            if "ExpChat" in line or "mountClientApp" in line or "Time record" in line or "[Server]" in line:
                excluded_phrases = [
                    "[Merchant]: Mari has arrived on the island...",
                    "[Merchant]: Jester has arrived on the island!!"
                ]
                return not any(phrase in line for phrase in excluded_phrases)
            return False

        if getattr(self, "_last_read_log_file_main", None) != log_file_path:
            self._last_read_log_file_main = log_file_path
            self.last_position = 0
        if not self._consume_log_username_validation(log_file_path):
            return []

        # Line-safe incremental read (binary): the offset is only advanced
        # past COMPLETE "\n"-terminated lines. A text-mode
        # readlines()+tell() could land mid-line while Roblox is still
        # flushing, splitting a line across two reads - a split silently
        # broke the [BloxstrapRPC] biome regex and detection was lost.
        pos = max(0, int(self.last_position or 0))
        try:
            size = os.path.getsize(log_file_path)
        except OSError:
            size = 0
        if pos > size:
            pos = 0

        with open(log_file_path, 'rb') as file:
            file.seek(pos)
            data = file.read()

        cut = data.rfind(b"\n")
        if cut == -1:
            # No complete line yet - do not advance the offset.
            return []
        consumed = data[:cut + 1]
        self.last_position = pos + cut + 1
        lines = consumed.decode("utf-8", errors="ignore").splitlines()

        return [line for line in lines if not is_chat_log(line)]

    def read_log_file_for_detector(self, log_file_path, pos_attr='last_position', filter_chat=False):
        if not os.path.exists(log_file_path):
            return []

        try:
            if getattr(self, f"_last_read_log_file_{pos_attr}", None) != log_file_path:
                setattr(self, f"_last_read_log_file_{pos_attr}", log_file_path)
                setattr(self, pos_attr, 0)
                
            pos = max(0, int(getattr(self, pos_attr, 0) or 0))
            try:
                size = os.path.getsize(log_file_path)
            except OSError:
                size = 0
            if pos > size:
                pos = 0

            # Line-safe incremental read (binary): only consume COMPLETE
            # "\n"-terminated lines. readlines()+tell() could land mid-line
            # while Roblox was still flushing a long line, splitting it
            # across two reads - a split silently broke the
            # "state":"Equipped" aura regex and detection was lost until
            # the next roll. The partial tail stays unconsumed and is read
            # whole on the next poll.
            with open(log_file_path, 'rb') as f:
                f.seek(pos)
                data = f.read()

            cut = data.rfind(b"\n")
            if cut == -1:
                # No complete line yet - keep the offset and wait.
                if not self._consume_log_username_validation(log_file_path):
                    return []
                return []
            if not self._consume_log_username_validation(log_file_path):
                return []
            setattr(self, pos_attr, pos + cut + 1)
            lines = data[:cut + 1].decode("utf-8", errors="ignore").splitlines()

            if filter_chat:
                def is_chat_log(line):
                    if "ExpChat" in line or "mountClientApp" in line:
                        excluded_phrases = [
                            "[Merchant]: Mari has arrived on the island...",
                            "[Merchant]: Jester has arrived on the island!!"
                        ]
                        return not any(phrase in line for phrase in excluded_phrases)
                    return False

                return [line for line in lines if not is_chat_log(line)]

            return lines

        except Exception as e:
            self.error_logging(e, f"read_log_file_for_detector error ({pos_attr})")
            return []

    def read_full_log_file(self, log_file_path):
        if not os.path.exists(log_file_path):
            print(f"Log file not found: {log_file_path}")
            return []

        with open(log_file_path, 'r', encoding='utf-8', errors='ignore') as file:
            lines = file.readlines()
            if not self._consume_log_username_validation(log_file_path, lines):
                return []
            return lines

    def _merge_aura_media(self, data):
        """
        Merge cutscene/music media from the bundled audit snapshot into the
        live-parsed aura data. The main Auras wiki page does NOT embed the
        per-aura cutscene files (those live on each aura's own page), so the
        live parse alone never carries video/music — the audit pass fills
        them in (video_url, music_url, cutscene_note, _fandom_title).
        """
        try:
            snapshot = self._get_default_auras_data()
            if not isinstance(snapshot, dict):
                return data
            merged = 0
            for key, entry in (data or {}).items():
                if not isinstance(entry, dict):
                    continue
                src = snapshot.get(key)
                if not isinstance(src, dict):
                    continue
                touched = False
                # A previous index assigned some mutations to their base aura.
                # A corrected title also needs its own art, sound and description.
                previous = str(entry.get("_fandom_title") or "").replace("_", " ").casefold()
                canonical = str(src.get("_fandom_title") or "").replace("_", " ").casefold()
                if previous and canonical and previous != canonical:
                    for field in ("description", "appearance", "ability", "lore", "image_urls",
                                  "video_url", "video_file", "video_kind", "music_url", "music_file",
                                  "image_collection_url", "image_ingame_url", "image_collection_file",
                                  "image_ingame_file", "aftermath_videos", "cutscene_note", "name"):
                        entry.pop(field, None)
                    for field in ("rarity_name", "obtainment", "obtainment_type"):
                        if src.get(field):
                            entry[field] = src[field]
                for field in ("video_url", "video_file", "video_kind",
                              "aftermath_videos",
                              "music_url", "music_file",
                              "cutscene_note", "description",
                              "appearance", "ability", "lore",
                              "image_collection_url", "image_ingame_url",
                              "image_urls", "name", "rarity_name", "fandom_page", "obtainment_type",
                              "exclusive_biomes", "rarity_is_potion", "quest_reward"):
                    val = src.get(field)
                    if val and not entry.get(field):
                        entry[field] = val
                        touched = True
                # Challenge auras (e.g. Tomorrow — "Obtained after collecting
                # the 7 Radiant Moons") have only a descriptive aura_rarity,
                # no 1/N number. The listing parser falls back to "Exclusive
                # to X (cannot be rolled through breakthrough)", which the
                # Book then shows as an inert badge. Replace it with the
                # descriptive obtention captured from the wiki article.
                description_obt = str(src.get("obtainment") or "").strip()
                if description_obt and not description_obt.lower().startswith(
                    ("exclusive to ", "native to ")
                ):
                    if not str(entry.get("obtainment") or "").strip() or \
                            str(entry.get("obtainment") or "").lower().startswith(
                                ("exclusive to ", "native to ", "obtainment not verified")):
                        entry["obtainment"] = description_obt
                        touched = True
                # biome-locked auras with no rolling chance (Tomorrow):
                # the snapshot's per-article parse can classify them as
                # exclusive but the listing parse still leaves native_biome
                # pointing to the lock. Carry over `is_exclusive` truth so
                # the Book shows the correct "Biome-Exclusive" badge.
                if src.get("is_exclusive") is True and not entry.get("is_exclusive"):
                    entry["is_exclusive"] = True
                    eb = src.get("exclusive_biome")
                    if isinstance(eb, list) and eb and eb[0] != "None" \
                            and (not isinstance(entry.get("exclusive_biome"), list)
                                 or entry["exclusive_biome"][0] == "None"):
                        entry["exclusive_biome"] = list(eb)
                        entry["native_biome"] = ["None", 1]
                    if src.get("obtainment_type") and not entry.get("obtainment_type"):
                        entry["obtainment_type"] = src["obtainment_type"]
                    touched = True
                if src.get("recipe_lines") and "craftable" in (src.get("flags") or []):
                    entry["recipe_lines"] = list(src["recipe_lines"])
                    touched = True
                override = str(src.get("_fandom_title") or "").strip()
                if override:
                    entry["_fandom_title"] = override
                    if src.get("fandom_page"):
                        entry["fandom_page"] = src["fandom_page"]
                    touched = True
                if touched:
                    merged += 1
            if merged:
                print(f"[Fandom] Merged cutscene/music/obtainment media for {merged} auras from the audit snapshot")
        except Exception as e:
            print(f"Aura media merge skipped: {e}")
        return data

    def load_auras_json(self, allow_network: bool = True):
        """Load aura data from Sol's RNG Fandom wiki (primary) or local cache (fallback).

        `allow_network=False` keeps startup instant: the cache or the bundled
        snapshot is returned and `_background_wiki_refresh` fetches the live
        page on a daemon thread once the panel is up."""
        self._aura_source_status = {"source": "unknown", "reachable": False, "error": None}
        fandom_urls = [
            "https://sol-rng.fandom.com/api.php?action=query&prop=revisions&titles=Auras&rvprop=content&rvslots=main&format=json&formatversion=2",
            "https://sol-rng.fandom.com/api.php?action=parse&page=Auras&prop=wikitext&format=json",
            "https://sol-rng.fandom.com/wiki/Auras?action=raw",
        ]
        local_cache_path = APPDATA_BASE / "cache" / "auras_fandom.json"
        snapshot = self._repair_known_aura_metadata(deepcopy(self._get_default_auras_data()))

        auto_update = self.config.get("auto_update_biome_aura_data", True) if hasattr(self, "config") and isinstance(self.config, dict) else True
        auto_update = bool(auto_update) and bool(allow_network)

        fandom_http_ok = False
        if auto_update:
            try:
                for fandom_url in fandom_urls:
                    r = fandom_get(fandom_url, timeout=15, allow_redirects=False)
                    if r is None or not r.ok:
                        continue
                    fandom_http_ok = True
                    wikitext = fandom_wikitext(r)
                    if not wikitext.strip():
                        continue
                    data = self._repair_known_aura_metadata(self._parse_fandom_auras(wikitext))
                    if not valid_aura_index(data, snapshot):
                        continue
                    # Cross-enrich aura biome links from the Biomes page so
                    # native/exclusive mapping is complete, not guessed.
                    try:
                        biome_wiki = getattr(self, "_fandom_biome_wikitext", "")
                        if not biome_wiki:
                            _rr = fandom_get(
                                "https://sol-rng.fandom.com/api.php?action=parse&page=Biomes&prop=wikitext&format=json",
                                timeout=10, allow_redirects=False,
                            )
                            if _rr is not None and _rr.ok:
                                biome_wiki = fandom_wikitext(_rr)
                        if biome_wiki:
                            self._fandom_biome_wikitext = biome_wiki
                            self._enrich_auras_from_biomes(data, self._parse_fandom_biomes_page(biome_wiki))
                            normalize_season_auras(data)
                    except Exception as enrich_exc:
                        print(f"Aura/biome enrichment skipped: {enrich_exc}")
                    if valid_aura_index(data, snapshot):
                        data = self._merge_aura_media(data)
                        for key, entry in snapshot.items():
                            if key not in data and isinstance(entry, dict):
                                data[key] = dict(entry)
                        try:
                            local_cache_path.parent.mkdir(parents=True, exist_ok=True)
                            temp_path = local_cache_path.with_suffix(".json.tmp")
                            with open(temp_path, "w", encoding="utf-8") as f:
                                json.dump(data, f, ensure_ascii=False, indent=2)
                            os.replace(temp_path, local_cache_path)
                        except Exception:
                            pass
                        self._aura_source_status = {"source": "fandom", "reachable": True, "error": None}
                        print(f"[Fandom] Loaded {len(data)} aura records at startup")
                        return data
            except Exception as e:
                print(f"Fandom aura fetch failed: {e}")

        # Fallback: load from local cache
        for cache_path in (local_cache_path,):
            if not os.path.exists(cache_path):
                continue
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if valid_aura_index(data, snapshot):
                        data = self._repair_known_aura_metadata(data)
                        data = self._merge_aura_media(data)
                        self._aura_source_status = {"source": "fandom_cache", "reachable": fandom_http_ok, "error": "Fandom responded but its aura data could not be parsed" if fandom_http_ok else "Fandom unavailable"}
                        for item in data.values():
                            if isinstance(item, dict):
                                item.setdefault("_metadata_source", "fandom_cache")
                        for key, entry in snapshot.items():
                            data.setdefault(key, entry)
                        return data
            except Exception:
                pass

        self._aura_source_status = {
            "source": "fandom_snapshot",
            "reachable": fandom_http_ok,
            "error": ("Incomplete Fandom aura data" if fandom_http_ok else "Fandom unavailable") if auto_update else None,
        }
        return snapshot

    def _background_wiki_refresh(self, delay: float = 2.5):
        """Refresh Fandom aura + biome data without blocking the window.

        The cached/bundled data is already active, so a dead or slow line only
        costs the timeout of this daemon thread — never the panel or Start.
        """
        try:
            time.sleep(max(0.0, float(delay)))
            # Tracker.__init__ builds the logging/last_sent state after this
            # thread is spawned; never touch it before it exists.
            for _ in range(60):
                if hasattr(self, "_log_lock") and hasattr(self, "last_sent") and hasattr(self, "biome_counts"):
                    break
                time.sleep(0.25)
            if not self.config.get("auto_update_biome_aura_data", True) and not self.config.get("auto_update_biome_data", True):
                return
            self._request_biome_refresh()
            if self.config.get("auto_update_biome_aura_data", True):
                try:
                    auras = self.load_auras_json()
                    if isinstance(auras, dict) and auras:
                        self.auras_data = auras
                        self._fandom_aura_detail_cache = {}
                        self.append_log(f"[Fandom] Auras refreshed in the background ({len(auras)} records).")
                except Exception as exc:
                    self.error_logging(exc, "_background_wiki_refresh: auras")
        except Exception as exc:
            try:
                self.error_logging(exc, "_background_wiki_refresh")
            except Exception:
                pass

    def _request_biome_refresh(self, *, unknown=False):
        if getattr(self, "_offline_watch_active", False) or not self.config.get("auto_update_biome_data", True):
            return
        lock = self._biome_refresh_lock
        if not lock.acquire(blocking=False):
            return
        now = time.monotonic()
        if self._biome_refresh_failed or (unknown and self._biome_refresh_for_unknown):
            delay = 90
        else:
            delay = 0 if unknown else 1800
        if self._biome_refresh_started is not None and now - self._biome_refresh_started < delay:
            lock.release()
            return
        self._biome_refresh_started = now
        self._biome_refresh_for_unknown = unknown
        try:
            threading.Thread(target=self._refresh_biome_catalog, name="BiomeWikiRefresh", daemon=True).start()
        except Exception:
            lock.release()
            raise

    def _refresh_biome_catalog(self):
        try:
            data = self.load_biome_data()
            self._biome_refresh_failed = self._biome_source_status.get("source") != "fandom"
            if self._biome_refresh_failed:
                return
            new_names = data.keys() - self.biome_data.keys()
            for name in new_names - {"NORMAL"}:
                self.config.setdefault("biome_notifier", {}).setdefault(name, "Message")
            self.biome_data = {**self.biome_data, **data}
            self._fandom_biomes_wikitext_cache = self._fandom_biome_wikitext
            self._fandom_biome_detail_cache = {}
            if new_names:
                self.append_log("[Fandom] Added biomes: " + ", ".join(map(biome_display_name, sorted(new_names))))
            callback = getattr(self, "on_stats_update", None)
            if callable(callback):
                callback()
        except Exception as exc:
            self._biome_refresh_failed = True
            self.error_logging(exc, "Could not refresh the Fandom biome catalog.")
        finally:
            self._biome_refresh_lock.release()

    @staticmethod
    def _repair_known_aura_metadata(data):
        """Normalize legacy cache records without inventing rare details."""
        if not isinstance(data, dict):
            return data
        # Known parser artifact: the Fandom Auras page names some gallery
        # images with variant suffixes, so ▣ PIXELATION ▣ got keyed under
        # "PixelationStatic" (from its collection image) instead of the real
        # aura name — lookups for "Pixelation" then missed entirely (no
        # rarity/source in the webhook, no ping). The record IS the base
        # aura: 1 in 1,073,741,824 (Transcendent), 1 in 536,870,912 in
        # Cyberspace. Repair the key and its native biome so lookups hit.
        _pixelation = data.pop("PixelationStatic", None)
        if isinstance(_pixelation, dict):
            _base = data.get("Pixelation")
            if not isinstance(_base, dict):
                _pixelation["native_biome"] = ["CYBERSPACE", 2]
                data["Pixelation"] = _pixelation
            else:
                for _field in ("rarity", "rarity_name", "obtainment", "obtainment_type"):
                    if not _base.get(_field) and _pixelation.get(_field):
                        _base[_field] = _pixelation[_field]
        # More parser artifacts. Record keys must match the name the game
        # actually writes into the Roblox log ("state":"Equipped \"...\"");
        # an audit of real logs found exactly two more mismatches:
        #   - the crafted mutation is written as "Atlas_A.T.L.A.S." — the
        #     wiki gallery image name added a bogus "Static" suffix;
        #   - the Easter 2026 aura is written as "Aegis_EGGIS" — the wiki
        #     page lists it as just "Eggis".
        # ("Static"-suffixed records can never be matched by log names, so
        # they are harmless dead weight — but these two had NO reachable
        # record under the real game name at all.)
        _atlas_mut = data.pop("Atlas_A.T.L.A.S.Static", None)
        if isinstance(_atlas_mut, dict) and not isinstance(data.get("Atlas_A.T.L.A.S."), dict):
            data["Atlas_A.T.L.A.S."] = _atlas_mut
        _eggis = data.pop("Eggis", None)
        if isinstance(_eggis, dict) and not isinstance(data.get("Aegis_EGGIS"), dict):
            data["Aegis_EGGIS"] = _eggis
        # Sol's Book labels (verified against the live wiki):
        # "Fragments of the Crimson Moon" is ONLY obtainable from Red Moon
        # Potion I (1 in 1,000) and Red Moon Potion II (1 in 100) — fixed
        # chance, not affected by luck, NOT craftable. The craftable recipe
        # belongs to its separate Challenged+ form 紅月の災厄
        # (Calamity of the Crimson Moon), keyed
        # "Fragments_of_the_Crimson_Moon|紅月の災厄" in the dataset. Older
        # parser passes stamped "craftable" onto the base aura because its
        # chance field mentions a potion — that made Sol's Book show a
        # "Crafting" badge on a potion-only aura.
        _fcm = data.get("Fragments_of_the_Crimson_Moon")
        if isinstance(_fcm, dict):
            _flags = _fcm.get("flags")
            if isinstance(_flags, list) and "craftable" in _flags:
                _fcm["flags"] = [f for f in _flags if f != "craftable"]
            if "red moon potion" not in str(_fcm.get("obtainment", "")).lower():
                _fcm["obtainment"] = ("From Red Moon Potion I (1 in 1,000) · "
                                      "From Red Moon Potion II (1 in 100) — "
                                      "fixed chance, not affected by luck")
            _fcm["obtainment_type"] = "potion"
            _fcm["rarity_is_potion"] = True
        _fcm_mut = data.get("Fragments_of_the_Crimson_Moon|紅月の災厄")
        if isinstance(_fcm_mut, dict):
            # The raw key is a wiki-link artifact; give the record its real
            # display name (the craftable mutated form, NOT the base aura).
            _fcm_mut["name"] = "Calamity of the Crimson Moon (紅月の災厄)"
            _fcm_mut["_fandom_title"] = "Calamity of the Crimson Moon"
            _fcm_mut["obtainment_type"] = "craftable"
            _fcm_mut["flags"] = ["craftable"]
            if not str(_fcm_mut.get("obtainment", "")).strip():
                _fcm_mut["obtainment"] = "Crafted at Jake's Workshop"
                _fcm_mut["obtainment_type"] = "craftable"
        # The Summer 2026 event aura was renamed "Taverna" -> "Osteria" (the
        # old name is an alcohol reference Roblox censors). The Auras page
        # still writes the link label as "Taverna|OSTERIA", so the parser
        # keyed the record under that artifact (older snapshots use plain
        # "TAVERNA") and lookups by the real game name "Osteria" always
        # missed it.
        _osteria = data.pop("Taverna|OSTERIA", None)
        for _stale in ("TAVERNA", "Taverna"):
            _old = data.pop(_stale, None)
            if _osteria is None:
                _osteria = _old
        if isinstance(_osteria, dict) and not isinstance(data.get("Osteria"), dict):
            _osteria["name"] = "Osteria"
            data["Osteria"] = _osteria
        for item in data.values():
            if not isinstance(item, dict):
                continue
            # A legacy cache cannot distinguish native from exclusive: the
            # old parser put every biome mention in exclusive_biome. Never
            # silently reinterpret it. Keep it as an unverified hint until
            # the individual Fandom page is parsed.
            if "native_biome" not in item:
                item["native_biome"] = ["None", 1]
                if item.get("exclusive_biome") and item["exclusive_biome"][0] != "None":
                    item["_metadata_quality"] = "legacy_biome_unverified"
            native = item.get("native_biome")
            exclusive = item.get("exclusive_biome")
            if not item.get("obtainment"):
                if isinstance(exclusive, list) and exclusive and exclusive[0] != "None":
                    item["obtainment"] = f"Exclusive to {exclusive[0]} (obtainment not verified)"
                    item["obtainment_type"] = "exclusive_unverified"
                elif isinstance(native, list) and native and native[0] != "None":
                    item["obtainment"] = f"Native to {native[0]} (obtainment not verified)"
                    item["obtainment_type"] = "native_unverified"
                else:
                    item["obtainment"] = "Obtainment details unavailable in cached index"
                    item["obtainment_type"] = "unknown"
            # native_biome / exclusive_biome [1] is the in-biome LUCK
            # MULTIPLIER ("x2" = twice as easy there); the raw 1-in-N value
            # belongs to the native_rarity field. Older enrichment wrote the
            # 1-in-N into the multiplier slot — records that carry the
            # dedicated native_rarity field let us detect and convert them
            # on load, so stale caches heal themselves.
            rarity_val = item.get("rarity")
            native_rarity_val = item.get("native_rarity")
            if native_rarity_val and rarity_val and rarity_val != native_rarity_val:
                for field in ("native_biome", "exclusive_biome"):
                    pair = item.get(field)
                    if not (isinstance(pair, list) and len(pair) >= 2):
                        continue
                    if pair[1] != native_rarity_val:
                        continue
                    try:
                        pair[1] = max(1, round(float(rarity_val) / float(native_rarity_val)))
                    except (TypeError, ValueError, ZeroDivisionError):
                        pass
        # These fixed-rarity DREAMSPACE auras are listed in the Fandom
        # reference table but older local caches omitted their biome field.
        known = {"★": (100, "UNIQUE"), "★★": (1000, "LEGENDARY"), "★★★": (10000, "MYTHIC")}
        for name, (rarity, tier) in known.items():
            if name in data and isinstance(data[name], dict):
                data[name]["rarity"] = rarity
                data[name]["is_exclusive"] = True
                data[name]["exclusive_biome"] = ["DREAMSPACE", 1]
                data[name]["native_biome"] = ["None", 1]
                data[name]["native_rarity"] = rarity
                data[name]["exclusive_biomes"] = ["DREAMSPACE"]
                data[name]["obtainment_type"] = "exclusive_unverified"
                data[name]["rarity_name"] = tier
                data[name]["obtainment"] = "Exclusive to DREAMSPACE (obtainment not verified)"
        return normalize_season_auras(data)

    @staticmethod
    def _old_repair_known_aura_metadata(data):
        # These fixed-rarity DREAMSPACE auras are listed in the Fandom
        # reference table but older local caches omitted their biome field.
        known = {
            "★": (100, "MYTHIC"),
            "★★": (1000, "MYTHIC"),
            "★★★": (10000, "MYTHIC"),
        }
        if isinstance(data, dict):
            for name, (rarity, tier) in known.items():
                if name in data and isinstance(data[name], dict):
                    data[name]["rarity"] = rarity
                    data[name]["native_biome"] = ["DREAMSPACE", 1]
                    data[name]["exclusive_biome"] = ["None", 1]
                    data[name]["rarity_name"] = tier
        return data

    def _parse_fandom_aura_page(self, wikitext, aura_name):
        """Parse one aura article ({{Aura Infobox}} + Profile section).

        The wiki distinguishes:
          - aura_rarity   -> global rolling chance (the index number)
          - native_rarity -> chance inside the required biome
          - rarity_name   -> wiki rarity class ({{Rarity|X}}), never number-derived
          - required      -> native/required biome
        Everything returned is clean human-readable text (no raw markup).
        """
        import re
        text = str(wikitext or "")

        def clean(value):
            v = re.sub(r"<gallery[^>]*>.*?</gallery>", " ", str(value or ""), flags=re.S | re.I)
            # HTML comments hide legacy/hidden chances (e.g. Glitched's
            # commented-out "1 in 366,303,300,000") - never parse them.
            v = re.sub(r"<!--.*?-->", " ", v, flags=re.S)
            v = re.sub(r"<ref[^>]*/>", "", v)
            v = re.sub(r"<ref[^>]*>.*?</ref>", "", v, flags=re.S)
            v = re.sub(r"\[\[File:[^\]]*\]\]", " ", v, flags=re.I)
            v = re.sub(r"\[\[Image:[^\]]*\]\]", " ", v, flags=re.I)
            v = re.sub(r"<[^>]+>", " ", v)
            v = re.sub(r"https?://\S+", "", v)
            v = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", v)
            v = re.sub(r"\[\[([^\]]+)\]\]", r"\1", v)
            v = re.sub(r"\{\{(?:Rarity|Biome|Aura|Items?|Effect|NPC)\|([^{}]+)\}\}",
                       lambda m: m[1].split("|")[-1], v, flags=re.I)
            v = re.sub(r"\{\{User\|([^{}|]+)(?:\|[^{}]*)?\}\}", r"\1", v)
            for _ in range(6):
                if "{{" not in v:
                    break
                v = re.sub(r"\{\{[^{}]*\}\}", " ", v)
            v = v.replace("'''", "").replace("''", "")
            return re.sub(r"\s+", " ", v).strip()

        def find_template(name):
            low = text.lower()
            begin = low.find("{{" + name.lower())
            if begin < 0:
                begin = low.find("{{" + name.lower().replace(" ", "_"))
            if begin < 0:
                return None
            depth = 0
            i = begin
            while i < len(text) - 1:
                token = text[i:i + 2]
                if token == "{{":
                    depth += 1; i += 2; continue
                if token == "}}":
                    depth -= 1; i += 2
                    if depth == 0:
                        return text[begin:i]
                    continue
                i += 1
            return None

        def protect_pipes(body):
            """Hide | separators inside [[wikilinks]] and <gallery> blocks so
            they are not mistaken for template parameter separators."""
            out = []
            i = 0
            low = body.lower()
            while i < len(body):
                if body[i:i + 2] == "[[":
                    j = body.find("]]", i)
                    if j < 0:
                        out.append(body[i:])
                        break
                    out.append(body[i:j + 2].replace("|", "\x00"))
                    i = j + 2
                    continue
                if low.startswith("<gallery", i):
                    j = low.find("</gallery>", i)
                    if j < 0:
                        out.append(body[i:])
                        break
                    out.append(body[i:j + 10].replace("|", "\x00"))
                    i = j + 10
                    continue
                out.append(body[i])
                i += 1
            return "".join(out)

        def split_params(body):
            body = protect_pipes(body)
            parts, current, depth, i = [], [], 0, 0
            while i < len(body):
                token = body[i:i + 2]
                if token == "{{":
                    depth += 1; current.append(token); i += 2; continue
                if token == "}}":
                    depth = max(0, depth - 1); current.append(token); i += 2; continue
                if body[i] == "|" and depth == 0:
                    parts.append("".join(current)); current = []; i += 1; continue
                current.append(body[i]); i += 1
            parts.append("".join(current))
            return [part.replace("\x00", "|") for part in parts]

        info = {}
        # The wiki uses two spellings of the same template: "{{Aura Infobox}}"
        # and "{{Aura_Infobox}}" (the newer pages use the underscore).
        box = find_template("Aura Infobox") or find_template("Aura_Infobox")
        fields = {}
        if box:
            for part in split_params(box[2:-2]):
                if "=" in part:
                    key, value = part.split("=", 1)
                    fields[key.strip().lower().replace(" ", "_")] = value.strip()
        else:
            for m in re.finditer(
                r"\|\s*(title1?|aura_rarity|native_rarity|rarity_name|required|native_biome)\s*=\s*([^\n|]+)",
                text[:6000], re.I,
            ):
                fields.setdefault(m.group(1).strip().lower(), m.group(2).strip())

        title = clean(fields.get("title1") or fields.get("title") or "")
        if title:
            info["name"] = title

        def parse_chance(value):
            v = clean(value)
            m = re.search(r"1\s*in\s*([\d,]+)", v, re.I)
            if m:
                return int(m.group(1).replace(",", ""))
            return None

        global_r = parse_chance(fields.get("aura_rarity", ""))
        native_r = parse_chance(fields.get("native_rarity", ""))
        aura_note = clean(fields.get("aura_rarity", ""))

        # Potion / item sources: "1 in 1000 from [[Red Moon Potions#Red_Moon_Potion_I|…]]".
        # Only segments naming an explicit source count as potion sources -
        # a bare "1 in 900" chance is a normal roll, not a craft.
        potion_sources = []
        for seg in re.split(r"<br>|<abbr", str(fields.get("aura_rarity", ""))):
            if ">" in seg:
                seg = seg.split(">", 1)[1]
            m_ch = re.search(r"1\s*in\s*([\d,]+)", seg, re.I)
            if not m_ch:
                continue
            m_src = re.search(r"from\s+\[\[([^\]|#]+)(?:#([^\]|]+))?", seg, re.I)
            if not m_src and not re.search(r"\{\{Items\|", seg, re.I):
                continue  # plain roll chance - keep out of potion_sources
            chance_n = int(m_ch.group(1).replace(",", ""))
            if m_src:
                src_name = (m_src.group(2) or m_src.group(1)).replace("_", " ").strip()
                src_name = re.sub(r"\s+", " ", src_name)
            else:
                m_it = re.search(r"\{\{Items\|([^|}]+)", seg)
                src_name = clean(m_it.group(1)) if m_it else ""
            potion_sources.append((chance_n, src_name))
        # "(Fixed)" chances belong to potions/crafts (Memory, Oblivion), not
        # rolls. The marker lives in the <abbr title="..."> attribute, which
        # clean() strips - match on the RAW field.
        fixed_chance = bool(re.search(r"\(\s*Fixed", str(fields.get("aura_rarity", "")), re.I))
        required_raw = fields.get("required") or fields.get("native_biome") or ""
        rarity_name = clean(fields.get("rarity_name", ""))
        if rarity_name and len(rarity_name) < 24:
            info["rarity_name"] = rarity_name

        info["global_rarity"] = global_r
        info["native_rarity"] = native_r
        if global_r is not None and ((potion_sources and all(src for _n, src in potion_sources)) or fixed_chance):
            info["rarity_is_potion"] = True
        # The advertised number: wiki's aura_rarity (index number); the native
        # chance is kept separately and surfaced in the UI next to it.
        info["rarity"] = global_r if global_r is not None else native_r

        required_biome = re.sub(r"\s+", " ", clean(required_raw)).upper().replace("SANDSTORM", "SAND STORM")
        # A challenge aura (e.g. Tomorrow "Obtained after collecting the 7
        # Radiant Moons inside The Radiant Forest") has no rolling chance at
        # all. When a `required` biome exists, the aura is biome-locked and
        # must be classified as exclusive — otherwise it leaks as a native
        # "1 in 0" roll that the Sol's Sim misapplies as an everywhere roll.
        descriptive_only = global_r is None and native_r is None
        exclusive = bool(re.search(r"\bN/A\b", aura_note, re.I)) or (global_r is None and native_r is not None) \
            or (descriptive_only and bool(required_biome) and required_biome not in ("NONE", "N/A", ""))
        # Trust the catalogue: auras locked to one world (e.g. Limbo auras
        # like Anima) must not be described as obtainable "anywhere".
        try:
            auras_index = getattr(self, "auras_data", None)
            if isinstance(auras_index, dict) and auras_index:
                idx_key = str(aura_name or "").strip()
                idx_entry = auras_index.get(idx_key) or auras_index.get(idx_key.replace(" ", "_"))
                if isinstance(idx_entry, dict) and idx_entry.get("is_exclusive"):
                    exclusive = True
                    eb = idx_entry.get("exclusive_biome") or ["None", 1]
                    if eb[0] != "None" and (not required_biome or required_biome in ("NONE", "N/A", "")):
                        required_biome = str(eb[0])
        except Exception:
            pass
        if required_biome and required_biome not in ("NONE", "N/A", ""):
            if exclusive:
                info["is_exclusive"] = True
                info["exclusive_biome"] = [required_biome, 1]
                info["exclusive_biomes"] = [required_biome]
                info["native_biome"] = ["None", 1]
                info["obtainment_type"] = "exclusive"
            else:
                info["is_exclusive"] = False
                info["native_biome"] = [required_biome, (global_r / native_r) if (global_r and native_r) else 1]
                info["exclusive_biome"] = ["None", 1]
                info["obtainment_type"] = "native"
        elif exclusive:
            info["is_exclusive"] = True
            info["obtainment_type"] = "exclusive"

        profile = re.search(r"(?m)^=+\s*Profile\s*=+\s*\n(.*?)(?=\n=+\s*[^=\n]+\s*=+|\Z)", text, re.I | re.S)
        desc = clean(profile.group(1)) if profile else ""
        if desc:
            info["description"] = desc
        # The wiki writes more than the Profile line for most auras: an
        # "Appearance" paragraph (how the aura looks in game) and sometimes an
        # "Ability: X" section. Both are real reference text and belong in
        # the book, so they are read into their own fields.
        placeholder = {"tba", "tbd", "empty", "none", "???", "...", "-", "n/a", "[link here]", "someone add a desc"}

        def _usable(value):
            v = str(value or "").strip()
            return bool(v) and v.lower() not in placeholder and len(v) >= 8

        appearance = re.search(
            r"(?m)^=+\s*Appearance\s*=+\s*\n(.*?)(?=\n=+\s*[^=\n]+\s*=+|\Z)", text, re.I | re.S)
        if appearance:
            app_text = clean(re.split(r"\{\{\s*Notes?\s*\|", appearance.group(1), flags=re.I)[0])
            if _usable(app_text):
                info["appearance"] = app_text

        ability_parts = []
        for m in re.finditer(
                r"(?m)^=+\s*(Abilit(?:y|ies)(?:\s*[:|][^=\n]*)?)\s*=+\s*\n(.*?)(?=\n=+\s*[^=\n]+\s*=+|\Z)",
                text, re.I | re.S):
            body_raw = m.group(2)
            # Old versions in a sibling tab can describe a completely different kit.
            if re.search(r"\|-\|\s*Current\s*=", body_raw, re.I):
                body_raw = re.split(r"\|-\|\s*(?:Previous|Old)\s*=", body_raw, flags=re.I)[0]
                body_raw = re.sub(r"\|-\|\s*Current\s*=", "", body_raw, flags=re.I)
            body_raw = re.sub(r"(?ms)^[ \t]*\{\|.*?^[ \t]*\|\}", "", body_raw)
            body_raw = re.sub(r"\{\{#tag:\s*tabber\s*\|\s*","|-|", body_raw, flags=re.I)
            body_raw = re.sub(r"\{\{!\}\}\s*-\s*\{\{!\}\}\s*", "|-|", body_raw)
            for i, part in enumerate(re.split(r"\|-+\|", body_raw)):
                # '=' in a span's style attribute is not a tab separator.
                label = ""
                if i:
                    tab = re.match(r"\s*([^<=\n]{1,120})=\s*", part)
                    if tab:
                        label = clean(tab[1])
                        part = part[tab.end():]
                desc = clean(part).replace("}}", "").lstrip("* ").strip()
                desc = re.sub(r"^[^.:]{1,90}\bhas\s+(?:\d+|one|two|three|four|five|six)\s+abilit(?:y|ies)\s*:\s*",
                              "", desc, flags=re.I)
                if _usable(desc):
                    prefix = f"{label} — " if label and label.casefold() not in desc[:len(label)+12].casefold() else ""
                    ability_parts.append(prefix + desc)
        if ability_parts:
            info["ability"] = "\n\n".join(ability_parts)

        # The {{Quote|1=...|2=Description}} template at the top of the article
        # is the wiki's own flavour text for the aura.
        quote = find_template("Quote")
        if quote:
            # The template head is "{{Quote" (sometimes followed by a newline
            # before the first "|"), so the name is cut off before splitting.
            inner = quote[2:-2]
            sep = inner.find("|")
            q_parts = split_params(inner[sep + 1:]) if sep >= 0 else []
            q_raw = q_parts[0] if q_parts else ""
            q_raw = re.sub(r"^\s*1\s*=\s*", "", q_raw)
            q_text = clean(q_raw)
            if _usable(q_text):
                info["lore"] = q_text
        # A challenge aura's Profile section IS the obtention (e.g. Tomorrow:
        # "It can only be obtained after rolling the 7 Radiant Moons inside
        # The Radiant Forest"). The auto-generated "Exclusive to X (N/A)"
        # stub must never overwrite it — the first narrative sentence of
        # Profile carries the real condition.
        if descriptive_only and desc and not aura_note.lower().startswith(
                ("1 in", "1/")) and not info.get("obtainment"):
            first_sent = re.split(r"(?<=[.!?])\s", desc, maxsplit=1)[0].strip()
            if first_sent and len(first_sent) >= 12:
                info["obtainment"] = first_sent
                info["obtainment_type"] = info.get("obtainment_type") or "exclusive"

        if potion_sources or fixed_chance or "crafted" in aura_note.lower():
            info["potion_sources"] = [{"chance": n, "source": s} for n, s in potion_sources]
            if potion_sources:
                info["obtainment"] = " · ".join(
                    f"From {s} (1 in {n:,})" if s else f"1 in {n:,}"
                    for n, s in potion_sources
                )
            # A potion chance table on the page means the aura comes FROM a
            # potion (fixed chance). Only an explicit "Crafted" note means
            # the aura itself is a Workshop craft.
            info["obtainment_type"] = "craftable" if "crafted" in aura_note.lower() else "potion"
            if global_r is not None and all(src for _n, src in potion_sources):
                # The stored number is the potion chance, not a roll chance.
                info["rarity_is_potion"] = True

        notice = find_template("Aura Notice")
        if notice:
            nparams = {}
            for part in split_params(notice[2:-2]):
                if "=" in part:
                    k, v = part.split("=", 1)
                    nparams[k.strip().lower()] = v.strip()
            reason = clean(nparams.get("reason", ""))
            date = clean(nparams.get("date", ""))
            ntype = clean(nparams.get("type", "")) or "Unobtainable"
            msg = f"{ntype} (since {date})" if date else ntype
            if reason:
                msg += f" — {reason}"
            info["obtainment"] = msg
            info["obtainment_type"] = info.get("obtainment_type") or "unobtainable"
        if not info.get("obtainment"):
            if exclusive and required_biome:
                chance = f"1 in {native_r:,}" if native_r else "N/A"
                info["obtainment"] = f"Exclusive to {required_biome} ({chance}); cannot be rolled via breakthrough elsewhere."
            elif global_r and native_r and required_biome:
                info["obtainment"] = f"1 in {global_r:,} anywhere (breakthrough) · 1 in {native_r:,} in {required_biome}."
            elif global_r and info.get("rarity_is_potion"):
                info["obtainment"] = f"1 in {global_r:,} (fixed chance - from a potion/craft, not a normal roll)."
            elif global_r:
                info["obtainment"] = f"1 in {global_r:,} (any biome, standard roll)."
            elif aura_note:
                info["obtainment"] = aura_note
        if info.get("obtainment"):
            info["obtainment"] = str(info["obtainment"])

        video_ext = (".mp4", ".webm", ".ogg", ".wav", ".mp3")
        gallery_files = [f.strip() for f in re.findall(r"\[\[File:([^|\]]+)", text)]

        # "Opening Cutscene" videos: [[File:DreamcatcherCutscene.mp4]] —
        # resolved via Special:FilePath (follows the wiki redirect to the CDN
        # static.wikia.nocookie.net URL, so the frontend can stream it).
        # The cutscene video is taken ONLY from the page's "Opening Cutscene"
        # section (or a cutscene/opening-named file) — never "the first video
        # on the page", which used to pick Ability-showcase videos and label
        # them as cutscenes.
        video_file = None
        cs_sec = re.search(
            r"(?m)^=+[^\n=]*?Opening Cutscene[^\n=]*?=+\s*\n(.*?)(?=\n=+[^\n=]+=+|\Z)",
            text, re.I | re.S,
        )
        if cs_sec:
            sec_text = cs_sec.group(1)
            cs_vid = re.search(r"\[\[File:([^|\]]+\.(?:mp4|webm|mov|ogv))(?:\|([^\]]*))?\]\]", sec_text, re.I)
            if cs_vid:
                video_file = cs_vid.group(1).strip()
            if video_file is None:
                cs_gif = re.search(r"\[\[File:([^|\]]+\.gif)(?:\|([^\]]*))?\]\]", sec_text, re.I)
                if cs_gif:
                    video_file = cs_gif.group(1).strip()
        if video_file is None:
            for m4 in re.finditer(r"\[\[File:([^|\]]+\.(?:mp4|webm))(?:\|([^\]]*))?\]\]", text, re.I):
                vname = m4.group(1).strip()
                vcap = (m4.group(2) or "").lower()
                if "cutscene" in vname.lower() or "cutscene" in vcap or "opening" in vcap:
                    video_file = vname
                    break
        # NOTE: deliberately NO "first video in the gallery" fallback — that
        # picked Ability videos. When no confirmed cutscene video exists,
        # video_url stays unset and the verified snapshot
        # (auras_fandom.json) fills it in via _merge_aura_media.
        if video_file:
            info["video_url"] = _wiki_file_url(video_file)
            info["video_file"] = video_file
            info["video_kind"] = "opening"

        aftermath_section = re.search(
            r"(?m)^=+[^\n=]*?\bAftermath\b[^\n=]*?=+\s*\n(.*?)(?=\n=+[^\n=]+=+|\Z)",
            text, re.I | re.S,
        )
        if aftermath_section:
            clips = []
            seen = set()
            for match in re.finditer(r"(?:\[\[)?(?:File|Image):([^|\]\n]+\.(?:mp4|webm|mov|ogv))(?:\|([^\]\n]*))?", aftermath_section.group(1), re.I):
                name = match.group(1).strip()
                if name.casefold() in seen:
                    continue
                seen.add(name.casefold())
                clips.append({"url": _wiki_file_url(name), "file": name})
            if clips:
                info["aftermath_videos"] = clips

        # Theme music: the infobox carries it either as a gallery file or as
        # the |music_name= field (a YouTube link plus [[File:X.mp3]]).
        audio = None
        for _m in re.finditer(r"\[\[File:([^|\]]+\.(?:mp3|ogg|oga|wav))(?:\|[^\]]*)?\]\]", text, re.I):
            audio = _m.group(1).strip()
            break
        if audio:
            info["music_url"] = _wiki_file_url(audio)
            info["music_file"] = audio
        else:
            for name in gallery_files:
                if name.lower().endswith((".ogg", ".oga", ".mp3", ".wav")):
                    info["music_url"] = _wiki_file_url(name)
                    info["music_file"] = name
                    break

        # Cutscene section text — the heading is often a wikilink:
        # "=== [[Opening Cutscenes|Opening Cutscene]] ===" (cs_sec was already
        # captured above for the video selection).
        if cs_sec:
            note = clean(cs_sec.group(1))
            if note and note.lower() != "none":
                info["cutscene_note"] = note

        # ── Images of the aura ─────────────────────────────────────────
        # The wiki stores the aura pictures in the infobox as a gallery:
        #   |image1=<gallery>
        #   ReworkedLumiColl.gif|Collection
        #   ReworkedLumiInGame.gif|In-game
        #   </gallery>
        # The "File:" prefix is optional there, so a plain [[File:...]]
        # scan never sees them — the collection icon used to fall back to
        # "the first file on the page", which is an inventory screenshot or
        # even a video (Arachnophobia's .mov opening). The captions are the
        # reliable source, so the galleries are parsed and classified.
        def _gallery_entries(raw):
            """Entries of the infobox image1 field.

            The wiki uses three shapes here: a <gallery> with captions
            ("ReworkedLumiColl.gif|Collection"), a single file name
            ("image1=Stellaaura.jpg") and the same with the "File:" prefix
            ("image1=File:Duke_Ingame.png"). A single file without a caption
            IS the aura's own picture.
            """
            raw = str(raw or "").strip()
            if not raw:
                return []
            inner = re.sub(r"</?gallery[^>]*>", " ", raw).strip()
            out = []
            for line in inner.splitlines():
                s = line.strip()
                if not s or s.startswith("|-") or s.startswith("=") or s.startswith("{{"):
                    continue
                m = re.match(r"(?:File:)?([^|\n]+?)\s*\|\s*(.*)$", s)
                if m:
                    name = m.group(1).strip()
                    caption = re.sub(r"\{\{[^{}]*\}\}", "", m.group(2)).strip()
                elif re.match(r"[^|\n]+\.(?:png|gif|jpe?g|webp|bmp|svg)$", s, re.I):
                    name = re.sub(r"^File:", "", s, flags=re.I).strip()
                    caption = ""
                else:
                    continue
                if not re.fullmatch(r"[^\[\]{}<>|]+\.(?:gif|png|jpe?g|webp|bmp|avif)", name, re.I):
                    continue
                # The wiki uses "Placeholder.png" for auras whose picture is
                # not made yet — it must never become the preview.
                if "placeholder" in name.lower():
                    continue
                out.append((name, caption))
            return out

        def _pick(entries, *keywords):
            for name, caption in entries:
                low = (caption or "").lower()
                if any(k in low for k in keywords):
                    return name
            for name, caption in entries:
                low = (name or "").lower()
                if any(k in low for k in keywords):
                    return name
            return ""

        infobox_entries = _gallery_entries(fields.get("image1", ""))
        gallery_sec = re.search(
            r"(?m)^=+\s*Gallery\s*=+\s*\n(.*?)(?=\n=+\s*[^=\n]+\s*=+|\Z)", text, re.I | re.S)
        gallery_entries = _gallery_entries(gallery_sec.group(1) if gallery_sec else "")

        collection = _pick(infobox_entries, "collection") or _pick(gallery_entries, "collection")
        in_game = (_pick(infobox_entries, "in-game", "ingame", "in game")
                   or _pick(gallery_entries, "in-game", "ingame", "in game"))
        if not collection and not in_game and infobox_entries:
            # A single unnamed file in image1 is the aura's own picture.
            in_game = infobox_entries[0][0]
        if collection:
            info["image_collection_url"] = _wiki_file_url(collection)
            info["image_collection_file"] = collection
        if in_game:
            info["image_ingame_url"] = _wiki_file_url(in_game)
            info["image_ingame_file"] = in_game

        urls = []
        seen_files = set()

        def _add(file_name, caption=None):
            if not file_name:
                return
            key = file_name.lower()
            if key in seen_files:
                return
            seen_files.add(key)
            urls.append({
                "url": _wiki_file_url(file_name),
                "caption": clean(caption or ""),
            })

        # Order matters: the collection icon is the aura's face, the in-game
        # shot is the second best preview, everything else is gallery art.
        _add(collection, "Collection icon")
        _add(in_game, "In-game preview")
        for name, caption in infobox_entries:
            _add(name, caption)
        for name, caption in gallery_entries:
            _add(name, caption)
        for u in re.findall(r"https?://static\.wikia\.nocookie\.net/[^\s\)\]\|]+", text):
            if not media_url_allowed(u):
                continue
            # Raw video URLs belong to the player, not the image gallery.
            if re.search(r"\.(?:mp4|webm|ogg|mov|ogv)(?:\?|$)", u, re.I):
                if not info.get("video_url") and cs_sec is None:
                    info["video_url"] = u
                continue
            if u not in [i["url"] for i in urls]:
                urls.append({"url": u, "caption": ""})
        if urls:
            info["image_urls"] = urls
        info["fandom_page"] = "https://sol-rng.fandom.com/wiki/" + str(aura_name or "").replace("_", " ").replace(" ", "_")
        info["_metadata_source"] = "fandom_article"
        recipe = _aura_recipe_lines(text)
        if recipe:
            info["recipe_lines"] = recipe
        info["_metadata_quality"] = "verified_article_fields"
        return info

    def load_fandom_aura_detail(self, aura_name):
        name = str(aura_name or "").strip()
        if not name or len(name) > 256:
            return {}
        live = getattr(self, "auras_data", None)
        catalog = live if isinstance(live, dict) and live else self._get_default_auras_data()
        key = next((k for k in (name, name.replace(" ", "_"), name.replace("_", " "))
                    if k in catalog), None)
        if key is None:
            key = next((k for k, row in catalog.items() if isinstance(row, dict)
                        and row.get("_fandom_title") == name.replace("_", " ")), None)
        if key is None:
            return {"error": "Aura not found in the index"}
        cached = getattr(self, "_fandom_aura_detail_cache", {}).get(key)
        if cached and not cached.get("error"):
            return dict(cached)
        entry = dict(catalog[key])
        entry.setdefault("name", key)
        if (getattr(self, "config", None) or {}).get("auto_update_biome_aura_data", True):
            titles = [entry.get("_fandom_title"), key.replace("_", " ")]
            if "|" in key and entry.get("_fandom_title"):
                titles = [entry["_fandom_title"]]
            elif "_" in key:
                left, right = key.split("_", 1)
                titles.append(left + " : " + right.replace("_", " "))
            self._schedule_aura_detail_refresh(key, [x for x in titles if x])
        return entry

    def _schedule_aura_detail_refresh(self, aura_name, page_names):
        # The snapshot is already on screen. Don't queue a request for every
        # row someone scrolls through on the way to the one they want.
        with _AURA_DETAIL_LOCK:
            pending = self.__dict__.setdefault("_aura_refresh_pending", set())
            if aura_name in pending or len(pending) >= 2:
                return
            pending.add(aura_name)

        def refresh():
            try:
                self._fetch_fandom_aura_detail(aura_name, page_names)
            finally:
                with _AURA_DETAIL_LOCK:
                    pending.discard(aura_name)
        try:
            threading.Thread(target=refresh, daemon=True, name="book-aura").start()
        except RuntimeError:
            with _AURA_DETAIL_LOCK:
                pending.discard(aura_name)

    def _fetch_fandom_aura_detail(self, name, page_names, refresh_only=False):
        for page_name in dict.fromkeys(page_names):
            if not isinstance(page_name, str) or not page_name or len(page_name) > 256:
                continue
            url = ("https://sol-rng.fandom.com/api.php?action=parse&page=" + quote(page_name, safe="")
                   + "&prop=wikitext&format=json&redirects=1")
            try:
                response = fandom_get(url, timeout=15, allow_redirects=False)
                if response is None or not response.ok:
                    continue
                text = fandom_wikitext(response)
                if not re.search(r"\{\{\s*Aura[ _]Infobox\b", text, re.I):
                    continue
                parsed = self._parse_fandom_aura_page(text, name)
                if not any(parsed.get(k) for k in (
                        "rarity", "native_rarity", "rarity_name", "image_collection_url",
                        "image_ingame_url", "aftermath_videos", "description")):
                    continue
                catalog = getattr(self, "auras_data", None) or self._get_default_auras_data()
                entry = dict(catalog.get(name) or {})
                for field, value in parsed.items():
                    if value is None or value in ("", [], ["None", 1]):
                        continue
                    if field == "recipe_lines" and "craftable" not in (entry.get("flags") or []):
                        continue
                    if field in {"obtainment_type", "obtainment"} and (entry.get("limited")
                            or entry.get("obtainment_type") in {
                                "quest", "effect", "unobtainable", "limited", "potion", "craftable"}):
                        continue
                    entry[field] = value
                entry["fandom_page"] = "https://sol-rng.fandom.com/wiki/" + quote(page_name.replace(" ", "_"), safe=":")
                with _AURA_DETAIL_LOCK:
                    self.__dict__.setdefault("_fandom_aura_detail_cache", {})[name] = entry
                return entry
            except Exception:
                continue
        return {}

    def load_fandom_biome_detail(self, biome_name):
        """Collect a biome's real wiki images as a gallery (like THE LIMBO).

        The wiki has NO per-biome pages — every biome lives on the big
        "Biomes" page. Its layout is consistent (verified against the live
        page): a biome's images sit in the zone right BEFORE its
        ==={{Biome|X}}=== heading (the same rule the thumbnail parser uses),
        and the biome's own theme music is embedded inside its section body.
        """
        name = canonical_biome_name(biome_name)
        if not name:
            return {"error": "Empty biome name"}
        src = getattr(self, "biome_data", None)
        if not isinstance(src, dict) or not src:
            try:
                src = self.load_biome_data(allow_network=False) or {}
            except Exception:
                src = {}
        entry = dict((src or {}).get(name) or {})
        cache = getattr(self, "_fandom_biome_detail_cache", None)
        if not isinstance(cache, dict):
            cache = {}
        if name in cache:
            return cache[name]
        if not (getattr(self, "config", None) or {}).get("auto_update_biome_data", True):
            return entry
        text = self._get_fandom_biomes_wikitext()
        if not text:
            return entry or {"error": "Fandom Biomes page unavailable"}

        heads = [(key, heading.start(), heading.end()) for heading, key, _ in self._biome_page_headings(text)]
        idx = next((i for i, (key, _, _) in enumerate(heads) if key == name), None)
        if idx is None:
            return {"error": "Biome section not found on the Fandom Biomes page"}
        concert = entry.get("category") == "concert"
        asset_name = entry.get("display_name") or name

        # Images live right before the heading; limit the look-back window so
        # the previous biome's body text stays out of the gallery.
        prev_end = heads[idx - 1][2] if idx > 0 else 0
        zone = text[max(prev_end, heads[idx][1] - 2600):heads[idx][1]]
        # The biome's own theme music sits inside its section body.
        next_start = heads[idx + 1][1] if idx + 1 < len(heads) else len(text)
        body = text[heads[idx][2]:next_start]

        gallery, seen = [], set()

        def _add(raw_file, caption=""):
            base = str(raw_file or "").split("|")[0].strip()
            if not base or base.lower() in seen:
                return
            # Galleries are images only; audio/video handled separately.
            if re.search(r"\.(?:mp4|webm|mov|ogv|ogg|oga|mp3|wav)(?:\?|$)", base, re.I):
                return
            # Gallery pipes carry options and a caption ("|thumb|200px|Null").
            # The caption names the biome the picture belongs to — that is how
            # foreign art (a "Null" gif sitting in Lost Forest's zone) and the
            # wiki's literal placeholder files get dropped instead of leaking
            # into Sol's Book.
            cap = str(caption or "").strip()
            if not cap:
                for seg in reversed([s.strip() for s in str(raw_file or "").split("|")[1:]]):
                    if seg and not re.fullmatch(r"(?:thumb|right|left|center|frameless|border|\d+px|upright[=.\d]*|class=[^\s]*)", seg, re.I):
                        cap = seg
                        break
            if concert and not self._name_matches_biome(base, asset_name):
                return
            if not self._biome_image_ok(base, cap, asset_name):
                return
            seen.add(base.lower())
            human = re.sub(r"\.[a-z0-9]+$", "", base, flags=re.I)
            human = re.sub(r"[_\-]+", " ", human)
            human = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", human).strip()
            gallery.append({
                "url": _wiki_file_url(base),
                "file": base,
                "caption": (caption or "").strip() or (human[:80] if human else base),
            })

        for m in re.finditer(r"\[\[File:([^\]\]]+)\]\]", zone):
            _add(m.group(1))

        # Cutscene clips live in the same zone (e.g. The Radiant Forest's
        # "Spawn Animation"). Ownership is decided by caption or file name —
        # the zone can also carry the previous biome's soundtrack file.
        for m_vid in re.finditer(r"\[\[File:([^\]\]]+)\]\]", zone + "\n" + body):
            parts = [p.strip() for p in m_vid.group(1).split("|")]
            base = parts[0]
            cap = ""
            for seg in reversed(parts[1:]):
                if seg and not re.fullmatch(r"(?:thumb|right|left|center|frameless|border|\d+px|upright[=.\d]*|class=[^\s]*)", seg, re.I):
                    cap = seg
                    break
            if self._biome_video_ok(base, cap, name):
                entry["video_url"] = _wiki_file_url(base)
                entry["video_file"] = base
                entry["video_kind"] = "cutscene"
                if cap and not entry.get("cutscene_note"):
                    entry["cutscene_note"] = cap
                break

        if not concert and not entry.get("music_url"):
            m_audio = re.search(r"\[\[File:([^\]\]]+\.(?:ogg|oga|mp3|wav))", body, re.I)
            if m_audio:
                audio = m_audio.group(1).split("|")[0].strip()
                entry["music_url"] = _wiki_file_url(audio)
                entry["music_file"] = audio
        if not concert and not entry.get("music_url"):
            # Event biomes (Pumpkin Moon, Graveyard, …) embed no audio in
            # their Biomes-page section — the wiki documents every track on
            # the "Sound Tracks" page ("Biomes, Weathers and Time").
            track = self._music_from_sound_tracks(name)
            if track:
                entry.update({k: v for k, v in track.items() if v})

        entry["gallery"] = gallery
        entry["_metadata_source"] = "fandom_article"
        if not entry.get("fandom_page"):
            entry["fandom_page"] = self._FANDOM_WIKI_URL + "Biomes"
        cache[name] = entry
        self._fandom_biome_detail_cache = cache
        return entry

    def _get_fandom_biomes_wikitext(self):
        """Raw wikitext of the Biomes page, fetched once per session."""
        text = getattr(self, "_fandom_biome_wikitext", "") or getattr(self, "_fandom_biomes_wikitext_cache", "")
        if text:
            return text
        try:
            response = fandom_get(
                "https://sol-rng.fandom.com/api.php?action=parse&page=Biomes&prop=wikitext&format=json",
                timeout=15, allow_redirects=False,
            )
            if response is None or not response.ok:
                return ""
            text = fandom_wikitext(response)
            if text:
                self._fandom_biomes_wikitext_cache = text
            return text
        except Exception:
            return ""

    def _sound_tracks_wikitext(self):
        """Raw wikitext of the "Sound Tracks" page, fetched once per session."""
        text = getattr(self, "_fandom_sound_tracks_cache", "")
        if text:
            return text
        try:
            response = fandom_get(
                "https://sol-rng.fandom.com/api.php?action=parse&page=Sound%20Tracks&prop=wikitext&format=json",
                timeout=15, allow_redirects=False,
            )
            if response is None or not response.ok:
                return ""
            text = fandom_wikitext(response)
            if text:
                self._fandom_sound_tracks_cache = text
            return text
        except Exception:
            return ""

    def _music_from_sound_tracks(self, biome_name):
        """Biome soundtrack lookup on the "Sound Tracks" page.

        Each row pairs {{Biome|X}} with its track: an external link labelled
        "Artist - Title" and a [[File:...mp3]] embed. The FIRST audio file in
        the row is the current track (older ones are listed as "Previous")."""
        text = self._sound_tracks_wikitext()
        if not text:
            return {}
        target = re.sub(r"[^a-z0-9]", "", str(biome_name or "").lower())
        if not target:
            return {}
        for row in text.split("|-"):
            m_biome = re.search(r"\{\{Biome\s*\|\s*([^}|]+)", row, re.I)
            if not m_biome:
                continue
            if re.sub(r"[^a-z0-9]", "", m_biome.group(1).lower()) != target:
                continue
            m_file = re.search(r"\[\[File:([^\]\]]+\.(?:ogg|oga|mp3|wav))", row, re.I)
            if not m_file:
                continue
            audio = m_file.group(1).split("|")[0].strip()
            title = ""
            m_title = re.search(r"\[(?:https?://[^\s\]]+)\s+([^\]]+)\]", row)
            if m_title:
                title = re.sub(r"\s+", " ", m_title.group(1)).strip()
            return {
                "music_url": _wiki_file_url(audio),
                "music_file": audio,
                "music_name": title,
            }
        return {}

    # ------------------------------------------------------------------
    # Fandom Biomes page parser (prose format: ==={{Biome|X}}=== sections)
    # ------------------------------------------------------------------
    _FANDOM_WIKI_URL = "https://sol-rng.fandom.com/wiki/"

    _BIOME_NAME_OVERRIDES = {
        "Sandstorm": "SAND STORM",
        "Pumpkin Moon": "PUMPKIN MOON",
        "Blazing Sun": "BLAZING SUN",
        "Blood Rain": "BLOOD RAIN",
        "The Hyperspace Realm": "THE HYPERSPACE REALM",
        "The Null's Existence": "THE NULL'S EXISTENCE",
        "The Citadel Of Orders": "THE CITADEL OF ORDERS",
    }

    _BIOME_CATEGORY_SETS = {
        "admin": {"THE NULL'S EXISTENCE", "THE HYPERSPACE REALM", "赤い満月", "THE CITADEL OF ORDERS"},
        "rare": {"GLITCHED", "DREAMSPACE", "CYBERSPACE", "SINGULARITY", "THE RADIANT FOREST"},
        "event": {"AURORA", "EGGLAND", "INCINERATOR", "BLAZING SUN", "PUMPKIN MOON", "GRAVEYARD", "BLOOD RAIN"},
        # The wiki's Sound Tracks page splits "Weather" (Windy/Snowy/Rainy)
        # from the regular "Biomes" list (Sandstorm, Hell, Starfall, …).
        "weather": {"NORMAL", "WINDY", "SNOWY", "RAINY"},
        "biome": {"SAND STORM", "HELL", "STARFALL", "HEAVEN", "CORRUPTION", "NULL", "LOST FOREST"},
    }

    @classmethod
    def _biome_canonical_name(cls, raw):
        raw = (raw or "").strip()
        if raw in cls._BIOME_NAME_OVERRIDES:
            return cls._BIOME_NAME_OVERRIDES[raw]
        try:
            from .base_support import canonical_biome_name
            return canonical_biome_name(raw)
        except Exception:
            return re.sub(r"\s+", " ", raw).upper()

    @classmethod
    def _biome_page_headings(cls, text):
        concert_tab = re.search(
            r"^\{\{#tag:tabber\|Ado['’]s Takeover\s*=.*?^\}\}[ \t]*\r?\n[ \t]*</tabber>",
            text, re.I | re.M | re.S,
        )
        groups = {
            "biomes": "biome",
            "weather": "weather",
            "rare biomes": "rare",
            "event biomes": "event",
            "developer/admin abuse biomes": "admin",
        }
        group = ""
        headings = []
        for heading in re.finditer(r"(?m)^(={2,6})[ \t]*([^=\r\n].*?)[ \t]*\1[ \t]*\r?$", text):
            level = len(heading[1])
            raw = heading[2].strip()
            if level == 2:
                group = groups.get(raw.casefold(), "")
            template = re.match(r"\{\{\s*Biome\s*\|\s*([^}|]+)", raw, re.I)
            in_concert_tab = concert_tab and concert_tab.start() <= heading.start() < concert_tab.end()
            category = ""
            name = ""
            if template or raw in {"Normal", "Time"} or (level == 3 and (group or in_concert_tab)):
                name = cls._biome_canonical_name(template[1] if template else raw)
                if name in NON_BIOME_DIMENSIONS or name in NON_BIOME_STATES or name == "TIME":
                    name = ""
                if name:
                    category = get_biome_category(name)
                    if (in_concert_tab and level == 3) or name in CONCERT_NAMES:
                        category = "concert"
                    elif category == "other":
                        category = group or "biome"
            headings.append((heading, name, category))
        return headings

    @staticmethod
    def _biome_clean_text(value):
        v = re.sub(r"<gallery[^>]*>.*?</gallery>", " ", value or "", flags=re.S | re.I)
        v = re.sub(r"<ref[^>]*/>", "", v)
        v = re.sub(r"<ref[^>]*>.*?</ref>", "", v, flags=re.S)
        v = re.sub(r"\[\[File:[^\]]*\]\]", " ", v, flags=re.I)
        v = re.sub(r"\[\[Image:[^\]]*\]\]", " ", v, flags=re.I)
        v = re.sub(r"<[^>]+>", "", v)
        v = re.sub(r"https?://\S+", "", v)
        v = re.sub(r"\[\[([^\]|]*\|)?([^\]]+)\]\]", r"\2", v)
        v = re.sub(r"\{\{[^|{}]+\|([^{}]+)\}\}", lambda m: m[1].split("|")[-1], v)
        v = re.sub(r"\{\{Biome\|([^{}|]+)\}\}", r"\1", v)
        v = re.sub(r"\{\{Aura\|([^{}|]+)\}\}", r"\1", v)
        v = re.sub(r"\{\{Items\|([^{}|]+)\}\}", r"\1", v)
        v = re.sub(r"\{\{[^{}]*\}\}", "", v)
        v = v.replace("'''", "").replace("''", "")
        return re.sub(r"\s+", " ", v).strip()

    def _parse_fandom_biomes_page(self, wikitext):
        """Parse the live Biomes page (heading + prose format).

        Each biome is a ==={{Biome|Name}}=== section with the chat color,
        spawn rate, duration, Breakthrough Multiplier, description and the
        full list of native/limited auras with exact chances.
        """
        text = str(wikitext or "")
        results = {}
        headings = self._biome_page_headings(text)
        sections = []
        for i, (heading, name, category) in enumerate(headings):
            end = headings[i + 1][0].start() if i + 1 < len(headings) else len(text)
            sections.append((name, category, text[heading.end():end]))

        def parse_number(s):
            return int(s.replace(",", ""))

        def parse_section(name_canon, category, body, image_tail):
            concert = category == "concert"
            entry = {
                "name": name_canon,
                "color": "",
                "chat_message": "",
                "category": category,
                "spawn_chance": "",
                "duration": "",
                "how_to_get": "",
                "description": "",
                "breakthrough_multiplier": None,
                "native_auras": [],
                "image_file": "",
                "fandom_page": self._FANDOM_WIKI_URL + name_canon.replace(" ", "_"),
            }
            if concert:
                entry["display_name"] = biome_display_name(name_canon)
                entry["fandom_page"] = self._FANDOM_WIKI_URL + "Biomes#Event_Biomes"
            chat = re.search(r'<font[^>]*color="#([0-9a-fA-F]{6})"[^>]*>\s*\[([^\]]+)\]:\s*(.*?)</font>', body, re.S)
            if chat:
                entry["color"] = "#" + chat.group(1).upper()
                entry["chat_message"] = self._biome_clean_text(chat.group(3))
            else:
                span = re.search(r"color\s*[:=]\s*\"?\s*#([0-9a-fA-F]{6})", body[:350])
                if span:
                    entry["color"] = "#" + span.group(1).upper()

            imgs = re.findall(r"\[\[File:([^\]|]+)(?:\|([^\]]*))?\]\]", image_tail)
            picked = ""
            for f_name, f_cap in reversed(imgs):
                if concert and not self._name_matches_biome(f_name, entry["display_name"]):
                    continue
                if self._biome_image_ok(f_name, f_cap, name_canon):
                    picked = f_name.strip()
                    break
            if picked:
                entry["image_file"] = picked
                entry["thumbnail_url"] = _wiki_file_url(picked)

            def mechanics_sentence():
                idx = -1
                for kw in ("spawn rate of", "summoned by using", "replaces the normal", "spawn"):
                    idx = body.lower().find(kw)
                    if idx >= 0:
                        break
                if idx < 0:
                    return ""
                start = body.rfind("{{Biome", 0, idx)
                if start < 0:
                    start = body.rfind(". ", 0, idx) + 2
                end = body.find(".", idx)
                if end < 0:
                    end = min(len(body), idx + 400)
                return self._biome_clean_text(body[start:end + 1])

            m = re.search(r"spawn rate of 1 in ([\d,]+)/s", body, re.I)
            if m:
                entry["spawn_chance"] = f"1 in {m.group(1)}/s"
            else:
                m = re.search(r"1 in ([\d,]+)/s", body)
                if m:
                    entry["spawn_chance"] = f"1 in {m.group(1)}/s"
                else:
                    m = re.search(r"chance of 1 in ([\d,]+)\s*(\(?[^.,)]*(?:second|/s)[^.,)]*)?", body, re.I)
                    if m and m.group(1):
                        suffix = ""
                        ctx = (m.group(2) or "").lower()
                        if "second" in ctx or ctx == "/s":
                            suffix = "/s"
                        entry["spawn_chance"] = f"1 in {m.group(1)}{suffix}"
                    else:
                        m = re.search(r"1/([\d,]+) \([^)]*\) chance to appear", body, re.I)
                        if m:
                            entry["spawn_chance"] = f"1/{m.group(1)} (via Strange Controller / Biome Randomizer)"
                        else:
                            m = re.search(r"1/([\d,]+) \([^)]*\) chance to replace", body, re.I)
                            if m:
                                entry["spawn_chance"] = f"1/{m.group(1)} to replace STARFALL"
                            else:
                                m = re.search(r"1 in (\d+) \(\d+%\) chance of spawning", body, re.I)
                                if m:
                                    entry["spawn_chance"] = f"1 in {m.group(1)} per Daytime transition"
                                else:
                                    m = re.search(r"spawn(?:s)? at a 1/([\d,]+)", body, re.I)
                                    if m:
                                        entry["spawn_chance"] = f"1/{m.group(1)} (can spawn after Event Turret)"
            if name_canon in self._BIOME_CATEGORY_SETS["admin"] and not entry["spawn_chance"]:
                entry["spawn_chance"] = "Admin-only"
            if name_canon == "NORMAL" and not entry["spawn_chance"]:
                entry["spawn_chance"] = "Default biome (always available)"
            event_lines = re.findall(r"(?im)^In Halloween\s+(\d{4}),([^\n]+)", body)
            if event_lines:
                year, statement = max(event_lines, key=lambda item: int(item[0]))
                current_chance = re.search(r"\bhas\s+a\s+1\s+in\s+([\d,]+).*?night", statement, re.I)
                if current_chance:
                    entry["spawn_chance"] = f"1 in {current_chance.group(1)} per night (Halloween {year})"
            if not entry["spawn_chance"] and not concert:
                mech = mechanics_sentence()
                if mech:
                    entry["spawn_chance"] = mech

            def trim_duration(t):
                for cut_kw in (" and is summoned", " and is", " and can", " and will", " which is", ", the ", ", then "):
                    i = t.find(cut_kw)
                    if i > 0:
                        t = t[:i]
                return t.strip(" ,")

            m = re.search(r"duration of ([^.]+)", body, re.I)
            if m:
                entry["duration"] = trim_duration(self._biome_clean_text(m.group(1)))
            else:
                m = re.search(r"lasting for ([^.]+)", body, re.I)
                if m:
                    entry["duration"] = trim_duration(self._biome_clean_text(m.group(1)))
                else:
                    m = re.search(r"lasts for ([^.]+)", body, re.I)
                    if m:
                        entry["duration"] = trim_duration(self._biome_clean_text(m.group(1)))
                    else:
                        m = re.search(r"lasts until ([^.,]+)", body, re.I)
                        if m:
                            entry["duration"] = "Until " + self._biome_clean_text(m.group(1))
            if name_canon in self._BIOME_CATEGORY_SETS["admin"] and not entry["duration"]:
                entry["duration"] = "Admin-controlled"

            m = re.search(r"Breakthrough Multiplier of (\d+)x", body, re.I)
            if m:
                entry["breakthrough_multiplier"] = int(m.group(1))

            # Theme song of the biome: [[File:Analysis.mp3]] style links live
            # in the section body (usually right after "The song used ...").
            for _song in re.findall(r"\[\[File:([^\]|]+\.(?:ogg|oga|mp3|wav))", body, re.I):
                _song = _song.strip()
                entry["music_file"] = _song
                entry["music_url"] = _wiki_file_url(_song)
                break

            # Prose = every paragraph of the section, in order. The aura
            # lists, tables and the "Limited Auras" block are not prose and
            # the song lines are captured separately as music_file, so they
            # are dropped here. Cutting the text at the first bullet (as an
            # earlier version did) threw away everything the wiki writes
            # AFTER the aura list — item drops, effects and achievements.
            body_main = re.split(
                r"'''\s*Limited Auras\s*'''|^\s*Limited Auras\s*$", body, flags=re.I | re.M)[0]
            prose_lines = []
            after_list = False
            for raw_line in body_main.splitlines():
                s = raw_line.strip()
                if not s:
                    continue
                if s[0] in "*|!=":
                    after_list = True
                    continue
                low_line = s.lower()
                if "song used" in low_line:
                    continue
                if re.match(r"^\(?\s*[\w \-]*mp3[\w \-]*\)?\s*$", low_line):
                    continue
                if re.match(r"^\[.*\]$", s):
                    continue
                # A line that only carries the in-game chat message (its
                # <font> block) is shown separately as "Biome Message".
                if re.match(r"^'?<?font\b.*$", s, re.I) and "</font>" in s.lower() \
                        and not re.sub(r"<[^>]+>", "", s).strip("'").strip():
                    continue
                # Bold-only lines ("'''Special Auras'''") are list headers.
                if s.startswith("'''") and s.endswith("'''") and s.count("'''") == 2:
                    continue
                if after_list and prose_lines and prose_lines[-1].endswith(":"):
                    # The sentence introduced the aura list that was just
                    # removed, so the dangling colon becomes a full stop.
                    prose_lines[-1] = prose_lines[-1][:-1].rstrip() + "."
                after_list = False
                prose_lines.append(s)
            prose = " ".join(prose_lines)
            # The chat line "<font ...>[Starfall]: ...</font>" must never leak
            # into the description/how_to_get text.
            prose = re.sub(r"<font[^>]*>.*?</font>", " ", prose, flags=re.S)
            prose = self._biome_clean_text(prose)
            # Defensive: strip any residual in-game chat prefix "[Name]:".
            prose = re.sub(r"\[[^\]\[]{1,40}\]:", " ", prose)
            if entry["chat_message"]:
                prose = prose.replace(entry["chat_message"], "").strip(" .:-")
            # Wiki-editor placeholder notes are not lore: drop the sentences
            # carrying them ("someone add a desc here im too lazy to",
            # "The song ... [link here], by [artist here]", "[mp3 of ...]").
            kept = []
            for sentence in re.split(r"(?<=[.!?])\s+", prose):
                low = sentence.lower()
                if ("someone add a desc" in low or "im too lazy" in low
                        or "[link here]" in low or "[artist here]" in low
                        or "[platform here]" in low or "[mp3 of" in low
                        or low.startswith("for more uses of")
                        or low.startswith("see also")):
                    continue
                if not re.search(r"[A-Za-z]", sentence):
                    # Non-Latin text (the wiki sometimes shows the raw
                    # in-game message next to its English translation).
                    continue
                kept.append(sentence)
            prose = re.sub(r"\s+", " ", " ".join(kept)).strip(" .:-,")
            entry["description"] = prose
            if entry["description"]:
                first = re.split(r"(?<=[.!?])\s", entry["description"])[0]
                entry["how_to_get"] = first

            in_limited = False
            for line in body.splitlines():
                stripped = line.strip()
                if re.match(r"'''(?:\d+\s+)?Limited Auras'''", stripped):
                    in_limited = True
                    continue
                if re.match(r"^=+", stripped):
                    in_limited = False
                if not re.match(r"^\s*\*+\s*\[\[", line):
                    continue
                link = re.match(r"^\s*\*+\s*\[\[([^\]|]+)\|", line)
                if not link:
                    continue
                aura = link.group(1).strip()
                nums = re.findall(r"1\s*/\s*([\d,]+)", line)
                if not nums:
                    nums = re.findall(r"1 in ([\d,]+)", line, re.I)
                exclusive_only = bool(re.search(r"cannot be (?:rolled|obtained) through", line, re.I)) \
                    or bool(re.search(r"with no \[BREAKTHROUGH\]", line, re.I))
                limited_now = in_limited or bool(re.search(r"only obtainable during", line, re.I))
                native_r = parse_number(nums[0]) if nums else None
                breakthrough_r = parse_number(nums[1]) if (len(nums) > 1 and not exclusive_only) else None
                if native_r is None:
                    native_r = parse_number(nums[-1]) if nums else None
                entry["native_auras"].append({
                    "name": aura,
                    "native_rarity": native_r,
                    "breakthrough_rarity": breakthrough_r,
                    "exclusive_only": exclusive_only,
                    "limited": limited_now,
                })
            return entry

        for i, (name, category, body) in enumerate(sections):
            if not name:
                continue
            tail = sections[i - 1][2][-600:] if i > 0 else ""
            parsed = parse_section(name, category, body, tail)
            if name in results:
                first = results[name]
                for key in ("color", "chat_message", "spawn_chance", "duration", "breakthrough_multiplier"):
                    if not first.get(key) and parsed.get(key):
                        first[key] = parsed[key]
                have = {a["name"] for a in first["native_auras"]}
                for a in parsed["native_auras"]:
                    if a["name"] not in have:
                        first["native_auras"].append(a)
                if not first.get("image_file") and parsed.get("image_file"):
                    first["image_file"] = parsed["image_file"]
                    first["thumbnail_url"] = parsed.get("thumbnail_url", "")
                first["description"] = (first.get("description", "") + " " + parsed.get("description", "")).strip()
            else:
                results[name] = parsed

        # second pass: biomes whose image sits before an earlier non-biome heading
        for i, (name, category, _body) in enumerate(sections):
            if not name or category == "concert":
                continue
            if not results.get(name, {}).get("image_file"):
                for j in range(i - 1, -1, -1):
                    if sections[j][0]:
                        break
                    tail = sections[j][2][-600:]
                    imgs = re.findall(r"\[\[File:([^\]|]+)(?:\|([^\]]*))?\]\]", tail)
                    picked = ""
                    for f_name, f_cap in reversed(imgs):
                        if self._biome_image_ok(f_name, f_cap, name):
                            picked = f_name.strip()
                            break
                    if picked:
                        results[name]["image_file"] = picked
                        results[name]["thumbnail_url"] = _wiki_file_url(picked)
                        break
        # Time sections are kept for wiki parsing only.
        if "TIME" in results:
            results["TIME"]["hidden"] = True
        return normalize_season_biomes(results)

    def _enrich_auras_from_biomes(self, auras, biome_data):
        """Fill native/exclusive biome links for auras from the Biomes page."""
        if not isinstance(auras, dict) or not isinstance(biome_data, dict):
            return 0

        def norm_key(name):
            key = re.sub(r"\s*:\s*", "_", (name or "").strip())
            key = key.replace(" ", "_")
            return re.sub(r"_+", "_", key)

        enriched = 0
        for biome_name, biome in biome_data.items():
            if str(biome_name).upper() in {"TIME", "DAYTIME", "NIGHTTIME"}:
                continue
            for a in biome.get("native_auras", []):
                e = auras.get(norm_key(a["name"]))
                if e is None:
                    continue
                mult = 1
                if e.get("rarity") and a.get("native_rarity"):
                    mult = max(1, round(e["rarity"] / a["native_rarity"]))
                if a["exclusive_only"]:
                    # exclusive_biome[1] is the in-biome LUCK MULTIPLIER (1
                    # for plain biome locks) — the sim and the "x{m}" labels
                    # read it that way. The 1-in-N value stays in native_rarity.
                    if e.get("exclusive_biome", ["None", 1])[0] == "None":
                        e["exclusive_biome"] = [biome_name, mult]
                    e.setdefault("exclusive_biomes", [])
                    if biome_name not in e["exclusive_biomes"]:
                        e["exclusive_biomes"].append(biome_name)
                else:
                    if a.get("breakthrough_rarity") and a.get("native_rarity"):
                        mult = max(1, round(a["breakthrough_rarity"] / a["native_rarity"]))
                    # native_biome[1] = multiplier (x2 = twice as easy in that
                    # biome); the raw in-biome 1-in-N goes to native_rarity.
                    e["native_biome"] = [biome_name, mult]
                    if a.get("native_rarity"):
                        e["native_rarity"] = a["native_rarity"]
                    e.setdefault("native_from_biomes", [])
                    if biome_name not in e["native_from_biomes"]:
                        e["native_from_biomes"].append(biome_name)
                if a["limited"]:
                    e["limited"] = True
                e["is_exclusive"] = bool(a["exclusive_only"]) or (e.get("exclusive_biome", ["None", 1])[0] != "None")
                enriched += 1

        # Derive human-readable obtainment + rarity tier from the verified links.
        tier_map = [
            (2, "Common"), (16, "Basic"), (999, "Uncommon"), (9999, "Epic"),
            (39999, "Legendary"), (99999, "Unique"), (999999, "Mythic"),
            (50_000_000, "Exalted"), (999_999_999, "Transcendent"),
        ]
        for e in auras.values():
            if not e.get("obtainment"):
                native = e.get("native_biome") or ["None", 1]
                exclusive = e.get("exclusive_biome") or ["None", 1]
                flags = e.get("flags") or []
                if native[0] != "None":
                    # The 1-in-N number lives in native_rarity; the second
                    # pair element is the luck MULTIPLIER (x4 = four times
                    # easier in that biome).
                    nr_val = e.get("native_rarity")
                    if nr_val:
                        e["obtainment"] = f"Native to {native[0]} (1/{int(nr_val):,})"
                    else:
                        e["obtainment"] = f"Native to {native[0]} (x{native[1]} luck in that biome)"
                    e["obtainment_type"] = "native"
                elif exclusive[0] != "None":
                    e["obtainment"] = f"Exclusive to {exclusive[0]} (cannot be rolled through breakthrough)"
                    e["obtainment_type"] = "exclusive"
                elif "craftable" in flags:
                    e["obtainment"] = "Craftable (recipe at the Workshop)"
                    e["obtainment_type"] = "craftable"
                elif "removed" in flags or "unobtainable" in flags or "dev_exclusive" in flags or "unreleased" in flags:
                    # Removed / dev / unreleased auras are never "standard
                    # roll" — the overview table shows them as "[Removed]".
                    e["obtainment"] = "Removed / unavailable aura (not obtainable by rolling)"
                    e["obtainment_type"] = "unobtainable"
                elif "limited" in flags:
                    e["obtainment"] = "Limited event aura (currently unavailable)"
                    e["obtainment_type"] = "limited"
                else:
                    e["obtainment"] = "Any biome (standard roll)"
                    e["obtainment_type"] = "standard"
            if not e.get("rarity_name") and e.get("rarity"):
                for cap, label in tier_map:
                    if e["rarity"] <= cap:
                        e["rarity_name"] = label
                        break

        return enriched

    def _parse_fandom_auras(self, wikitext):
        """Parse nested Aura Box templates without relying on parameter order.

        Includes Limited / Craftable / Unobtainable / Dev-Exclusive auras
        (flagged instead of dropped) so the catalogue has no gaps.
        """
        import re

        def blocks(text, wanted):
            out = []
            pos = 0
            needle = "{{" + wanted.lower()
            while pos < len(text):
                begin = text.lower().find(needle, pos)
                if begin < 0:
                    break
                depth = 0
                i = begin
                end = None
                while i < len(text) - 1:
                    token = text[i:i + 2]
                    if token == "{{":
                        depth += 1; i += 2; continue
                    if token == "}}":
                        depth -= 1; i += 2
                        if depth == 0:
                            end = i; break
                        continue
                    i += 1
                if end is None:
                    break
                out.append(text[begin:end])
                pos = end
            return out

        def split_top_level(body):
            # A "|" inside a wiki link ([[Target|Label]]) is NOT a parameter
            # separator. Splitting on link pipes used to truncate chance
            # fields like
            #   "1/2,000 <br>(From [[Oblivion Potion|{{Items|Oblivion Potion}}]] ...)"
            # to "1/2,000 <br>(From [[Oblivion Potion" - losing the potion
            # source entirely.
            parts, current, depth, link_depth, i = [], [], 0, 0, 0
            while i < len(body):
                token2 = body[i:i + 2]
                if token2 == "[[":
                    link_depth += 1; current.append(token2); i += 2; continue
                if token2 == "]]":
                    link_depth = max(0, link_depth - 1); current.append(token2); i += 2; continue
                if token2 == "{{":
                    depth += 1; current.append(token2); i += 2; continue
                if token2 == "}}":
                    depth = max(0, depth - 1); current.append(token2); i += 2; continue
                if body[i] == "|" and depth == 0 and link_depth == 0:
                    parts.append("".join(current)); current = []; i += 1; continue
                current.append(body[i]); i += 1
            parts.append("".join(current))
            return parts

        def clean(value):
            value = re.sub(r"<[^>]+>", "", str(value or ""))
            value = re.sub(r"\[\[([^\]|]+\|)?([^\]]+)\]\]", r"\2", value)
            value = re.sub(r"\{\{[^|{}]+\|([^{}]+)\}\}", r"\1", value)
            return re.sub(r"\s+", " ", value).strip()

        def normalize_name(name):
            name = clean(name)
            if not name.startswith(":"):
                name = re.sub(r"\s*:\s*", "_", name)
            name = name.replace(" ", "_")
            return re.sub(r"_+", "_", name)

        # Track ==={{Rarity|X}} Auras=== sections so every aura inherits the
        # wiki's own rarity class instead of a number-derived guess.
        wiki_text = str(wikitext or "")
        section_ranges = []
        for m in re.finditer(r"(?m)^=+\s*([^=].*?)\s*=+\s*$", wiki_text):
            head = m.group(1).strip()
            if "Auras" not in head:
                continue
            cls = None
            cm = re.search(r"\{\{Rarity\|([^{}|]+)\}\}", head)
            if cm:
                cls = cm.group(1).strip()
            lowered = head.lower()
            if cls is None and "craftable" in lowered:
                cls = None  # craftable flag, no class
            # Non-rarity section banners like "Removed Auras",
            # "Exclusives & Unobtainables" still inherit section context so
            # rare/obtain flags are captured below.
            if cls is None and "removed" in lowered:
                cls = "Removed"
            if cls is None and ("unobtainable" in lowered or "dev exclusive" in lowered or "exclusives" in lowered):
                cls = "Unobtainable"
            section_ranges.append((m.start(), m.end(), cls, head))

        def section_for(pos):
            cls, head = None, ""
            for s, e, c, h in section_ranges:
                if s <= pos:
                    cls, head = c, h
                else:
                    break
            return cls, head

        results = {}
        block_cursor = 0
        for block in blocks(wiki_text, "Aura Box"):
            block_start = wiki_text.find(block, block_cursor)
            if block_start >= 0:
                block_cursor = block_start + 1
            sec_cls, sec_head = section_for(block_start if block_start >= 0 else 0)
            fields = {}
            raw_fields = {}
            for part in split_top_level(block[2:-2]):
                if "=" in part:
                    key, value = part.split("=", 1)
                    fields[key.strip().lower()] = clean(value)
                    raw_fields[key.strip().lower()] = value.strip()
            aura_name = fields.get("aura") or fields.get("name") or fields.get("title")
            chance = fields.get("chance", "")
            if not aura_name:
                continue
            if "{{" in aura_name:  # broken nested-template artifact
                continue
            combined = f"{chance} {fields.get('obtainment', '')}".strip()
            lowered = combined.lower()

            rarity_match = re.search(r"1\s*/\s*([\d,]+)", combined)
            rarity = int(rarity_match.group(1).replace(",", "")) if rarity_match else None
            unobtainable = "unobtainable" in lowered
            dev_exclusive = "dev-exclusive" in lowered or "dev exclusive" in lowered
            removed = "removed" in lowered
            unreleased = "unreleased" in lowered
            limited = "limited" in lowered
            craftable = bool(re.search(r"\(craftable\)", lowered)) or "crafted" in lowered \
                or "workshop" in lowered
            # Potion-obtained auras (Oblivion, Memory, Neferkhaf, Fragments of
            # the Crimson Moon, ...) mention a potion in their chance field.
            # The old rule counted ANY "potion" mention as craftable, which
            # mislabeled those fixed-chance potion auras as "Crafting" in
            # Sol's Book. They are potion rolls, not crafts.
            potion_obtained = (not craftable) and ("potion" in lowered)
            # Challenged/Challenged+ auras may not have a numeric 1/N rarity
            # (e.g. Tomorrow obtained after collecting 7 Radiant Moons). They
            # still need to be added to the catalogue with rarity_name from
            # the wiki section header.
            role = re.fullmatch(r"\[([^][\n]+?)\s+Exclusive\]", chance, re.I)
            if role:
                unobtainable = True
            if rarity is None and not (craftable or limited or unobtainable or dev_exclusive or removed or unreleased):
                if sec_cls not in ("Challenged", "Challenged+"):
                    continue
                rarity = None  # keep as None; rarity_name carries the tier

            # Biome links live in the RAW chance/obtainment markup — clean()
            # strips {{Biome|...}} down to plain text, so a search on the
            # cleaned value never sees them. Read the raw fields first: the
            # wiki writes native bonuses as "(1/N in {{Biome|X}})" and locks
            # as "(in {{Biome|X}})" / "(only in {{Biome|X}})". This is what
            # makes brand-new biomes (Lost Forest, The Radiant Forest right
            # after an update) usable before the Biomes article lists them.
            raw_chance_text = (str(raw_fields.get("chance", "")) + " "
                               + str(raw_fields.get("obtainment", "")))
            link_prefix = r"(?:\[\[[^\]|]+\|)?"
            m_bonus = re.search(
                r"1\s*/\s*([\d,]+)\s+(?:in|during)\s+" + link_prefix + r"\{\{Biome\s*\|\s*([^}|]+)",
                raw_chance_text, re.I)
            biome_raw = clean(fields.get("biome"))
            if m_bonus:
                biome_raw = clean(m_bonus.group(2))
            else:
                # Lock form: "(in {{Biome|X}})", "(only in {{Biome|X}})" and
                # multi-world locks like "(in {{Biome|Hell}} or
                # {{Biome|Glitched}})" — keep every referenced world.
                m_lock_paren = re.search(r"\(\s*(?:only\s+in|in)\s+([^\)]*)\)", raw_chance_text, re.I)
                if m_lock_paren:
                    refs = [clean(r) for r in re.findall(
                        r"\{\{Biome\s*\|\s*([^}|]+)", m_lock_paren.group(1), re.I)]
                    if refs:
                        biome_raw = " or ".join(refs)
            if not biome_raw:
                biome_match = re.search(r"\{\{Biome\s*\|\s*([^}|]+)", combined, re.I)
                if biome_match:
                    biome_raw = clean(biome_match.group(1))
            only_in = "only in" in lowered
            # "(in X)" with a single chance number = the aura is locked to
            # that world (e.g. Limbo auras like Anima): no outside rolling.
            paren = re.search(r"\(([^)]*)\)", combined)
            paren_text = clean(paren.group(1)).lower() if paren else ""
            if not biome_raw and paren_text:
                m_b = re.match(r"^(?:only\s+in|in)\s+(.+)$", paren_text)
                if m_b:
                    biome_raw = m_b.group(1).strip()
            locked_only = bool(biome_raw) and bool(re.match(r"^(only\s+in|in)\b", paren_text))
            native = not (only_in or locked_only) and not any(word in lowered for word in ("exclusive", "cannot be"))
            multiplier = 1
            native_rarity_value = None
            native_rarity = m_bonus or re.search(r"1\s*/\s*([\d,]+)\s+(?:in|during)", combined)
            if native_rarity:
                try:
                    native_rarity_value = int(native_rarity.group(1).replace(",", ""))
                except ValueError:
                    native_rarity_value = None
            if native and native_rarity_value and rarity:
                multiplier = max(1, round(rarity / native_rarity_value))
            elif not native:
                # For biome-locked auras the single chance IS the rarity;
                # there is no separate in-biome value to publish.
                native_rarity_value = None
            if fields.get("multiplier"):
                try: multiplier = float(fields["multiplier"])
                except ValueError: pass

            biome = biome_raw.upper().replace("SANDSTORM", "SAND STORM") if biome_raw else None
            if limited and biome:
                biome = next((concert for concert, title in CONCERT_NAMES.items()
                              if title.casefold() == aura_name.casefold()), biome)
            obtainment = clean(fields.get("obtainment", "")) or None
            forced_type = None
            # NOTE: search the RAW template block, not raw_fields["chance"]:
            # notes like [[Effects|(From "YG Blessing")]] contain a pipe, so
            # the top-level field split cuts the note off the chance value.
            raw_chance = str(block)
            # Effect-gated rolls: the overview table notes them as
            # '(From "X")' — the aura only rolls while that effect is active
            # (e.g. Megaphone from "YG Blessing", Astral : Astrald from
            # "Astrald Luck!"). They stay threshold-gated rolls, but the
            # obtainment text must carry the real condition instead of the
            # generic "Any biome (standard roll)".
            if role and not dev_exclusive:
                obtainment = f"{role.group(1).strip()} exclusive."
                forced_type = "unobtainable"
            if not obtainment:
                effect_m = re.search(r'\bFrom\s+"([^"]+)"', raw_chance, re.I)
                if effect_m:
                    obtainment = f"Only rolls while the {clean(effect_m.group(1))} effect is active"
                    forced_type = "standard"
            # NPC/quest acquisition (e.g. Eden: "Obtainable through
            # [[Eden (NPC)]]"): NOT a roll. The table's 1/N number is the
            # NPC spawn chance and must never be published as the aura's
            # rarity, and the location paren must not become a biome lock.
            if not obtainment:
                npc_m = re.search(r"[Oo]btainable through\s*\[\[([^\]|]+)", raw_chance)
                if npc_m:
                    obtainment = f"Obtainable through {clean(npc_m.group(1))} (quest reward, not rolled)"
                    forced_type = "quest_reward"
                    rarity = None
                    biome = None
            # Non-rolled challenges: auras whose wiki "chance" is purely
            # descriptive (no 1/N number — e.g. Tomorrow's "Obtained after
            # collecting The 7 Radiant Moons", True Jade's "Obtainable after
            # rolling all Jade variants"). The first narrative line of the
            # chance field is the real obtention and must not be replaced by
            # a generic "Exclusive to X" string.
            if not obtainment and rarity is None:
                # Require the obtention verb to be followed by a real word
                # ("Collect all …", "Collecting 7 moons …", "Obtain after …")
                # rather than a file-name fragment like
                # "Cell_Asteroides_collect.gif" — the old `[Cc]ollect[ing]*\b`
                # matched "collect" in such names and ran forward to the
                # next <br>, leaking raw Aura Box wikitext into obtention.
                desc_m = re.search(r"[Oo]btain(?:ed|able)\s+(?:after|through|by|from)\s+[A-Za-z][^<\n]*", raw_chance)
                if not desc_m:
                    desc_m = re.search(r"[Cc]ollect(?:ing|ion|s|ed)?\s+[A-Za-z][^<\n]*", raw_chance)
                if desc_m:
                    desc_raw = desc_m.group(0).strip()
                    desc_clean = re.sub(r"\s+", " ", clean(desc_raw)).strip(" .,:;-")
                    if desc_clean and len(desc_clean) >= 6:
                        obtainment = desc_clean
            if not obtainment:
                if unobtainable:
                    obtainment = "Unobtainable (dev/tester only)"
                elif dev_exclusive:
                    obtainment = "Dev-exclusive"
                elif limited:
                    obtainment = "Limited (" + clean(chance) + ")"
                # Biome-exclusive auras carrying a 1/N number ("1/1,750,000,000
                # (Only in Singularity)") need a real obtention line that
                # mirrors the wiki — biome name + the roll chance. Without
                # this they fall through to _repair_known_aura_metadata's
                # "obtainment not verified" stub, which the Book displays as
                # a missing field rather than an exact copy of the wiki.
                elif not native and biome and rarity is not None:
                    obtainment = (
                        f"Exclusive to {biome} (1 in {rarity:,}); cannot "
                        f"be rolled through breakthrough elsewhere."
                    )
                    forced_type = "exclusive"
                # Biome-locked NO-NUMBER auras (e.g. Tomorrow: obtained
                # after collecting the 7 Radiant Moons inside The Radiant
                # Forest). The wiki does not publish a roll chance, but the
                # aura is still biome-locked, so classify it as exclusive
                # with the descriptive obtention already set above.
                elif not native and biome and rarity is None:
                    forced_type = "exclusive"
                elif potion_obtained and rarity is not None:
                    # Fixed-chance potion aura: extract "From {{Items|X}} (1 in N)"
                    # pairs exactly like the craft branch, but classify the
                    # record as a potion roll — never as craftable.
                    raw_ch = str(raw_fields.get("chance", ""))
                    p_names = re.findall(r"\{\{Items\|([^|}]+)", raw_ch)
                    p_nums = re.findall(r"1/([\d,]+)", raw_ch)
                    pairs = []
                    for i2, num in enumerate(p_nums):
                        name = clean(p_names[i2]) if i2 < len(p_names) else ""
                        pairs.append((name, int(num.replace(",", ""))))
                    if pairs:
                        obtainment = " · ".join(
                            f"From {n} (1 in {v:,})" if n else f"1 in {v:,}"
                            for n, v in pairs
                        )
                    else:
                        obtainment = f"From a potion (1 in {rarity:,}) — fixed chance, not affected by luck"
                    forced_type = "potion"
                elif craftable and rarity is not None:
                    raw_ch = str(raw_fields.get("chance", ""))
                    p_names = re.findall(r"\{\{Items\|([^|}]+)", raw_ch)
                    p_nums = re.findall(r"1/([\d,]+)", raw_ch)
                    pairs = []
                    for i2, num in enumerate(p_nums):
                        name = clean(p_names[i2]) if i2 < len(p_names) else ""
                        pairs.append((name, int(num.replace(",", ""))))
                    if pairs:
                        obtainment = " · ".join(
                            f"From {n} (1 in {v:,})" if n else f"1 in {v:,}"
                            for n, v in pairs
                        )
                    else:
                        crafted = re.search(r"(Crafted at[^|;]+)", combined, re.I)
                        obtainment = clean(crafted.group(1)) if crafted else "Craftable (recipe at the Workshop)"
                elif craftable:
                    crafted = re.search(r"(Crafted at[^|;]+)", combined, re.I)
                    obtainment = clean(crafted.group(1)) if crafted else "Craftable (recipe at the Workshop)"
            key = normalize_name(aura_name)
            entry = {
                "rarity": rarity,
                "native_rarity": native_rarity_value,
                # Fixed-chance auras ("chance is not affected by Lucks" —
                # Illusionary, Meta, Cryogenic and the potion-gated drops)
                # roll at their raw 1 in N; the sim must never luck-scale them.
                "luck_exempt": bool(re.search(
                    r"unaffected by luck|not affected by (?:the )?luck", combined, re.I)),
                "exclusive_biome": [biome, multiplier] if biome and not native else ["None", 1],
                "native_biome": [biome, multiplier] if biome and native else ["None", 1],
                "limited": limited or "limited" in lowered,
                "obtainment": obtainment,
                "rarity_name": clean(fields.get("rarity_name", "")) or None,
                "description": clean(fields.get("description", "")),
                "flags": [f for f, on in (
                    ("unobtainable", unobtainable),
                    ("dev_exclusive", dev_exclusive),
                    ("removed", removed),
                    ("unreleased", unreleased),
                    ("limited", limited),
                    ("craftable", craftable),
                ) if on],
                "_metadata_source": "fandom",
            }
            page_title = fields.get("link", "").strip()
            if page_title:
                entry["_fandom_title"] = page_title
            if forced_type:
                entry["obtainment_type"] = forced_type
            if potion_obtained:
                entry["rarity_is_potion"] = True
            # Inherit the wiki rarity class from the section heading.
            if sec_cls and not entry.get("rarity_name"):
                entry["rarity_name"] = sec_cls
            low_head = (sec_head or "").lower()
            flags = entry.setdefault("flags", [])
            if "craftable" in low_head and "craftable" not in flags:
                flags.append("craftable")
            if ("event" in low_head and sec_cls is None) and "limited" not in flags:
                flags.append("limited")
                entry["limited"] = True
            if role and not dev_exclusive:
                entry["rarity_name"] = "Unobtainable"
            elif "dev exclusive" in low_head or "unobtainable" in low_head:
                for flag in ("dev_exclusive", "unobtainable"):
                    if flag not in flags:
                        flags.append(flag)
            if "removed" in low_head and "removed" not in flags:
                flags.append("removed")
            if locked_only and biome and entry["exclusive_biome"][0] == "None":
                entry["exclusive_biome"] = [biome, 1]
            box_image = clean(fields.get("image", ""))
            if re.search(r"\.(?:gif|png|jpe?g|webp|avif|bmp)$", box_image, re.I) and not re.search(r"placeholder", box_image, re.I):
                entry["image_collection_url"] = "https://sol-rng.fandom.com/wiki/Special:FilePath/" + quote(box_image.replace(" ", "_"), safe="()!$&'*,;=:@-._~")
            results[key] = entry
        return results

    def _get_default_auras_data(self):
        """Bundled Fandom snapshot fallback (real wiki data captured offline).

        The file is over a megabyte of JSON, so the parsed result is kept
        in memory — the book asks for it on every click and re-reading it
        each time made the page feel like it was hanging.
        """
        cached = getattr(self, "_default_auras_data_cache", None)
        if isinstance(cached, dict) and cached:
            return cached
        path = os.path.join(os.path.dirname(__file__), "auras_fandom.json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data:
                for item in data.values():
                    if isinstance(item, dict):
                        item.setdefault("_metadata_source", "fandom_snapshot")
                try:
                    self._default_auras_data_cache = data
                except Exception:
                    pass
                return data
        except Exception as exc:
            print(f"Could not load bundled Fandom aura snapshot: {exc}")
        return {}

    def check_aura_in_logs(self, log_file_path):
        try:
            if not log_file_path or self.reconnecting_state or not self._game_ready_for_actions():
                return
            from .aura_alerts import equipped_aura, roll_rarity
            from .aura_lookup import aura_row, aura_snapshot, lookup_aura_key, pretty_aura_name

            # Start sets the cursor to EOF. A full rescan here would report last session's roll.
            lines = self.read_log_file_for_detector(log_file_path, pos_attr="last_position_aura", filter_chat=True)
            aura = next((name for line in reversed(lines) if (name := equipped_aura(line))), None)
            if not aura:
                return
            data, indices = aura_snapshot(self)
            key = lookup_aura_key(aura, *indices)
            if (key or aura) == getattr(self, "last_aura_found", None):
                return
            self.last_aura_found = key or aura
            try:
                self._daily_bump("auras")
            except Exception:
                pass

            info = aura_row(key, data, indices[1])
            biome = getattr(self, "current_biome", None)
            rarity = roll_rarity(info, biome)
            self._consider_aura_record(aura, biome, key=key, info=info)

            if not self.config.get("enable_aura_detection") or not self.get_webhook_list():
                return
            name = pretty_aura_name(aura, key)
            if self.aura_skipped_by_user_filter(name, rarity):
                return

            screenshot = None
            if self.config.get("aura_detection_screenshot"):
                try:
                    if not self.is_fishing_mode_enabled() and self.is_roblox_focused():
                        import io
                        image = self._capture_game_for_notification()
                        if image is not None:
                            with io.BytesIO() as data:
                                image.save(data, format="PNG")
                                screenshot = data.getvalue()
                except Exception as error:
                    self.error_logging(error, "Error taking aura screenshot")

            self.send_aura_webhook(name, rarity, screenshot_path=screenshot)

        except Exception as e:
            self.error_logging(e, "Error in main check_aura_in_logs function")

    def check_biome_in_logs(self):
        try:
            if getattr(self, "reconnecting_state", False):
                self._pending_biome_observation = None
                return
            log_file_path = self.get_latest_log_file()
            if not log_file_path:
                return
            log_lines = self.read_log_file(log_file_path)

            previous_log = getattr(self, "_last_biome_log", None)
            first_read = previous_log != log_file_path
            self._last_biome_log = log_file_path
            if previous_log and previous_log != log_file_path:
                self.current_biome = None
                self._previous_confirmed_biome = None
            observations = []
            for line in log_lines:
                if "[BloxstrapRPC]" not in line:
                    continue
                if re.search(r'"state"\s*:\s*"In Main Menu"', line):
                    observations.append(None)
                    continue
                if '"largeImage"' not in line:
                    continue
                if not re.search(r'"state"\s*:\s*"Equipped', line):
                    continue
                biome = canonical_biome_name(biome_label_from_presence(line))
                if biome and biome not in NON_BIOME_STATES | {"TIME"}:
                    observations.append(biome)

            pending = getattr(self, "_pending_biome_observation", None)
            self._pending_biome_observation = None
            if first_read:
                observations = observations[-1:]
            elif pending and pending[0] == log_file_path and (not observations or pending[1] in self.biome_data):
                observations.insert(0, pending[1])
            for biome in observations:
                # The read can outlive Stop or a quick Stop -> Start.
                if not getattr(self, "detection_running", True):
                    return
                self._pending_biome_observation = None
                if biome is None:
                    self.current_biome = None
                    self._previous_confirmed_biome = None
                    continue
                if biome in NON_BIOME_DIMENSIONS:
                    self._suspend_biome_actions()
                    continue
                if biome not in self.biome_data:
                    self._pending_biome_observation = (log_file_path, biome)
                    self._suspend_biome_actions()
                    self._request_biome_refresh(unknown=True)
                    continue
                previous = getattr(self, "_previous_confirmed_biome", None)
                self._previous_confirmed_biome = None
                if biome == previous and self.current_biome is None:
                    self.current_biome = biome
                    callback = getattr(self, "on_biome_update", None)
                    if callable(callback):
                        callback(biome)
                elif biome != self.current_biome:
                    self.handle_biome_detection(biome, last_biome=previous)

        except Exception as exc:
            self.error_logging(exc, "Could not read biome presence.")

    def _suspend_biome_actions(self):
        if self.current_biome is None:
            return
        self._previous_confirmed_biome = self.current_biome
        self.current_biome = None
        self._action_scheduler.set_biome_action(None)
        callback = getattr(self, "on_biome_update", None)
        if callable(callback):
            callback("")

    def _enforce_auto_roll_biome(self, biome):
        """Disable Auto-Roll In Biome .

        When a SELECTED biome is detected, the in-game Auto-Roll toggle must
        be OFF; in any other biome it must be ON. The current state is read
        by OCR from the calibrated status region ("Auto-roll: ON/OFF") and
        the toggle point is clicked only when the state disagrees - never
        blind. The whole check runs as a queued ActionScheduler job, so it
        waits for any current action (Memory Match, quest claim, Eden, ...)
        to finish instead of interrupting it; one pending job is enough,
        it re-reads the CURRENT biome and fresh OCR when it actually runs.
        """
        try:
            if self.config.get("enable_idle_mode", False) or not self.config.get("auto_roll_biome_enabled", False):
                return
            if getattr(self, "reconnecting_state", False):
                return
            region = self.config.get("autoroll_status_region") or []
            button = self.config.get("autoroll_toggle_button") or []
            try:
                region_ok = len(region) == 4 and all(float(v) > 0 for v in region[2:])
                button_ok = len(button) == 2 and tuple(int(v) for v in button) != (0, 0)
            except Exception:
                return
            if not (region_ok and button_ok):
                return

            # Dedup: one queued/running job is enough - it always re-reads
            # self.current_biome and fresh OCR at execution time, so it
            # covers later biome changes too. Never spam the queue.
            if getattr(self, "_autoroll_pending", False):
                return
            self._autoroll_pending = True

            def _job():
                try:
                    if (not self.detection_running or self.reconnecting_state
                            or self.config.get("enable_idle_mode") or not self.config.get("auto_roll_biome_enabled")
                            or not self._game_ready_for_actions()):
                        return
                    selected = {str(b).strip().upper() for b in (self.config.get("auto_roll_biome_list") or [])}
                    biome_now = str(getattr(self, "current_biome", "") or "")
                    if not biome_now:
                        return
                    should_be_off = biome_now.strip().upper() in selected
                    region = self.config.get("autoroll_status_region") or []
                    button = self.config.get("autoroll_toggle_button") or []
                    if len(region) != 4 or not all(float(v) > 0 for v in region[2:]):
                        return
                    if len(button) != 2 or tuple(int(v) for v in button) == (0, 0):
                        return
                    if not self.activate_roblox_window():
                        return
                    text = self.extract_text_winocr(tuple(int(v) for v in region)) or ""
                    norm = re.sub(r"[^a-z]", "", text.lower())
                    if norm in ("off", "autorolloff"):
                        status = "off"
                    elif norm in ("on", "autorollon"):
                        status = "on"
                    else:
                        # OCR read nothing usable - never blind-click.
                        self.append_log(f"[Auto-Roll] {biome_now}: status OCR unreadable - skipped.")
                        return
                    bx, by = int(button[0]), int(button[1])
                    if (self.current_biome != biome_now or not self.detection_running
                            or not self._game_ready_for_actions() or not self.config.get("auto_roll_biome_enabled")):
                        return
                    if should_be_off and status == "on" and self.Global_MouseClick(bx, by):
                        self.append_log(f"[Auto-Roll] {biome_now}: Auto-Roll was ON - disabled.")
                    elif not should_be_off and status == "off" and self.Global_MouseClick(bx, by):
                        self.append_log(f"[Auto-Roll] {biome_now}: Auto-Roll was OFF - enabled.")
                except Exception as e:
                    try:
                        self.error_logging(e, "auto roll biome enforce")
                    except Exception:
                        pass
                finally:
                    self._autoroll_pending = False

            scheduler = getattr(self, "_action_scheduler", None)
            if scheduler is not None:
                if not scheduler.enqueue_action(_job, name="autoroll_biome", priority=5):
                    self._autoroll_pending = False
            else:
                _job()
        except Exception:
            self._autoroll_pending = False

    def _is_rare_biome(self, biome):
        return biome in rare_biomes or getattr(self, "biome_data", {}).get(biome, {}).get("category") == "rare"

    def _queue_biome_actions(self, biome):
        if self.config.get("enable_idle_mode", False):
            self._action_scheduler.set_biome_action(None)
            return
        rare = self._is_rare_biome(biome)
        pop_entry = self._get_auto_pop_biome_entry(biome)
        pop = biome != "NORMAL" and pop_entry.get("enabled", False) and bool(
            self._build_auto_pop_buffs_to_use(pop_entry.get("buffs", {}), pop_entry.get("order", []))
        )
        reset_var = getattr(self, "reset_on_rare_var", None)
        reset = rare and reset_var and reset_var.get()
        confirm = rare and self.config.get("rare_biome_confirmation_popup", False)
        record = rare and self.config.get("record_rare_biome", False)
        glitched_buff = (
            biome in ("GLITCHED", "DREAMSPACE")
            and self.config.get("enable_buff_glitched", False)
            and not self.is_fishing_mode_enabled() and not self.config.get("enable_potion_crafting", False)
        )

        if not (pop or reset or confirm or record or glitched_buff):
            self._action_scheduler.set_biome_action(None)
            return

        detected_at = time.monotonic()
        def current():
            return self.detection_running and not self.reconnecting_state and self.current_biome == biome

        def run():
            if not current():
                return
            self.append_log(f"[Biome Actions] Starting for {biome}.")
            try:
                if confirm:
                    confirmed = self.confirm_biome_popup(biome)
                    self.just_reconnected = False
                    self.reconnect_confirm_deadline = None
                    if confirmed is False:
                        self.append_log(f"[BiomeConfirm] User chose to stop macro for {biome}.")
                        self.stop_detection()
                        return
                workshop_reset=getattr(self,"_potion_urgent_reset_job",None) is run
                self._potion_urgent_reset_job=None
                if reset and current() and not workshop_reset and self._reset_on_rare_impl(target_biome=biome):
                    self._mark_station_return_needed()
                    time.sleep(5.5)
                if pop and current():
                    self._auto_pop_buffs_for_current_biome_impl(target_biome=biome)
                if glitched_buff and current():
                    self.perform_glitched_enable_buff()
                if record and current():
                    self.trigger_biome_record(detected_at, current)
            finally:
                self.append_log(f"[Biome Actions] Finished for {biome}.")

        run._rare_biome = rare
        self._action_scheduler.set_biome_action(run)
        self.append_log(f"[Biome Actions] Queued for {biome}.")
        if rare:
            from .profile_urgent import refresh_current
            refresh_current(self)

    def _biome_screenshot(self, biome):
        if not self.is_roblox_focused():
            return None
        try:
            directory = str(IMAGES_DIR)
            os.makedirs(directory, exist_ok=True)
            path = os.path.join(directory, f"rare_biome_{biome.lower()}_{int(time.time())}.png")
            self._capture_game_for_notification().save(path)
            return path
        except Exception as e:
            self.error_logging(e, "Error taking rare biome screenshot")
            return None

    def _dispatch_biome_webhook(self, biome, message_type, phase, screenshot_path=None):
        with _BIOME_WEBHOOK_WORKER_LOCK:
            queue = getattr(self, "_biome_webhook_queue", None)
            if queue is None:
                self._biome_webhook_queue = queue = Queue(maxsize=128)
            worker = getattr(self, "_biome_webhook_worker", None)
            if worker is None or not worker.is_alive():
                worker = threading.Thread(target=self._send_biome_webhooks, args=(queue,),
                                          name="BiomeWebhooks", daemon=True)
                worker.start()
                self._biome_webhook_worker = worker
            try:
                queue.put_nowait((biome, message_type, phase, screenshot_path))
            except Full:
                self.append_log(f"[Webhook] Biome queue is full. Skipped {biome} {phase}.")

    def _send_biome_webhooks(self, queue):
        while True:
            biome, message_type, phase, screenshot_path = queue.get()
            try:
                self.send_webhook(biome, message_type, phase, screenshot_path=screenshot_path)
            except Exception as error:
                try:
                    self.error_logging(error, f"Could not send {biome} - {phase} webhook")
                except Exception:
                    pass
            finally:
                queue.task_done()

    def handle_biome_detection(self, biome, last_biome=None):
        try:
            biome = canonical_biome_name(biome)
            if biome in NON_BIOME_STATES | NON_BIOME_DIMENSIONS | {"TIME"} or biome not in self.biome_data:
                return
            if last_biome is not None:
                last_biome = canonical_biome_name(last_biome)
            if last_biome is None:
                last_biome = self.current_biome
            rare = self._is_rare_biome(biome)
            previous_rare = self._is_rare_biome(last_biome)

            now = datetime.now(timezone.utc)    

            self.append_log(f"Detected Biome: {biome_display_name(biome)}")

            self.current_biome = biome
            notifier = self.config.get("biome_notifier") or {}
            if not isinstance(notifier, dict):
                notifier = {}
            if last_biome and last_biome != biome and last_biome != "NORMAL":
                prev_message_type = notifier.get(last_biome, "Message" if previous_rare else "None")
                if prev_message_type != "None" or last_biome in {"GLITCHED", "DREAMSPACE", "CYBERSPACE"}:
                    self._dispatch_biome_webhook(last_biome, prev_message_type, "end")

            if biome != "NORMAL":
                message_type = notifier.get(biome, "Message" if rare else "None")
                if biome in {"GLITCHED", "DREAMSPACE", "CYBERSPACE"}:
                    message_type = "Ping"
                elif biome in admin_biomes:
                    message_type = "Message"
                screenshot_path = None
                if rare and self.config.get("rare_biome_screenshot", False):
                    screenshot_path = self._biome_screenshot(biome)
                self._dispatch_biome_webhook(biome, message_type, "start", screenshot_path)

            self._queue_biome_actions(biome)
            self.last_sent[biome] = now
            # Disable Auto-Roll In Biome: keep the in-game Auto-Roll toggle
            # OFF in selected biomes, ON everywhere else.
            try:
                self._enforce_auto_roll_biome(biome)
            except Exception:
                pass
            try:
                self.biome_history.append((now, biome))
                if len(self.biome_history) > 300:
                    self.biome_history = self.biome_history[-300:]
            except Exception:
                pass
            if biome not in self.biome_counts: self.biome_counts[biome] = 0
            self.biome_counts[biome] += 1
            self.update_stats()

            if hasattr(self, "on_biome_update") and callable(self.on_biome_update):
                self.on_biome_update(biome)

            if (
                previous_rare
                and not rare
                and bool(getattr(self, "_pending_fishing_failsafe_rejoin", False))
            ):
                self._pending_fishing_failsafe_rejoin = False
                self.append_log(
                    f"[FishingMode] Rare biome ended with deferred failsafe pending. Rejoining from {biome}."
                )
                if (self.is_fishing_mode_enabled() and self.config.get("auto_reconnect")
                        and self.config.get("fishing_failsafe_rejoin") and not self.reconnecting_state
                        and not getattr(self, "_remote_rejoin_requested", False)):
                    self._fishing_rejoin_requested = True
                    threading.Thread(
                        target=self.send_webhook_status,
                        args=("Rare biome ended. Running the delayed fishing failsafe rejoin now.",),
                        kwargs={"color": 0xffcc00}, daemon=True,
                    ).start()

            if biome != "NORMAL":
                try:
                    self._daily_bump("biomes", name=biome, at=now)
                except Exception:
                    pass

            if previous_rare and not rare:
                try:
                    if getattr(self, "teleport_back_to_limbo_var", None) and self.teleport_back_to_limbo_var.get() and not (self.config.get("enable_idle_mode", False)) and not self.is_fishing_mode_enabled():
                        self._action_scheduler.enqueue_action(self._teleport_crack_impl, name="teleport_back", priority=0)
                except Exception:
                    pass

        except Exception as e:
            self.error_logging(e,
                               f"Error in handle_biome_detection for biome: {biome}")

    def biome_loop_check(self):
        while self.detection_running:
            try:
                self.check_biome_in_logs()
                self._request_biome_refresh()
                self.update_session_time()
            except Exception as e:
                self.error_logging(e, "Error in biome_loop_check function.")
            time.sleep(1)

    def aura_loop_check(self):
        session = getattr(self, "_aura_session", None)
        paused = False
        while self.detection_running and session is getattr(self, "_aura_session", None):
            try:
                if self.enable_aura_detection_var.get() or self.enable_aura_record_var.get():
                    path = self.get_latest_log_file()
                    if paused and path:
                        # Rolls made while both switches were off aren't new alerts.
                        self.last_position_aura = os.path.getsize(path)
                        self._last_read_log_file_last_position_aura = path
                        self.last_aura_found = None
                        paused = False
                    elif not paused:
                        self.check_aura_in_logs(path)
                else:
                    paused = True
            except Exception as e:
                self.error_logging(e, "Error in aura_loop_check function.")
            time.sleep(0.6)

    def biome_itemchange_loop(self):
        while self.detection_running:
            try:
                with self.lock:
                    self.auto_biome_change()
            except Exception as e:
                self.error_logging(e, "Error in biome_itemchange_loop function.")
            time.sleep(1)

    def _mark_station_return_needed(self):
        if self.config.get("enable_idle_mode") or self.is_fishing_mode_enabled():
            return
        if self.config.get("enable_potion_crafting") and self.config.get("potion_occupancy") != "partial":
            self._potion_return_to_station = True
        if self.config.get("enable_jake_craft") and self.config.get("jake_craft_mode") == "full":
            self._jake_return_to_station = True

    def _resume_timer_after_reconnect(self):
        # The monitor and a pending launch can observe the same entry together.
        gate = self.__dict__.setdefault("_resume_input_gate", threading.Lock())
        if not gate.acquire(blocking=False):
            return
        try:
            if not getattr(self, "detection_running", True):
                return
            generation = getattr(self, "_detection_gen", None)
            recovery = getattr(self, "_reconnect_generation", 0)
            if getattr(self, "_camera_adjusting", None) is not None:
                return
            if getattr(self, "reconnecting_state", False) and hasattr(self, "_arm_rejoin_camera"):
                self._arm_rejoin_camera()
                if getattr(self, "_rejoin_camera_ticket", None) is not None:
                    self._latest_log_cache = None
                    self._adjust_camera_after_rejoin()
                elif self.config.get("zoom_out_on_reconnect", True) is not True:
                    self.append_log("[Camera] Zoom-out skipped: disabled.")
                if (not self.detection_running or generation != getattr(self, "_detection_gen", None)
                        or recovery != getattr(self, "_reconnect_generation", 0)):
                    return
            if (self.config.get("min_graphics_on_reconnect") is True
                    and self.detection_running and self.reconnecting_state):
                self._apply_min_graphics_after_reconnect()
                if (not self.detection_running or generation != getattr(self, "_detection_gen", None)
                        or recovery != getattr(self, "_reconnect_generation", 0)):
                    return
            if getattr(self, "timer_paused_by_disconnect", False):
                self.start_time = datetime.now()
                self.timer_paused_by_disconnect = False
                self.pause_reason = None
            else:
                if not self.start_time:
                    self.start_time = datetime.now()
            self._mark_station_return_needed()
            schedule = getattr(self, "_rejoin_schedule", None)
            if schedule is not None:
                # A normal reconnect that crossed the deadline counts too.
                schedule.reset(self.config)
            self._scheduled_rejoin_requested = False
            self._scheduled_rejoin_note = ""
            self._scheduled_rejoin_retry_at = 0.0
            self._scheduled_launch_guard = None
            self._latest_log_cache = None
            self._in_game_state_cache = None
            self._client_state_cache = None
            self._reconnect_launcher_started_at = None
            self._reconnect_launcher_baseline = None
            self._reconnect_launcher_retry_sent = False
            self._parked_retry_state = self._parked_retry_guard = None
            self._pinned_main_retry_count = 0
            self.reconnecting_state = False
            self.has_sent_disconnected_message = False
            # a disconnect line right after this is the tail of the same
            # event, the client writes two lines per disconnect
            self._disconnect_recovered_at = time.time()
            self.just_reconnected = True
            self.reconnect_confirm_deadline = time.monotonic() + 60
            self._parked_entry = None
            if getattr(self, "_deferred_outage", None):
                self._offline_since_ts, self._deferred_outage = self._deferred_outage, None
                self._report_offline_restored()
            self.set_title_threadsafe(f"""EndSol Macro {current_ver} (Running)""")
            self.save_config()
        except Exception as e:
            self.error_logging(e, "_resume_timer_after_reconnect")
        finally:
            gate.release()

    def fallback_reconnect(self, current_attempt):
        print(f"Attempting fallback reconnect from attempt {current_attempt}...")
        self.reconnecting_state = True
        # ONE reconnect cycle — never check_disconnect_loop() itself: that is
        # the forever-running monitoring loop and it used to swallow the
        # caller's thread (e.g. the Daily Check-In action) indefinitely.
        try:
            if not self._network_ready_for_reconnect():
                self._enter_offline_mode("Fallback reconnect needed but the internet connection is down.")
                return
            ok = bool(self._run_reconnect_cycle(current_attempt))
            if (not ok and self.detection_running and not self._mode_reconnect_is_parked()
                    and not getattr(self, "_offline_watch_active", False)
                    and not getattr(self, "_reconnect_in_progress", False)
                    and not getattr(self, "_waiting_for_pinned_main", False)):
                self._stop_launcher_reconnect("Fallback reconnect could not confirm game entry.")
        finally:
            if not getattr(self, "detection_running", False):
                self.reconnecting_state = False

    def _find_latest_log_file(self):
        try:
            if not os.path.isdir(self.logs_dir):
                return None
            files = [path for path in self._client_log_files() if os.path.isfile(path)]
            if not files:
                return None
            return max(files, key=os.path.getmtime)
        except:
            return None

    def auto_biome_change(self):
        if self.is_fishing_mode_enabled():
            return
        # Items and periodic screenshots click inside the Roblox window, so
        # the macro must be past the loading screen: reconnecting_state alone
        # did not cover a client that sat in the menu without a new drop line.
        if not self._game_ready_for_actions():
            return

        try:
            mt_cooldown = timedelta(minutes=int(self.mt_duration_var.get()) if self.mt_duration_var.get() else 1)
        except ValueError:
            mt_cooldown = timedelta(minutes=1)

        try:
            if (not self.reconnecting_state
                and not (self.config.get("enable_idle_mode", False))
                and not self._potion_owns_game()
                and getattr(self, "periodical_aura_var", None) and self.periodical_aura_var.get()):
                try:
                    interval_min = float(self.periodical_aura_interval_var.get())
                except Exception:
                    interval_min = 5.0
                if (datetime.now() - getattr(self, "last_aura_screenshot_time", datetime.min)) >= timedelta(minutes=interval_min):
                    self._action_scheduler.enqueue_action(self.perform_periodic_aura_screenshot_sync, name="periodical:aura", priority=2)
        except Exception:
            pass

        try:
            if (not self.reconnecting_state
                and not (self.config.get("enable_idle_mode", False))
                and not self._potion_owns_game()
                and getattr(self, "periodical_inventory_var", None) and self.periodical_inventory_var.get()):
                try:
                    interval_min = float(self.periodical_inventory_interval_var.get())
                except Exception:
                    interval_min = 5.0
                if (datetime.now() - getattr(self, "last_inventory_screenshot_time", datetime.min)) >= timedelta(minutes=interval_min):
                    self._action_scheduler.enqueue_action(self.perform_periodic_inventory_screenshot_sync, name="periodical:inventory", priority=3)
        except Exception:
            pass

        try:
            crack_cooldown = timedelta(minutes=int(self.config.get("portable_crack_interval", "3")))
        except (ValueError, TypeError):
            crack_cooldown = timedelta(minutes=3)

        # Single-flight: both detection loops tick in parallel, so guard the
        # whole item-usage block with a non-blocking lock. This prevents two
        # threads from passing the same cooldown check simultaneously.
        item_lock = getattr(self, "_item_usage_lock", None)
        if item_lock is None:
            item_lock = threading.Lock()
            self._item_usage_lock = item_lock
        if not item_lock.acquire(blocking=False):
            return
        try:
            _startup_gate = getattr(self, "_items_startup_gate", datetime.min)
            if datetime.now() < _startup_gate:
                return
            jake_busy = getattr(self, "_jake_full_owns_game", lambda: False)()

            if not jake_busy and self.config.get("teleport_portable_crack") and datetime.now() - getattr(self, 'last_crack_time', datetime.min) >= crack_cooldown and not getattr(self, '_br_sc_running', False) and not getattr(self, '_portable_crack_running', False) and not getattr(self, '_mt_running', False) and not getattr(self, '_remote_running', False) and not (getattr(self, '_eden_running', False) or getattr(self, '_potion_thread_active', False)) and not getattr(self, 'auto_pop_state', False) and datetime.now() >= getattr(self, '_cancel_next_actions_until', datetime.min) and not (self.config.get("enable_idle_mode", False)) and not self._macro_busy_reason(for_queue=True):
                try:
                    self.use_portable_crack()
                    self.append_log("[Items] Portable Crack requested.")
                finally:
                    self.last_crack_time = datetime.now()

            if not jake_busy and not self.is_fishing_mode_enabled() and self.mt_var.get() and datetime.now() - self.last_mt_time >= mt_cooldown and not getattr(self,
                                                                                                        '_br_sc_running',
                                                                                                        False) and not getattr(self, '_portable_crack_running', False) and not getattr(
                            self, '_mt_running', False) and not getattr(self, '_remote_running', False) and not getattr(
                            self, '_br_sc_running', False) and not getattr(self, 'auto_pop_state', False) and datetime.now() >= getattr(self, '_cancel_next_actions_until',
                                                                                datetime.min) and not (self.config.get("enable_idle_mode", False)) and not self._macro_busy_reason(for_queue=True):
                try:
                    self.use_merchant_teleporter()
                    self.last_mt_time = datetime.now()
                finally:
                    self.last_mt_time = datetime.now()

            try:
                sc_cooldown = timedelta(minutes=int(self.sc_duration_var.get()) if self.sc_duration_var.get() else 20)
            except ValueError:
                sc_cooldown = timedelta(minutes=20)

            if self.sc_var.get() and datetime.now() - self.last_sc_time >= sc_cooldown and not getattr(self,
                                                                                                        '_br_sc_running',
                                                                                                        False) and not getattr(self, '_portable_crack_running', False) and not getattr(
                            self, '_mt_running', False) and not getattr(self, '_remote_running', False) and not getattr(
                            self, '_br_sc_running', False) and not getattr(self, 'auto_pop_state', False) and datetime.now() >= getattr(self, '_cancel_next_actions_until',
                                                                                    datetime.min) and not (self.config.get("enable_idle_mode", False)) and not self._macro_busy_reason(for_queue=True):
                    # Pre-check the same conditions the implementation will check
                    # when it runs. If blocked (e.g. disabled biome), do NOT
                    # enqueue and do NOT consume the cooldown — retry on the
                    # next tick instead, so the item is used as soon as the
                    # block clears.
                    _sc_blocked = self.br_sc_blocked_reason(for_queue=True)
                    if _sc_blocked:
                        self._log_item_postponed("Strange Controller", _sc_blocked)
                    else:
                        self.use_br_sc('strange controller')
                        self.last_sc_time = datetime.now()
                        self.append_log("[Items] Strange Controller requested; next in "
                                        + str(self.sc_duration_var.get() or 20) + " min.")

            try:
                br_cooldown = timedelta(minutes=int(self.br_duration_var.get()) if self.br_duration_var.get() else 35)
            except ValueError:
                br_cooldown = timedelta(minutes=35)

            if self.br_var.get() and datetime.now() - self.last_br_time >= br_cooldown and not getattr(self,
                                                                                                        '_br_sc_running',
                                                                                                        False) and not getattr(self, '_portable_crack_running', False) and not getattr(
                            self, '_mt_running', False) and not getattr(self, '_remote_running', False) and not getattr(
                            self, '_br_sc_running', False) and not getattr(self, 'auto_pop_state', False) and datetime.now() >= getattr(self, '_cancel_next_actions_until',
                                                                                    datetime.min) and not (self.config.get("enable_idle_mode", False)) and not self._macro_busy_reason(for_queue=True):
                    _br_blocked = self.br_sc_blocked_reason(for_queue=True)
                    if _br_blocked:
                        self._log_item_postponed("Biome Randomizer", _br_blocked)
                    else:
                        self.use_br_sc('biome randomizer')
                        self.last_br_time = datetime.now()
                        self.append_log("[Items] Biome Randomizer requested; next in "
                                        + str(self.br_duration_var.get() or 35) + " min.")

            # The selector follows the ordinary SC and BR queue. A newly reached
            # protected or selected biome will block it before any inventory input.
            if (self.config.get("biome_selector") is True
                    and time.time() >= getattr(self, "_bs_next_attempt_at", 0)
                    and not getattr(self, "_br_sc_running", False)
                    and not getattr(self, "_portable_crack_running", False)
                    and not getattr(self, "_mt_running", False)
                    and not getattr(self, "_remote_running", False)
                    and not getattr(self, "auto_pop_state", False)
                    and datetime.now() >= getattr(self, "_cancel_next_actions_until", datetime.min)
                    and not self.config.get("enable_idle_mode", False)
                    and not self._macro_busy_reason(for_queue=True)
                    and self._bs_allowed(for_queue=True)):
                self._action_scheduler.enqueue_action(self._use_bs_impl, name="use_br_sc:biome selector", priority=6, coalesce=True)
        finally:
            item_lock.release()

    def perform_periodic_aura_screenshot_sync(self):
        if not self.detection_running or self.reconnecting_state:
            return
        if not self._game_ready_for_actions():
            return
        if self._potion_owns_game():
            return
        if hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked():
            return
        if self._macro_busy_reason(include_scheduler=False):
            return
        inventory_close_button = self.config.get("inventory_close_button", DEFAULT_CONFIG["inventory_close_button"])
        try:
            if self.config.get("enable_idle_mode", False):
                return
            if not getattr(self, "periodical_aura_var", None) or not self.periodical_aura_var.get():
                return
            try:
                interval_min = float(self.periodical_aura_interval_var.get())
            except Exception:
                interval_min = 5.0
            if (datetime.now() - getattr(self, "last_aura_screenshot_time", datetime.min)) < timedelta(minutes=interval_min):
                return
            if not self.check_roblox_procs(): return
            
            for _ in range(4):
                if not self.detection_running or (hasattr(self, "_is_fishing_blocked") and self._is_fishing_blocked()):
                    return
                self.activate_roblox_window()
                time.sleep(0.8)
            
            aura_menu = self.config.get("aura_menu", [0, 0])
            search_bar = self.config.get(
                "aura_search_bar",
                self.config.get("search_bar", DEFAULT_CONFIG["search_bar"]),
            )
            if aura_menu and aura_menu[0]:
                hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())

                def aura_input_ready():
                    return self.detection_running and not self.reconnecting_state and not self._is_fishing_blocked()

                if not self._ensure_chat_closed_for_aura(hwnd=hwnd, can_input=aura_input_ready):
                    return
                if not self.Global_MouseClick(*aura_menu, before_click=aura_input_ready, expected_hwnd=hwnd):
                    return
                time.sleep(0.67)
                self.Global_MouseClick(*search_bar, before_click=aura_input_ready, expected_hwnd=hwnd)
                time.sleep(0.67)
                try:
                    screenshot_dir = str(IMAGES_DIR)
                    os.makedirs(screenshot_dir, exist_ok=True)
                    filename = os.path.join(screenshot_dir, f"aura_screenshot_{int(time.time())}.png")
                    if not self._roblox_input_ready(hwnd):
                        self.append_log("[Aura Screenshot] Roblox not focused, skipping screenshot")
                    else:
                        img = self._capture_game_for_notification()
                        img.save(filename)
                        self.send_aura_screenshot_webhook(filename)
                    self.last_aura_screenshot_time = datetime.now()
                except Exception as e:
                    self.error_logging(e, "Error taking/sending aura screenshot")
                finally:
                    if self._roblox_input_ready(hwnd):
                        self.Global_MouseClick(*inventory_close_button, before_click=lambda: self._roblox_input_ready(hwnd), expected_hwnd=hwnd)
                        time.sleep(0.67)
        except Exception as e:
            self.error_logging(e, "Error in perform_periodic_aura_screenshot_sync")

    def use_merchant_teleporter(self):
        if getattr(self, "_jake_full_owns_game", lambda: False)():
            return
        try:
            if self.config.get("enable_idle_mode", False):
                return
            if self._potion_owns_game():
                return
            self._action_scheduler.enqueue_action(self._merchant_teleporter_impl, name="merchant_tele", priority=5)
        except Exception:
            try:
                if self.config.get("enable_idle_mode", False):
                    return
                self._merchant_teleporter_impl()
            except Exception:
                pass

    def _merchant_teleporter_impl(self):
        self._last_merchant_sequence_ran = False
        self._last_merchant_sequence_requires_reset = False
        self._last_merchant_visit_completed = False
        if getattr(self, "_jake_full_owns_game", lambda: False)():
            return
        if getattr(self, "_br_sc_running", False) or getattr(self, "_mt_running", False):
            return
        fishing = self._owns_fishing_callback()
        if self.is_fishing_mode_enabled() and not fishing:
            return
        if getattr(self, "_eden_running", False) or self._potion_owns_game():
            return
        if not self._game_ready_for_actions():
            return
        if not merchant_point_configured(self.config.get("merchant_leave_button", DEFAULT_CONFIG["merchant_leave_button"])):
            self._log_item_postponed("Merchant Teleporter", "calibrate Merchant Leave Button")
            return

        self._mt_running = True
        try:
            def allowed():
                return (self.detection_running and not self.reconnecting_state
                        and not self.auto_pop_state and not self.on_auto_merchant_state
                        and (self._fishing_item_allowed() if fishing else not self._biome_action_pending())
                        and not getattr(self, "_jake_full_owns_game", lambda: False)())

            if self._biome_action_pending() or not allowed():
                self._log_item_postponed("Merchant Teleporter", "biome or handoff active")
                return
            self._merchant_detail("Looking for Merchant Teleporter in inventory.")
            used = self._use_inventory_item("merchant teleporter", allowed=allowed, fishing=fishing,
                                            replace=replace_field_text)
            if not used:
                self._merchant_detail("Merchant Teleporter use did not complete.")
                return
            self._merchant_detail("Merchant Teleporter use sent; waiting to talk to the merchant.")
            self._last_merchant_sequence_ran = True
            self._last_merchant_sequence_requires_reset = fishing
            if (getattr(self, "_fishing_panel_pending", None) or self._biome_action_pending()
                    or not self._merchant_wait(1.25, lambda: not allowed() or not self.is_roblox_focused())
                    or self._biome_action_pending() or not self._game_ready_for_actions()):
                self.append_log("[Merchant] Teleporter used; dialogue check interrupted before merchant detection.")
                return
            self._last_merchant_visit_completed = bool(self.Merchant_Handler())
            if not self._last_merchant_visit_completed:
                self.append_log("[Merchant] Shop visit not completed after using the teleporter.")
            if not fishing and allowed():
                limbo = getattr(self, "auto_merchant_in_limbo_var", None)
                if limbo is not None and limbo.get():
                    self._teleport_crack_impl()
        except Exception as e:
            self.error_logging(e, "Error in use_merchant_teleporter function.")
        finally:
            self._mt_running = False
            self._cancel_next_actions_until = datetime.min

    def _consider_aura_record(self, aura, biome, *, key=None, info=None):
        from .aura_alerts import listed, rarity_number, roll_rarity
        flag = getattr(self, "enable_aura_record_var", None)
        if flag is None or not flag.get():
            return
        if info is None:
            key, info = self._resolve_aura_info_for_webhook(aura, hydrate=False)
        rarity = roll_rarity(info, biome)
        minimum = rarity_number(self.aura_record_minimum_var.get(), 200000)
        if (rarity is not None and rarity >= minimum) or listed(
            self.config.get("force_record_auras"), aura, key, info.get("name"), info.get("_fandom_title")
        ):
            self.trigger_aura_record()

    def _aura_record_foreground(self):
        # Clip shortcuts are global; unlike game controls they do not target the main account.
        try:
            hwnd = win32gui.GetForegroundWindow()
            if not hwnd or hwnd not in self._find_roblox_hwnds() or not self._roblox_input_ready(hwnd):
                return None
            if sys.platform == "win32":
                # The window scan is cached; reject a reused HWND before sending input.
                from .windows_process import in_runtime_session
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                proc = psutil.Process(pid)
                if (not in_runtime_session(pid) or proc.username().casefold() != psutil.Process().username().casefold()
                        or not is_roblox_process({"name": proc.name(), "exe": proc.exe()})):
                    return None
            return hwnd if win32gui.GetForegroundWindow() == hwnd else None
        except Exception:
            return None

    def trigger_aura_record(self):
        session = getattr(self, "_aura_session", None)
        if session is None or not self.detection_running or not self.enable_aura_record_var.get():
            return
        pending = (session, object())
        with _AURA_RECORD_LOCK:
            existing = getattr(self, "_aura_record_pending", None)
            if existing and existing[0] is session:
                return
            self._aura_record_pending = pending
        deadline = time.monotonic() + 45.0

        def enabled():
            return (self.detection_running and session is getattr(self, "_aura_session", None)
                    and getattr(self, "_aura_record_pending", None) is pending
                    and self.enable_aura_record_var.get())

        def finish():
            with _AURA_RECORD_LOCK:
                if getattr(self, "_aura_record_pending", None) is pending:
                    self._aura_record_pending = None

        def schedule(delay):
            timer = threading.Timer(delay, aura_record)
            timer.daemon = True
            timer.start()

        def aura_record():
            if not enabled():
                finish()
                return
            if time.monotonic() > deadline:
                finish()
                self.append_log("[Aura] Clip skipped: no safe Roblox foreground or input slot.")
                return
            # Share the input lock with account rotation, without queueing behind the main game.
            lock = getattr(getattr(self, "_action_scheduler", None), "_action_lock", None)
            sent = False
            try:
                if lock is not None and lock.acquire(blocking=False):
                    try:
                        keys = [key.strip().lower() for key in self.aura_record_keybind_var.get().split("+") if key.strip()]
                        keys = ["ctrl" if key == "control" else key for key in keys]
                        if not keys:
                            finish()
                            return
                        hwnd = self._aura_record_foreground()
                        if hwnd and enabled() and win32gui.GetForegroundWindow() == hwnd:
                            sent = True
                            pyautogui.hotkey(*keys)
                    finally:
                        lock.release()
                if sent or not enabled():
                    finish()
                elif time.monotonic() < deadline:
                    schedule(1.0)
                else:
                    finish()
                    self.append_log("[Aura] Clip skipped: no safe Roblox foreground or input slot.")
            except Exception as e:
                finish()
                self.error_logging(e, "Error in trigger_aura_record")

        schedule(30.0)

    def trigger_biome_record(self, detected_at, current):
        try:
            keys = [key.strip() for key in self.rarest_biome_keybind_var.get().split("+") if key.strip()]
            if not keys:
                return
            try:
                delay = float(self.config.get("rare_biome_record_delay", 5) or 5)
            except (TypeError, ValueError):
                delay = 5.0
            due = detected_at + max(0.0, min(delay, 30.0))
            while current() and time.monotonic() < due:
                time.sleep(min(0.1, max(0.0, due - time.monotonic())))
            if current():
                pyautogui.hotkey(*keys)
        except Exception as e:
            self.error_logging(e, "Error in trigger_biome_record")
