from .base_support import *
from .biome_icons import BIOME_ICON_FILES, MACRO_FOOTER_ICON_URL, biome_icon_url
from .config import parse_webhook_urls
from pathlib import Path

CUSTOM_WEBHOOK_MESSAGE_LIMIT = 300
# SINGULARITY and THE RADIANT FOREST are rare biomes but keep their webhook
# embed fully configurable (Message/None + custom text + custom ping) instead
# of forcing the special rare-biome embed like GLITCHED/DREAMSPACE/CYBERSPACE.
WEBHOOK_SPECIAL_MESSAGE_BIOMES = set(special_message_biomes) - {"SINGULARITY", "THE RADIANT FOREST"}


def webhook_enabled(config, url):
    disabled = config.get("webhook_disabled_urls")
    return not isinstance(disabled, list) or not any(
        isinstance(entry, str) and entry.strip() == url for entry in disabled
    )


def webhook_mentions(value, default_type="userid"):
    mentions = {}
    for token in re.split(r"[,\s]+", str(value or "").strip()):
        raw = re.fullmatch(r"(&?)([0-9]{1,20})", token)
        mention = re.fullmatch(r"<@([&!]?)([0-9]{1,20})>", token)
        parsed = mention or raw
        if parsed:
            prefix, identifier = parsed.groups()
            role = prefix == "&" or (not mention and default_type == "roleid")
            mentions[f"<@{'&' if role else ''}{identifier}>"] = None
    return " ".join(list(mentions)[:80])


def webhook_allowed_mentions(content):
    if content == "@everyone":
        return {"parse": ["everyone"]}
    users = list(dict.fromkeys(re.findall(r"<@([0-9]{1,20})>", content)))
    roles = list(dict.fromkeys(re.findall(r"<@&([0-9]{1,20})>", content)))
    return {"parse": [], "users": users, "roles": roles}


def biome_webhook_content(config, biome, event_type, message_type):
    if event_type != "start" or message_type == "Test":
        return ""
    if biome in {"GLITCHED", "DREAMSPACE", "CYBERSPACE"}:
        return "@everyone"
    pings = config.get("biome_pings")
    entry = pings.get(biome) if isinstance(pings, dict) else None
    if isinstance(entry, dict):
        return webhook_mentions(entry.get("id"), str(entry.get("type") or "userid").strip().lower())
    return webhook_mentions(entry)


def webhook_join_link(config, webhook_url, server_link, *, rare_biome=False):
    restricted = config.get("webhook_rare_join_only_urls")
    if (server_link and webhook_url and not rare_biome and isinstance(restricted, list)
            and any(isinstance(url, str) and url.strip() == webhook_url for url in restricted)):
        return ""
    return server_link


def _normalize_aura_lookup(value):
    """Normalize log/wiki aura names without losing Unicode characters."""
    import unicodedata
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def _parse_rarity_value(value):
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


_RARITY_FRAGMENT_PATTERNS = (
    re.compile(r"\s*\((?:1\s*/\s*[\d.,]+|1\s+in\s+[\d.,]+)\)", re.IGNORECASE),
    re.compile(r"\b1\s*/\s*[\d.,]+\b"),
    re.compile(r"\b1\s+in\s+[\d.,]+\b", re.IGNORECASE),
)
_AURA_ODDS_RE = re.compile(r"\b1\s*(?:/|in\s+)\s*[\d,]+", re.I)


def _strip_rarity_fragments(text):
    """Remove a chance already displayed on the Rarity line."""
    out = str(text or "")
    for pattern in _RARITY_FRAGMENT_PATTERNS:
        out = pattern.sub("", out)
    return re.sub(r"\s{2,}", " ", out).strip(" -–—·,;")

def sanitize_custom_webhook_message(value):
    """Remove mentions/control characters while preserving user text verbatim."""
    text = str(value or "")
    text = text.replace("@", "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b\u200c\u200d\ufeff]", "", text)
    return text[:CUSTOM_WEBHOOK_MESSAGE_LIMIT].strip()

NATIVE_AURA_MULTIPLIERS = {
    "WINDY": "3x", "SNOWY": "3x", "RAINY": "4x",
    "SAND STORM": "4x", "HELL": "6x", "STARFALL": "5x",
    "HEAVEN": "5x", "CORRUPTION": "5x", "NULL": "1000x",
    "CYBERSPACE": "2x", "SINGULARITY": "5x",
    "LOST FOREST": "2x", "THE RADIANT FOREST": "2x",
    "GLITCHED": "N/A — unique rare-biome rules",
    "DREAMSPACE": "N/A — unique rare-biome rules",
}

def _custom_message_value(entry, phase, field):
    if not isinstance(entry, dict):
        return ""
    value = entry.get(f"{phase}_{field}")
    if value is None and field == "description":
        value = entry.get(phase, "")
    return sanitize_custom_webhook_message(value)

def _biome_metadata_lines(biome, biome_info):
    """Return only neutral metadata loaded for the detected biome.

    Do not expose hard-coded gameplay claims here. In particular, how_to_get
    and multiplier fields may come from legacy/community data and are not
    sufficiently verified to be presented as facts in a webhook.
    """
    # Spawn chance and duration are safe neutral fallback metadata. Gameplay
    # mechanics remain intentionally excluded regardless of source.
    spawn = str(biome_info.get("spawn_chance") or "Unknown")
    duration = str(biome_info.get("duration") or "Unknown")
    return [
        f"> **Biome:** {biome}",
        f"> **Spawn/Rarity:** {spawn}",
        f"> **Duration:** {duration}",
    ]

def _clean_obtainment_text(text) -> str:
    """Trim/collapse an obtainment blurb for webhook display."""
    t = str(text or "").strip()
    t = " ".join(t.split())
    return t


def _aura_source_condition_lines(aura_info, cls_type: str):
    info = aura_info if isinstance(aura_info, dict) else {}
    obtainment = _clean_obtainment_text(info.get("obtainment"))
    obtain_low = obtainment.lower()
    if "obtainment not verified" in obtain_low or "obtainment details unavailable" in obtain_low:
        obtainment = obtain_low = ""
    excl_list = info.get("exclusive_biome") if isinstance(info.get("exclusive_biome"), list) else []
    excl = str(excl_list[0]).strip() if excl_list and excl_list[0] not in (None, "", "None") else ""
    native_list = info.get("native_biome") if isinstance(info.get("native_biome"), list) else []
    native = str(native_list[0]).strip() if native_list and native_list[0] not in (None, "", "None") else ""
    cls_type = str(cls_type or "normal").strip().lower()
    luck_exempt = bool(info.get("luck_exempt") or info.get("luck_exempt_note"))
    if excl and "UNAFFECTED BY LUCK" in excl.upper():
        luck_exempt = True
        excl = re.sub(r"UNAFFECTED BY LUCK", "", excl, flags=re.IGNORECASE).strip(" -–—")
    luck_rule = "Unaffected by luck boosts" if luck_exempt else ""

    if obtain_low.startswith("limited") and "from " in obtain_low:
        # Limited auras can also come from a potion with separate odds.
        return f"👑 {obtainment}", ""

    if excl:
        rules = [luck_rule] if luck_rule else []
        if re.search(r"\b(?:cannot|can't|can not|does not|no)\b[^.;]{0,40}\b(?:breakthrough|bt)\b", obtain_low):
            rules.append("Breakthrough rolls don't apply")
        if obtainment and not obtain_low.startswith(("exclusive to", "native to", "limited")) and not re.match(
            r"^1\s*(?:in\s+|/)\s*\d", obtain_low
        ):
            if excl.lower() in obtain_low:
                return f"🌀 {_strip_rarity_fragments(obtainment)}", ""
            rules.insert(0, _strip_rarity_fragments(obtainment))
        return f"🌀 Exclusive to {excl}", " · ".join(rules)

    if native:
        source = "" if _parse_rarity_value(info.get("native_rarity")) else f"🌐 Native to {native}"
        if re.search(r"\bonly rolls? while\b", obtain_low):
            return source, obtainment
        return source, luck_rule

    if cls_type == "crafted" or any(k in obtain_low for k in ("craft", "workshop", "jake")):
        detail = obtainment
        if _parse_rarity_value(info.get("rarity")) and len(_AURA_ODDS_RE.findall(obtainment)) == 1:
            detail = _strip_rarity_fragments(detail)
        return (f"🔨 {detail}" if detail else "🔨 Crafted at Jake's Workshop", "")

    if cls_type == "potion_required" or "potion" in obtain_low:
        detail = obtainment
        if _parse_rarity_value(info.get("rarity")) and len(_AURA_ODDS_RE.findall(obtainment)) == 1:
            detail = _strip_rarity_fragments(detail)
        if "unaffected by luck" in obtain_low or "not affected by luck" in obtain_low:
            luck_rule = ""
        return (f"🧪 {detail}" if detail else "🧪 Requires a potion", luck_rule)

    if cls_type == "shop" or any(k in obtain_low for k in ("shop", "buy", "purchase", "merchant")):
        return (f"🏪 {_strip_rarity_fragments(obtainment)}" if obtainment else "🏪 Shop purchase", "")

    if cls_type == "quest_reward" or "quest" in obtain_low:
        return (f"🎁 {_strip_rarity_fragments(obtainment)}" if obtainment else "🎁 Quest reward", "")

    if cls_type == "event_exclusive" or "event" in obtain_low or "limited" in obtain_low:
        return (f"👑 {_strip_rarity_fragments(obtainment)}" if obtainment else "👑 Limited event aura", "")

    if cls_type == "limbo" or "limbo" in obtain_low:
        return "🌑 Limbo-exclusive aura", ""

    if cls_type == "breakthrough" or "breakthrough" in obtain_low:
        return "🎲 Breakthrough roll", ""

    if "standard roll" in obtain_low or "any biome" in obtain_low:
        return "🎲 Any biome (standard roll)", ""

    if obtainment:
        return f"🎲 {_strip_rarity_fragments(obtainment)}", ""

    return "Obtainment details unavailable", ""


def _aura_rarity_lines(aura_info, cls_type, rarity_value, rarity_name_field):
    """Display general odds and any distinct native odds."""
    info = aura_info if isinstance(aura_info, dict) else {}
    excl_list = info.get("exclusive_biome") if isinstance(info.get("exclusive_biome"), list) else []
    excl = str(excl_list[0]).strip() if excl_list and excl_list[0] not in (None, "", "None") else ""
    native_list = info.get("native_biome") if isinstance(info.get("native_biome"), list) else []
    native = str(native_list[0]).strip() if native_list and native_list[0] not in (None, "", "None") else ""
    native_rarity = _parse_rarity_value(info.get("native_rarity"))
    cls_type = str(cls_type or "normal").strip().lower()
    is_exclusive = bool(excl) or cls_type == "biome_exclusive"

    source_has_own_odds = cls_type in {"crafted", "potion_required"} and len(
        _AURA_ODDS_RE.findall(str(info.get("obtainment") or ""))
    ) > 1
    lines = []
    if rarity_value is not None and not source_has_own_odds:
        label = "Exclusive Rarity" if is_exclusive else "Rarity"
        line = f"> **{label}:** 1 in {rarity_value:,}"
        if rarity_name_field and isinstance(rarity_name_field, str) and rarity_name_field.strip():
            line = f"{line} [{rarity_name_field.strip()}]"
        lines.append(line)
    if native and not is_exclusive and native_rarity is not None:
        lines.append(f"> **Native:** {native} · 1 in {native_rarity:,}")
    return lines


class WebhookMixin:
    def _send_screenshot_webhook(self, screenshot_path, title, log_label="screenshot"):
        try:
            urls = self.get_webhook_list()
            if not urls:
                return
            icon_url = MACRO_FOOTER_ICON_URL
            embed = {
                "description": f"> ## {title}",
                "color": 0xffffff,
                "footer": {"text": f"EndSol Macro {current_ver}", "icon_url": icon_url},
                "timestamp": discord_timestamp()
            }
            for webhook_url in urls:
                try:
                    embed_copy = dict(embed)
                    embed_copy["image"] = {"url": f"attachment://{os.path.basename(screenshot_path)}"}
                    with open(screenshot_path, "rb") as image_file:
                        files = {"file": (os.path.basename(screenshot_path), image_file, "image/png")}
                        data = {"payload_json": json.dumps({"content": "", "embeds": [embed_copy]})}
                        safe_post(webhook_url, data=data, files=files, timeout=10)
                except Exception as e:
                    try:
                        self.append_log(f"Failed to send {log_label} to {webhook_url}: {e}")
                    except Exception:
                        pass
        except Exception as e:
            self.error_logging(e, f"Error in send_{log_label}_webhook")

    def send_screen_screenshot_webhook(self, screenshot_path):
        self._send_screenshot_webhook(screenshot_path, "Remote Screenshot", "remote screenshot")

    def send_quest_screenshot_webhook(self, screenshot_path):
        self._send_screenshot_webhook(screenshot_path, "Daily Quests Screenshot", "quest screenshot")

    def send_inventory_screenshot_webhook(self, screenshot_path):
        self._send_screenshot_webhook(screenshot_path, "Periodical Inventory Screenshot", "inventory screenshot")

    def send_aura_screenshot_webhook(self, screenshot_path):
        self._send_screenshot_webhook(screenshot_path, "Periodical Aura Screenshot", "aura screenshot")

    def get_webhook_list(self):
        try:
            if "webhook_urls" in self.config or "webhook_url" in self.config:
                raw = self.config.get("webhook_urls") or self.config.get("webhook_url")
            else:
                raw = getattr(self, "webhook_urls", [])
            return [url for url in parse_webhook_urls(raw) if webhook_enabled(self.config, url)]
        except Exception:
            return []

    def _extract_webhook_channel_id(self, payload):
        try:
            if not isinstance(payload, dict):
                return ""
            channel_id = payload.get("channel_id")
            if channel_id is None:
                channel_obj = payload.get("channel")
                if isinstance(channel_obj, dict):
                    channel_id = channel_obj.get("id")
            channel_id_str = str(channel_id).strip() if channel_id is not None else ""
            if channel_id_str.isdigit():
                return channel_id_str
            return ""
        except Exception:
            return ""

    def refresh_active_webhook_channels(self, force=False):
        try:
            urls = self.get_webhook_list()
            normalized_urls = [u.strip() for u in urls if isinstance(u, str) and u.strip()]

            cached_urls = getattr(self, "_active_webhook_channel_lookup_urls", [])
            cached_mentions = getattr(self, "_active_webhook_channel_mentions", [])
            last_resolve = getattr(self, "_webhook_channel_resolve_time", 0)
            cooldown = getattr(self, "_webhook_channel_resolve_cooldown", 60)
            now = time.time()

            if (
                not force
                and isinstance(cached_urls, list)
                and isinstance(cached_mentions, list)
                and normalized_urls == cached_urls
            ):
                return list(cached_mentions)

            if not force and (now - last_resolve) < cooldown:
                return list(cached_mentions)

            mentions = []
            got_429 = False
            for webhook_url in normalized_urls:
                try:
                    # 2s used to time out on most Discord round-trips; 8s +
                    # one retry survives slow/unstable networks.
                    response = safe_get(webhook_url, timeout=8, retries=1)
                    if response is None:
                        # Network-level failure (no response at all) - log it
                        # cleanly instead of crashing on status_code.
                        print(f"Webhook channel resolve skipped (network unreachable): {webhook_url}")
                        continue
                    if response.status_code == 429:
                        got_429 = True
                        retry_after = 120
                        try:
                            data = response.json()
                            retry_after = max(int(float(data.get("retry_after", 120))), 30)
                        except Exception:
                            pass
                        self._webhook_channel_resolve_cooldown = retry_after
                        print(f"[Webhook] Rate limited (429), backing off for {retry_after}s")
                        break
                    response.raise_for_status()
                    payload = response.json()
                    channel_id = self._extract_webhook_channel_id(payload)
                    if channel_id:
                        mentions.append(f"<#{channel_id}>")
                    else:
                        print(f"Failed to resolve channel_id from webhook payload: {webhook_url}")
                except requests.exceptions.HTTPError as e:
                    if "429" in str(e):
                        got_429 = True
                        self._webhook_channel_resolve_cooldown = 120
                        print(f"[Webhook] Rate limited (429), backing off for 120s")
                        break
                    print(f"Failed to resolve webhook channel for {webhook_url}: {e}")
                except Exception as e:
                    print(f"Failed to resolve webhook channel for {webhook_url}: {e}")

            self._webhook_channel_resolve_time = now
            if not got_429:
                self._webhook_channel_resolve_cooldown = 60
                self._active_webhook_channel_lookup_urls = normalized_urls
                self._active_webhook_channel_mentions = mentions
            return list(getattr(self, "_active_webhook_channel_mentions", []))
        except Exception:
            return []

    def _build_active_webhook_channels_field_value(self):
        mentions = self.refresh_active_webhook_channels()
        if not mentions:
            return "- (No webhook channels resolved)"
        return "\n".join(f"- {mention}" for mention in mentions)

    # Custom embed messages for rare biomes — unique look & feel per biome.
    # The flavour text is written by hand, but the facts that change with
    # every game update (duration, aura list) are filled in from the live
    # biome data — see _fill_rare_biome_facts.
    RARE_BIOME_CUSTOM = {
        "GLITCHED": {
            "color": 0xbfff00,
            "title_start": " BiOme sTarTed: GLITCHED ",
            "title_end": " ANOMALY FIXED ",
            "desc_start": (
                "> **Spawn:** {spawn}\n"
                "> **Duration:** {duration} | **BT:** {bt} Breakthrough\n"
                "> **Auras:** {count}\n"
                "> {auras}\n"
                "> \n"
                "> *Glitches and errors all around the server.*"
            ),
            "desc_end": "> ## Glitches are faded \n> The corruption has been purged. Normalcy restored.",
        },
        "DREAMSPACE": {
            "color": 0xea9dda,
            "title_start": "★ DREAMSPACE MANIFESTED ★",
            "title_end": "★ DREAMSPACE FADED ★",
            "desc_start": (
                "> **Spawn:** {spawn}\n"
                "> **Duration:** {duration} | **BT:** {bt} Breakthrough\n"
                "> **Auras:** {count}\n"
                "> {auras}\n"
                "> **Bonus:** Heavenly Potions can drop on the ground here\n"
                "> \n"
                "> *Reality bends. Dreams take shape. Roll now — the window is brief.*"
            ),
            "desc_end": "> ## ★ Dreams Fade ★\n> The dreamscape dissolves back into reality.",
        },
        "CYBERSPACE": {
            "color": 0x0A1A3D,
            "title_start": "⟨ CYBERSPACE INITIALIZED ⟩",
            "title_end": "⟨ CYBERSPACE TERMINATED ⟩",
            "desc_start": (
                "> ## ⟨ Welcome to the Digital Realm ⟩\n"
                "> **Spawn:** {spawn}\n"
                "> **Duration:** {duration} | **BT:** {bt} Breakthrough\n"
                "> **Auras:** {count}\n"
                "> {auras}\n"
                "> \n"
                "> *The grid is live.*"
            ),
            "desc_end": "> ## ⟨ Connection Closed ⟩\n> Cyberspace has been terminated. Back to analog.",
        },
        "SINGULARITY": {
            "color": 0xcf4023,
            "title_start": "◉ SINGULARITY FORMED ◉",
            "title_end": "◉ SINGULARITY COLLAPSED ◉",
            "desc_start": (
                "> **Spawn:** {spawn}\n"
                "> **Duration:** {duration} — or until somebody rolls {key_aura}\n"
                "> **BT:** {bt} Breakthrough | **Auras:** {count}\n"
                "> {auras}\n"
                "> \n"
                "> *A gravitational anomaly — and the one aura that ends it.*"
            ),
            "desc_end": "> ## ◉ Event Horizon Reached ◉\n> The singularity has collapsed. STARFALL may resume.",
        },
        "THE RADIANT FOREST": {
            "color": 0x8A48A8,
            "title_start": "✦ THE RADIANT FOREST REMEMBERS ✦",
            "title_end": "✦ MEMORIES LET GO ✦",
            "desc_start": (
                "> **Spawn:** {spawn}\n"
                "> **Duration:** {duration} | time locked to Nighttime | **{bt} Breakthrough**\n"
                "> **Auras:** {count}\n"
                "> {auras}\n"
                "> \n"
                "> *Yet again, THEIR Memories Begin to Let Go...*\n"
                "> *\"I will remember you again, I promise.\"*"
            ),
            "desc_end": "> ## ✦ The Forest Falls Silent ✦\n> The memories scatter as Nighttime lets go — until someone remembers again.",
        },
        # Event biomes have no custom copy: they use the generic
        # "Event Biome Started - <name>" branch with rarity and duration.

        "THE HYPERSPACE REALM": {
            "color": 0x9b59b6,
            "title_start": "◈ HYPERSPACE BREACHED ◈",
            "title_end": "◈ HYPERSPACE SEALED ◈",
            "desc_start": (
                "> ## ◈ Reality Distortion Detected ◈\n"
                "> **Source:** Admin-triggered event biome\n"
                "> **Duration:** Unknown | **Exclusive Auras:** Hyperspace-exclusive\n"
                "> \n"
                "> *The fabric of reality has been torn. Roll while you can.*"
            ),
            "desc_end": "> ## ◈ Dimensional Rift Closed ◈\n> The hyperspace realm has been sealed.",
        },
        "THE NULL'S EXISTENCE": {
            "color": 0x1a1a2e,
            "title_start": "\u26ab NULL'S EXISTENCE MANIFESTS \u26ab",
            "title_end": "\u26ab NULL'S EXISTENCE ENDS \u26ab",
            "desc_start": (
                "> ## \u26ab The Null Breaks Through \u26ab\n"
                "> **Source:** Admin-triggered event biome\n"
                "> **Duration:** Unknown | **Exclusive Auras:** Null-exclusive\n"
                "> \n"
                "> *Reality fractures. The void bleeds through. Roll while you can.*"
            ),
            "desc_end": "> ## \u26ab The Null Seals \u26ab\n> The NULL's Existence has been sealed. Reality stabilizes.",
        },
        "赤い満月": {
            "color": 0xcc0000,
            "title_start": "🌕 RED FULL MOON RISES 🌕",
            "title_end": "🌕 RED FULL MOON SETS 🌕",
            "desc_start": (
                "> ## 🌕 The Blood Moon Hangs Low 🌕\n"
                "> **Source:** Admin-triggered event biome (Red Full Moon)\n"
                "> **Duration:** Unknown | **Rare aura boosts active**\n"
                "> \n"
                "> *The crimson moon illuminates the server. Seize the moment.*"
            ),
            "desc_end": "> ## 🌕 Moonlight Fades 🌕\n> The Red Full Moon has set. Normal skies return.",
        },
        "THE CITADEL OF ORDERS": {
            "color": 0xc0a030,
            "title_start": "⚔ CITADEL OF ORDERS SUMMONED ⚔",
            "title_end": "⚔ CITADEL OF ORDERS DISPELLED ⚔",
            "desc_start": (
                "> ## ⚔ The Citadel Appears ⚔\n"
                "> **Source:** Admin-triggered event biome\n"
                "> **Duration:** Unknown | **Enhanced rolling conditions**\n"
                "> \n"
                "> *Ancient orders convene. The citadel grants its favor to the worthy.*"
            ),
            "desc_end": "> ## ⚔ The Citadel Dissolves ⚔\n> The Citadel of Orders has been dispelled.",
        },
    }

    @staticmethod
    def _compact_duration(duration):
        """'2 minutes and 44 seconds (164 seconds) before disappearing' -> '2m 44s'."""
        text = str(duration or "").strip()
        if not text:
            return ""
        seconds = None
        for pattern, factor in (
            (r"\(\s*(\d+)\s*(?:s|sec|secs|seconds?)\s*\)", 1),
            (r"(\d+)\s*(?:seconds?|secs?)\b", 1),
            (r"(\d+)\s*(?:minutes?|mins?)\b", 60),
            (r"\b(\d+)\s*(?:s|sec|secs)\b", 1),
        ):
            m = re.search(pattern, text, re.I)
            if m:
                seconds = int(m.group(1)) * factor
                break
        if not seconds:
            return text
        if seconds < 60:
            return f"{seconds}s"
        minutes, rest = divmod(seconds, 60)
        return f"{minutes}m {rest}s" if rest else f"{minutes} min"

    # the aura that ends the biome, Singularity ends on Astraios
    RARE_BIOME_KEY_AURA = {
        "SINGULARITY": "Astraios",
    }

    def _fill_rare_biome_facts(self, biome_meta, text, biome_key=""):
        """Fill the changing facts of a rare-biome message from the live data.

        The copy is written by hand, but the duration and the aura list change
        with every game update — so they are taken from the biome data instead
        of being hardcoded.
        """
        if not text:
            return text
        try:
            duration = self._compact_duration(biome_meta.get("duration"))
            auras = []
            for entry in (biome_meta.get("native_auras") or []):
                name = entry.get("name") if isinstance(entry, dict) else entry
                if name:
                    auras.append(str(name))
            multiplier = biome_meta.get("breakthrough_multiplier")
            text = text.replace("{duration}", duration or "Unknown")
            text = text.replace("{spawn}", str(biome_meta.get("spawn_chance") or "Unknown"))
            text = text.replace("{auras}", ", ".join(auras) if auras else "Unknown")
            text = text.replace("{count}", str(len(auras)) if auras else "Unknown")
            text = text.replace("{bt}", f"{multiplier}x" if multiplier else "Unknown")

            # how many of them roll through Breakthrough
            bt_names, plain_names, excl_extra, excl_in_list = self._classify_biome_auras(
                biome_meta, biome_key, auras)
            text = text.replace("{bt_count}", str(len(bt_names)))
            text = text.replace("{plain_count}", str(len(plain_names)))
            text = text.replace("{excl_count}", str(len(excl_extra)))
            text = text.replace("{excl_in_list}", str(len(excl_in_list)))

            key_aura = self.RARE_BIOME_KEY_AURA.get(str(biome_key or "").upper(), "")
            if key_aura:
                rarity = self._aura_rarity(key_aura)
                text = text.replace(
                    "{key_aura}",
                    f"{key_aura.upper()}" + (f" (1 in {rarity:,})" if rarity else ""),
                )
            else:
                text = text.replace("{key_aura}", "")
            return text
        except Exception:
            return text

    def _classify_biome_auras(self, biome_meta, biome_key, native_names):
        """Split the biome auras into (through Breakthrough, without,
        exclusive outside the list, exclusive inside the list).

        An aura rolls through Breakthrough when its in-biome chance is the
        global rarity divided by the biome multiplier. The wiki rounds both
        numbers, so the comparison needs a small tolerance.
        """
        bt, plain, excl_extra, excl_in_list = [], [], [], []
        try:
            from .aura_lookup import normalize_aura_name
            native_norm = {normalize_aura_name(n) for n in native_names}
            multiplier = biome_meta.get("breakthrough_multiplier")
            for name in native_names:
                entry = self._aura_data_by_name(name)
                if not entry or not multiplier:
                    plain.append(name)
                    continue
                try:
                    rar = float(entry.get("rarity"))
                    nat = float(entry.get("native_rarity"))
                except (TypeError, ValueError):
                    plain.append(name)
                    continue
                # the wiki rounds both numbers
                tolerance = max(2.0, rar * 0.005)
                if abs(nat * float(multiplier) - rar) <= tolerance:
                    bt.append(name)
                else:
                    plain.append(name)
            if biome_key:
                for key, entry in (self.auras_data or {}).items():
                    if not isinstance(entry, dict):
                        continue
                    ex = str((entry.get("exclusive_biome") or [""])[0] or "").upper()
                    if ex != str(biome_key).upper():
                        continue
                    nm = str(entry.get("name") or key)
                    if normalize_aura_name(nm) in native_norm:
                        excl_in_list.append(nm)
                    else:
                        excl_extra.append(nm)
        except Exception:
            pass
        return bt, plain, excl_extra, excl_in_list

    def _aura_data_by_name(self, name):
        """The aura record of a name, matched by the normalized form."""
        try:
            from .aura_lookup import normalize_aura_name
            target = normalize_aura_name(name)
            for key, entry in (self.auras_data or {}).items():
                if not isinstance(entry, dict):
                    continue
                if normalize_aura_name(entry.get("name") or key) == target:
                    return entry
        except Exception:
            pass
        return None

    def _aura_rarity(self, name):
        """The global rarity of an aura, formatted for the message."""
        entry = self._aura_data_by_name(name)
        if not entry:
            return None
        try:
            value = int(entry.get("rarity"))
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None

    def build_biome_webhook_description(self, biome, event_type, message_type="Test",
                                        custom_title=None, custom_desc=None,
                                        color_override=None, private_server_link=None,
                                        unix_ts=None, webhook_url=None):
        """Build the exact biome webhook description, color and ping content.

        Single source of truth shared by send_webhook and the Discord Webhook
        Customization preview, so the preview always matches what Discord
        actually receives. custom_title / custom_desc override the saved
        per-biome custom message for the built phase (unsaved UI edits);
        color_override ("#rrggbb" / "0xrrggbb") overrides the embed color.
        Returns {"description": str, "color": int, "content": str}.
        """
        if private_server_link is None:
            private_server_link = self.config.get("private_server_link", "")
        biome = canonical_biome_name(biome)
        biome_info = self.biome_data.get(biome, {})
        # A brand-new biome can carry an empty color until the wiki fills it
        # in — never let that crash the embed builder.
        color_str = (str(biome_info.get("color") or "").strip() or "0xffffff").replace("#", "")
        try:
            biome_color = int(color_str, 16)
        except ValueError:
            biome_color = 0x7C6CFF
        if unix_ts is None:
            unix_ts = int(time.time())
        timestamp_title = f"<t:{unix_ts}:F> (<t:{unix_ts}:R>)"
        content = biome_webhook_content(self.config, biome, event_type, message_type)

        # Classify the biome and load all custom fields before building the
        # message. These values must exist for both start and end events.
        biome_meta = self.biome_data.get(biome, {})
        category_norm = str(biome_meta.get("category", "")).strip().lower()
        is_concert = category_norm == "concert"
        is_admin = biome in admin_biomes or category_norm == "admin"
        is_rare = biome in rare_biomes or category_norm == "rare"
        is_event = not is_admin and not is_rare and category_norm == "event"
        rarity_text = str(biome_meta.get("spawn_chance") or "").strip()
        source_text = str(biome_meta.get("how_to_get") or "").strip()
        duration_text = str(biome_meta.get("duration") or "").strip()

        custom = self.RARE_BIOME_CUSTOM.get(biome) or {}
        user_rare_overrides = {}
        all_rare_overrides = self.config.get("custom_rare_biome_overrides", {}) or {}
        if isinstance(all_rare_overrides, dict) and isinstance(all_rare_overrides.get(biome), dict):
            user_rare_overrides = all_rare_overrides[biome]
        custom_messages = self.config.get("custom_webhook_messages", {}) or {}
        custom_entry = custom_messages.get(biome, {}) if isinstance(custom_messages, dict) else {}
        phase = "start" if event_type == "start" else "end"
        # Preview overrides: unsaved edits from the customization UI are
        # passed in directly so the preview matches the next real send.
        if custom_title is not None:
            custom_title_value = sanitize_custom_webhook_message(custom_title)
        else:
            custom_title_value = _custom_message_value(custom_entry, phase, "title")
        if custom_desc is not None:
            custom_description_value = sanitize_custom_webhook_message(custom_desc)
        else:
            custom_description_value = _custom_message_value(custom_entry, phase, "description")
        user_color = biome_meta.get("color")

        join_section = ""
        if event_type == "start":
            join_link = webhook_join_link(self.config, webhook_url, private_server_link, rare_biome=is_rare)
            if join_link:
                join_section = f"> ### **[Join Server]({join_link})**"

        def _without_duplicate_title(text, title):
            """Keep custom rare copy, but never print its title twice."""
            if not text:
                return ""
            wanted = " ".join(str(title or "").split()).casefold()
            kept = []
            for line in str(text).splitlines():
                raw_line = line.strip()
                normalized = raw_line.lstrip("># -*").strip()
                # Rare descriptions from old customization data sometimes
                # contain their own ## heading. The message already has one
                # canonical title line, so remove all markdown heading lines
                # from the copied body to prevent visual title duplication.
                if raw_line.startswith(("> ##", "##", "> #", "# ")):
                    continue
                if wanted and " ".join(normalized.split()).casefold() == wanted:
                    continue
                kept.append(line)
            return "\n".join(kept).strip()

        def _rarity_obtainment_line():
            """Info summary plus the in-game chat appearance ("[Biome]: phrase")."""
            lines_out = []
            spawn_text = str(rarity_text or "").strip()
            if spawn_text and spawn_text.casefold() not in {"unknown", "none", "n/a"}:
                lines_out.append(f"> **Spawn:** {spawn_text}")
            if source_text and str(source_text).strip().casefold() not in {"unknown", "not verified", "none", "n/a"}:
                info_text = str(source_text).strip()
                # The "[Biome]:" insert belongs with the chat phrase line
                # below — never inside the Info sentence itself.
                info_text = re.sub(r"^\s*\[[^\]]{1,40}\]\s*:\s*", "", info_text)
                # The Info line must never repeat the Spawn / Duration lines:
                # strip the shared spawn-rate and duration clauses, then every
                # numeric rarity (numbers live in the Spawn line only).
                if spawn_text and info_text.casefold().startswith(spawn_text.casefold()):
                    info_text = info_text[len(spawn_text):]
                info_text = re.sub(r"\bwith\s+a\s+spawn\s+rate\s+of\s+[^,;.]+[,:]?\s*", "", info_text, flags=re.I)
                info_text = re.sub(r"\b[a-z\s]*\bhas\s+a\s+spawn\s+rate\s+of\s+[^,;.]+[,.]?\s*", "", info_text, flags=re.I)
                info_text = re.sub(r"\s*(?:and\s+)?(?:a\s+)?duration\s+of\s+[^,;.]+", "", info_text, flags=re.I)
                info_text = re.sub(r"\(?\b1\s*(?:in|/)\s*[\d,]+(?:\.\d+)?(?:\s*/\s*\w+)?\s*%?\)?", "", info_text, flags=re.I)
                info_text = re.sub(r"\(\s*[\d.,%\s/]+\s*\)", "", info_text)
                info_text = re.sub(r"\s+", " ", info_text).strip(" ,;:-.")
                # A sentence reduced to just the biome name (or nothing) is
                # pure duplication of the lines above — drop the Info line.
                leftover = info_text.strip(" .").casefold()
                if leftover and leftover != biome.casefold() and len(leftover.split()) >= 3:
                    lines_out.append(f"> **Info:** {info_text}.")
            flavor = str(biome_meta.get("chat_message") or "").strip()
            if flavor:
                # Mirror the real in-game chat look: "[Biome]: phrase"
                lines_out.append(f"> [{biome}]: {flavor}")
            return "\n".join(lines_out)

        # The legacy layout is intentional: the Discord timestamp is the first
        # line of the message body, followed by one title and the message data.
        # Do not use the embed title field as well, otherwise Discord displays
        # the title twice when custom rare copy also contains a heading.
        if event_type == "start":
            custom_rare = self.RARE_BIOME_CUSTOM.get(biome) or {}
            # an event biome only takes this branch when it has its own
            # text, otherwise it loses the title
            if custom_rare and (is_rare or is_admin or is_event):
                unique_title = (user_rare_overrides.get("title_start") if user_rare_overrides else None) or (custom_rare.get("title_start") if custom_rare else None)
                unique_desc = (user_rare_overrides.get("desc_start") if user_rare_overrides else None) or (custom_rare.get("desc_start") if custom_rare else None)
                unique_desc = self._fill_rare_biome_facts(biome_meta, str(unique_desc or "")[:3500], biome)

                has_custom = bool(custom_title_value or custom_description_value)

                if has_custom:
                    # User custom message REPLACES the original
                    parts = [timestamp_title]
                    if custom_title_value:
                        parts.append(f"> ## {custom_title_value}")
                    else:
                        parts.append(f"> ## {unique_title}")
                    if custom_description_value:
                        parts.append(f"> {custom_description_value}")
                    # Footer: real biome + rarity
                    real_info = f"> *Real biome: {biome} · {rarity_text}*"
                    parts.append("")
                    parts.append(real_info)
                else:
                    # Original message — use RARE_BIOME_CUSTOM directly
                    parts = [timestamp_title, f"> ## {unique_title}"]
                    if unique_desc:
                        desc_lines = str(unique_desc).strip().splitlines()
                        heading_lower = " ".join(str(unique_title or "").split()).casefold()
                        for line in desc_lines:
                            raw = line.strip()
                            normalized = raw.lstrip("># -*").strip()
                            if raw.startswith(("> ##", "##")):
                                continue
                            if heading_lower and " ".join(normalized.split()).casefold() == heading_lower:
                                continue
                            parts.append(line)
                    else:
                        rarity_line = _rarity_obtainment_line()
                        if rarity_line:
                            parts.append(rarity_line)
                        if duration_text and str(duration_text).strip().casefold() not in {"unknown", "none", "n/a"}:
                            parts.append(f"> **Duration:** {duration_text}")

                if join_section:
                    parts.append("")
                    parts.append(join_section)

                description = "\n".join(parts)
            elif is_event:
                heading = custom_title_value if custom_title_value else f"Event Biome Started - {biome}"
                parts = [timestamp_title, f"> ## {heading}"]
                rarity_line = _rarity_obtainment_line()
                if rarity_line:
                    parts.append(rarity_line)
                if duration_text and str(duration_text).strip().casefold() not in {"unknown", "none", "n/a"}:
                    parts.append(f"> **Duration:** {duration_text}")
                extra = _without_duplicate_title(custom_description_value, heading)
                if extra:
                    parts.extend(["", extra])
                if join_section:
                    parts.append("")
                    parts.append(join_section)
                description = "\n".join(parts)
            else:
                default_title = f"Concert Started - {biome_display_name(biome)}" if is_concert else f"Biome Started - {biome}"
                heading = custom_title_value or default_title
                parts = [timestamp_title, f"> ## {heading}"]
                rarity_line = _rarity_obtainment_line()
                if rarity_line:
                    parts.append(rarity_line)
                if duration_text and str(duration_text).strip().casefold() not in {"unknown", "none", "n/a"}:
                    parts.append(f"> **Duration:** {duration_text}")
                if join_section:
                    parts.append(join_section)
                extra = _without_duplicate_title(custom_description_value, heading)
                if extra:
                    parts.extend(["", extra])
                description = "\n".join(parts)
        else:
            custom_rare = self.RARE_BIOME_CUSTOM.get(biome) or {}
            if custom_rare and (is_rare or is_admin or is_event):
                unique_title = (user_rare_overrides.get("title_end") if user_rare_overrides else None) or (custom_rare.get("title_end") if custom_rare else None)
                unique_desc = (user_rare_overrides.get("desc_end") if user_rare_overrides else None) or (custom_rare.get("desc_end") if custom_rare else None)

                has_custom = bool(custom_title_value or custom_description_value)

                if has_custom:
                    parts = [timestamp_title]
                    if custom_title_value:
                        parts.append(f"> ## {custom_title_value}")
                    else:
                        parts.append(f"> ## {unique_title}")
                    if custom_description_value:
                        parts.append(f"> {custom_description_value}")
                else:
                    parts = [timestamp_title, f"> ## {unique_title}"]
                    if unique_desc:
                        desc_lines = str(unique_desc).strip().splitlines()
                        heading_lower = " ".join(str(unique_title or "").split()).casefold()
                        for line in desc_lines:
                            raw = line.strip()
                            normalized = raw.lstrip("># -*").strip()
                            if raw.startswith(("> ##", "##")):
                                continue
                            if heading_lower and " ".join(normalized.split()).casefold() == heading_lower:
                                continue
                            parts.append(line)

                description = "\n".join(parts)
            else:
                default_title = f"Concert Ended - {biome_display_name(biome)}" if is_concert else f"Biome Ended - {biome}"
                heading = custom_title_value or default_title
                parts = [timestamp_title, f"> ## {heading}"]
                extra = _without_duplicate_title(custom_description_value, heading)
                if extra:
                    parts.extend(["", extra])
                description = "\n".join(parts)

        embed_color = discord_color(user_color) if user_color else (custom.get("color") if is_rare and custom else biome_color)
        if color_override:
            try:
                embed_color = int(str(color_override).replace("#", "").replace("0x", ""), 16)
            except (TypeError, ValueError):
                pass
        if len(description) > 4000:
            suffix = f"\n\n{join_section}" if join_section else ""
            description = description[:4000 - len(suffix)].rstrip() + suffix
        return {"description": description, "color": int(embed_color or 0) & 0xFFFFFF, "content": content}

    def _post_alert_embed(self, url, content, embed, label, attachments=()):
        with_files = dict(embed)
        files = {}
        for field, filename, image in attachments:
            if isinstance(image, bytes):
                data = image
            elif image:
                try:
                    with open(image, "rb") as file:
                        data = file.read()
                except OSError:
                    self.append_log(f"Could not attach {field} for {label}")
                    continue
            else:
                continue
            if data:
                key = f"file{len(files)}"
                files[key] = (filename, data, "image/png")
                with_files[field] = {"url": f"attachment://{filename}"}

        payload = {"content": content, "embeds": [embed], "allowed_mentions": webhook_allowed_mentions(content)}
        if files:
            multipart = {**payload, "embeds": [with_files]}
            response = safe_post(url, data={"payload_json": json.dumps(multipart)}, files=files, timeout=15)
            if response is not None and response.status_code in {400, 413, 415}:
                self.append_log(f"Attachment rejected for {label} (HTTP {response.status_code}); sending without files.")
                response = safe_post(url, json=payload, timeout=10)
        else:
            response = safe_post(url, json=payload, timeout=10)

        if response is None:
            self.append_log(f"Delivery unconfirmed for {label}")
        elif 200 <= response.status_code < 300:
            self.append_log(f"Sent {label} to webhook")
        else:
            self.append_log(f"Webhook rejected for {label}: HTTP {response.status_code}")
        return response.status_code if response is not None else None

    def send_webhook(self, biome, message_type, event_type, screenshot_path=None):
        biome = canonical_biome_name(biome)
        if biome not in self.biome_data:
            return
        if str(message_type).casefold() == "none" and biome not in WEBHOOK_SPECIAL_MESSAGE_BIOMES:
            return
        urls = self.get_webhook_list()

        if not urls:
            self.append_log("Webhook URL is missing/not included in the config")
            return

        biome_info = self.biome_data.get(biome, {})
        rare_start = event_type == "start" and (biome in rare_biomes or biome_info.get("category") == "rare")
        current_utc_time = discord_timestamp()
        unix_ts = int(time.time())
        icon_url = MACRO_FOOTER_ICON_URL
        embed = {
            "footer": {
                "text": f"""EndSol Macro {current_ver}""",
                "icon_url": icon_url
            },
            "timestamp": current_utc_time
        }
        attachments = []
        if event_type == "start":
            thumb_url = biome_info.get("thumbnail_url", "")
            if isinstance(thumb_url, str) and thumb_url.startswith(("https://", "http://")):
                embed["thumbnail"] = {"url": thumb_url}
            filename = BIOME_ICON_FILES.get(biome)
            if filename and (not thumb_url or thumb_url == biome_icon_url(biome)):
                path = Path(__file__).resolve().parent.parent / "assets" / "biome_icons" / filename
                if path.is_file():
                    attachments.append(("thumbnail", "biome.png", path))
        if screenshot_path:
            attachments.append(("image", "biome-screenshot.png", screenshot_path))

        for webhook_url in urls:
            label = f"{biome} - {event_type}"
            try:
                built = self.build_biome_webhook_description(
                    biome, event_type, message_type, unix_ts=unix_ts, webhook_url=webhook_url
                )
                alert = {**embed, "description": built["description"], "color": built["color"]}
            except Exception as error:
                self.append_log(f"Could not format {label}: {type(error).__name__}")
                if not rare_start:
                    continue
                alert = None
            try:
                status = self._post_alert_embed(webhook_url, built["content"], alert, label, attachments) if alert else 400
                if rare_start and status == 400:
                    link = webhook_join_link(self.config, webhook_url, self.config.get("private_server_link"), rare_biome=True)
                    description = f"**Rare biome started: {biome_display_name(biome)}**"
                    if link:
                        description += f"\n[Join Server]({link})"
                    content = biome_webhook_content(self.config, biome, event_type, message_type)
                    self._post_alert_embed(webhook_url, content, {**embed, "description": description}, label)
            except Exception as error:
                self.append_log(f"Failed to send {biome} - {event_type}: {type(error).__name__}")

    def send_merchant_webhook(self, merchant_name, screenshot_path=None, source="ocr", *, screenshot=None):
        urls = self.get_webhook_list()
        if not urls:
            self.append_log("Webhook URL is missing/not included in the config")
            return
        merchant_thumbnails = {
            "Mari": "https://i.postimg.cc/RZh2pw0j/mari.png",
            "Jester": "https://i.postimg.cc/7PBVsdTq/jester.png",
            "Rin": "https://i.postimg.cc/j5n9B6Km/rin.png"
        }
        
        # merchant_counts is incremented in Merchant_Handler (mixin_actions.py)
        if hasattr(self, "on_stats_update") and callable(self.on_stats_update):
            try:
                self.on_stats_update()
            except Exception:
                pass
        
        if merchant_name == "Mari":
            ping_id = self.mari_user_id_var.get() if hasattr(self, 'mari_user_id_var') else self.config.get("mari_user_id", "")
            ping_enabled = self.ping_mari_var.get() if hasattr(self, 'ping_mari_var') else self.config.get("ping_mari", False)
        elif merchant_name == "Jester":
            ping_id = self.jester_user_id_var.get() if hasattr(self, 'jester_user_id_var') else self.config.get("jester_user_id", "")
            ping_enabled = self.ping_jester_var.get() if hasattr(self, 'ping_jester_var') else self.config.get("ping_jester", False)
        elif merchant_name == "Rin":
            ping_id = self.rin_user_id_var.get() if hasattr(self, 'rin_user_id_var') else self.config.get("rin_user_id", "")
            ping_enabled = self.ping_rin_var.get() if hasattr(self, 'ping_rin_var') else self.config.get("ping_rin", False)
        else:
            ping_id = ""
            ping_enabled = False
        content = webhook_mentions(ping_id) if source in ("logs", "ocr", "teleporter") and ping_enabled else ""
        ps_link = str(self.config.get("private_server_link") or "").strip().replace("\n", "")
        icon_url = MACRO_FOOTER_ICON_URL
        current_utc_time = discord_timestamp()
        embed = {
            "description": f"> ## {merchant_name} has arrived!",
            "color": 11753 if merchant_name == "Mari" else (16752955 if merchant_name == "Rin" else 8595632),
            "thumbnail": {"url": merchant_thumbnails.get(merchant_name, "")},
            "timestamp": current_utc_time,
            "fields": [
                {"name": "Detection Source", "value": source.upper()}
            ],
            "footer": {
                "text": f"""EndSol Macro {current_ver}""",
                "icon_url": icon_url
            }
        }
        image = screenshot_path
        if screenshot is not None:
            try:
                from io import BytesIO
                buffer = BytesIO()
                screenshot.save(buffer, format="PNG")
                image = buffer.getvalue()
            except (OSError, ValueError):
                self.append_log(f"Could not encode the {merchant_name} screenshot")
        attachments = [("image", "merchant.png", image)] if image else []
        for webhook_url in urls:
            try:
                join_link = webhook_join_link(self.config, webhook_url, ps_link)
                alert = embed
                if join_link:
                    alert = {**embed, "description": f"{embed['description']}\n> ### [Join Server]({join_link})"}
                self._post_alert_embed(webhook_url, content, alert, f"{merchant_name} webhook ({source})", attachments)
            except requests.exceptions.RequestException as error:
                self.append_log(f"Failed to send {merchant_name} webhook: {type(error).__name__}")

    def _resolve_aura_info_for_webhook(self, aura_name):
        """Normalized aura lookup + Fandom hydration, shared by
        send_aura_webhook and the pre-send screenshot filter so both make
        decisions from the SAME data. Returns (real_key, aura_info)."""
        if not hasattr(self, "auras_data") or not self.auras_data:
            self.auras_data = self.load_auras_json()
            if hasattr(self, "_webhook_aura_map"):
                delattr(self, "_webhook_aura_map")
        if not hasattr(self, "_webhook_aura_map"):
            from .aura_lookup import build_aura_lookup
            (self._webhook_aura_map,
             self._webhook_aura_norm_map,
             self._webhook_aura_words_map) = build_aura_lookup(self.auras_data)
        from .aura_lookup import lookup_aura_key
        real_key = lookup_aura_key(
            aura_name,
            self._webhook_aura_map,
            self._webhook_aura_norm_map,
            self._webhook_aura_words_map,
        )
        aura_info = {}
        if real_key:
            aura_info = self.auras_data.get(real_key, {}) or {}
            # Legacy index data is not authoritative for native/exclusive or
            # obtainment semantics. Hydrate the individual Fandom article
            # before using it in a webhook, then keep it in memory for later
            # rolls. Never silently treat an unverified cache as verified.
            if (isinstance(aura_info, dict) and aura_info.get("_metadata_quality") not in {"verified_article_fields", "fandom_verified_reference"} and hasattr(self, "load_fandom_aura_detail")):
                try:
                    detail_cache = getattr(self, "_fandom_aura_detail_cache", {})
                    if not isinstance(detail_cache, dict):
                        detail_cache = {}
                    detail = detail_cache.get(real_key)
                    if not isinstance(detail, dict) or not detail or detail.get("error"):
                        detail = self.load_fandom_aura_detail(real_key)
                    if isinstance(detail, dict) and detail and not detail.get("error"):
                        detail_cache[real_key] = detail
                        self._fandom_aura_detail_cache = detail_cache
                        aura_info = {**aura_info, **detail}
                        self.auras_data[real_key] = aura_info
                except Exception as detail_error:
                    self.append_log(f"[Aura metadata] Could not hydrate {real_key} from Fandom: {detail_error}")
        return real_key, aura_info

    def aura_skipped_by_user_filter(self, aura_name, rarity) -> bool:
        """True when send_aura_webhook would SKIP this aura (user's webhook
        settings filter it out). Mirrors the webhook's skip decision exactly
        so the detector can avoid focusing/screenshotting auras that will
        never be announced. Logs the skip reason."""
        real_key, aura_info = self._resolve_aura_info_for_webhook(aura_name)
        data_rarity = aura_info.get("rarity") if isinstance(aura_info, dict) else None
        rarity_value = _parse_rarity_value(rarity) if rarity is not None else _parse_rarity_value(data_rarity)
        minimum_value = _parse_rarity_value(self.config.get("aura_webhook_minimum_rarity", "0"))
        if minimum_value is None:
            minimum_value = 0

        # Check if this aura has special conditions that always warrant a webhook
        from .aura_classification import classify_aura
        _classification = classify_aura(aura_name, aura_info)
        always_send = bool(_classification.get("always_webhook"))

        # Skip if below minimum rarity — UNLESS the aura is genuinely NOT
        # obtained by rolling. The Fandom refresh now writes an obtainment
        # blurb for EVERY standard roll (e.g. "Any biome (standard roll)"),
        # so the old "obtainment text exists" test wrongly bypassed the
        # user's minimum-rarity threshold for common auras such as Good
        # (1 in 5). Bypass only crafted/potion/shop/quest types.
        # Limbo auras ARE rolled (in The Limbo dimension) — they respect
        # the user's rarity threshold like every other rollable aura.
        _non_rolling_types = ("crafted", "potion_required", "shop", "quest_reward")
        _obtainment_type = str(aura_info.get("obtainment_type", "") or "").strip().lower() if isinstance(aura_info, dict) else ""
        is_non_rolling = _classification.get("type") in _non_rolling_types and _obtainment_type != "standard"
        # v1.0.4 ping policy: Transcendent / Challenged / Challenged+ bypass
        # the user's minimum-rarity threshold (announced WITHOUT a ping).
        aura_class_name = str(aura_info.get("rarity_name", "") or "").strip().lower() if isinstance(aura_info, dict) else ""
        bypass_class = aura_class_name in ("transcendent", "challenged", "challenged+")
        if rarity_value is not None and not is_non_rolling and not always_send and not bypass_class and rarity_value < minimum_value:
            self.append_log(f"[Aura Webhook] Skipped {aura_name}: rarity 1 in {rarity_value} is below configured minimum 1 in {minimum_value}.")
            return True
        if minimum_value and rarity_value is not None and rarity_value < minimum_value:
            _why = ("non-rolling obtainment" if is_non_rolling
                    else (f"special class '{aura_class_name}'" if bypass_class else "special condition"))
            self.append_log(f"[Aura Webhook] {aura_name} announced despite configured minimum 1 in {minimum_value} ({_why}).")
        return False

    def build_aura_webhook_description(self, aura_name, rarity=None, biome_message=""):
        """Build the aura embed (title, description, color).

        Single source of truth for the real send and for the Discord Webhook
        Customization preview, so the preview shows exactly what Discord
        receives.
        """
        real_key, aura_info = self._resolve_aura_info_for_webhook(aura_name)
        data_rarity = aura_info.get("rarity") if isinstance(aura_info, dict) else None
        rarity_value = _parse_rarity_value(rarity) if rarity is not None else _parse_rarity_value(data_rarity)

        from .aura_classification import classify_aura
        _classification = classify_aura(aura_name, aura_info)
        _cls_type = str(_classification.get("type") or "normal")

        force_ping_auras = str(self.config.get("force_ping_auras", "") or "").lower()
        force_ping_list = [x.strip() for x in force_ping_auras.split(",") if x.strip()]
        aura_name_norm = _normalize_aura_lookup(aura_name)
        is_force_ping = bool(force_ping_list) and any(
            aura_name_norm.startswith(x.replace("_", "").replace(" ", ""))
            or x.replace("_", "").replace(" ", "") in aura_name_norm
            for x in force_ping_list
        )

        color = 0xffffff
        if real_key and isinstance(aura_info, dict) and aura_info:
            rarity_name_field = aura_info.get("rarity_name") if isinstance(aura_info, dict) else None
            source_text, condition_text = _aura_source_condition_lines(aura_info, _cls_type)
            source_text = source_text if len(source_text) <= 350 else source_text[:347].rstrip() + "…"
            condition_text = condition_text if len(condition_text) <= 350 else condition_text[:347].rstrip() + "…"
            source_line = f"> **Source:** {source_text}" if source_text else ""
            condition_line = f"> **Condition:** 🔒 {condition_text}" if condition_text else ""

            if rarity_value is not None:
                if 99000 <= rarity_value < 1000000:
                    color = 0x3dd3e0
                elif 1000000 <= rarity_value < 10000000:
                    color = 0xff73ec
                elif 10000000 <= rarity_value < 99000000:
                    color = 0x2d30f7
                elif 99000000 <= rarity_value < 1000000000:
                    color = 0xed2f59
                else:
                    color = 0xff9447

            rarity_lines = _aura_rarity_lines(aura_info, _cls_type, rarity_value, rarity_name_field)
            _detail_parts = [*rarity_lines]
            if source_line:
                _detail_parts.append(source_line)
            if condition_line:
                _detail_parts.append(condition_line)
            description = f"> ## ✨ Aura equipped: {aura_name}\n" + "\n".join(_detail_parts)
            if biome_message:
                description += f" {biome_message}"
        else:
            if is_force_ping:
                color = 0xed2f59
            # Aura not in auras.json — not enough data to determine source
            unknown_source_line = "> **Source:** 🎲 Unknown source (aura not in the local database)"
            if biome_message:
                description = f"> ## ✨ Aura equipped: {aura_name}\n{unknown_source_line} {biome_message}"
            else:
                description = f"> ## ✨ Aura equipped: {aura_name}\n{unknown_source_line}"
        return {
            "title": "⭐ Aura Detection ⭐",
            "description": description,
            "color": color,
            "rarity_value": rarity_value,
        }

    def send_aura_webhook(self, aura_name, rarity, biome_message, screenshot_path=None):
        urls = self.get_webhook_list()
        if not urls:
            self.append_log("Webhook URL is missing/not included in the config")
            return
        icon_url = MACRO_FOOTER_ICON_URL
        ping_minimum = int(self.config.get("ping_minimum", "100000"))

        force_ping_auras = str(self.config.get("force_ping_auras", "") or "").lower()
        force_ping_list = [x.strip() for x in force_ping_auras.split(",") if x.strip()]
        aura_name_norm = _normalize_aura_lookup(aura_name)
        is_force_ping = bool(force_ping_list) and any(aura_name_norm.startswith(x.replace("_", "").replace(" ", "")) or x.replace("_", "").replace(" ", "") in aura_name_norm for x in force_ping_list)

        color = 0xffffff
        real_key, aura_info = self._resolve_aura_info_for_webhook(aura_name)

        data_rarity = aura_info.get("rarity") if isinstance(aura_info, dict) else None
        rarity_value = _parse_rarity_value(rarity) if rarity is not None else _parse_rarity_value(data_rarity)
        minimum_value = _parse_rarity_value(self.config.get("aura_webhook_minimum_rarity", "0"))
        if minimum_value is None:
            minimum_value = 0

        # Check if this aura has special conditions that always warrant a webhook
        from .aura_classification import classify_aura
        _classification = classify_aura(aura_name, aura_info)
        always_send = bool(_classification.get("always_webhook"))

        # Skip decision — shared with the pre-send screenshot filter
        # (aura_skipped_by_user_filter) so screenshots never fire for auras
        # that will not be announced. See that method for the full rules.
        if self.aura_skipped_by_user_filter(aura_name, rarity):
            return

        # Ping policy context (the skip decision itself lives in
        # aura_skipped_by_user_filter, shared with the screenshot filter):
        #   - event/limited auras are announced but NEVER pinged;
        #   - Transcendent / Challenged / Challenged+ bypass the user's
        #     minimum-rarity threshold, but are sent WITHOUT a ping;
        #   - everything else pings only at/above the configured minimum.
        aura_class_name = str(aura_info.get("rarity_name", "") or "").strip().lower() if isinstance(aura_info, dict) else ""
        aura_flags = [str(f).lower() for f in (aura_info.get("flags") or [])] if isinstance(aura_info, dict) else []
        is_event_aura = aura_class_name == "event" or bool(aura_info.get("limited")) or "limited" in aura_flags or "event" in aura_flags
        bypass_class = aura_class_name in ("transcendent", "challenged", "challenged+")

        # The embed itself comes from one function, so the customization
        # preview shows exactly what Discord receives.
        built = self.build_aura_webhook_description(aura_name, rarity, biome_message)
        description = built["description"]
        color = built["color"]
        current_utc_time = discord_timestamp()
        embed = {
            "title": "⭐ Aura Detection ⭐",
            "description": description,
            "color": color,
            "footer": {
                "text": f"""EndSol Macro {current_ver}""",
                "icon_url": icon_url
            },
            "timestamp": current_utc_time
        }

        content = ""
        should_ping = False
        if is_event_aura:
            should_ping = False  # event auras are never pinged
        elif bypass_class:
            # Transcendent / Challenged bypass the announce threshold, but
            # they are the rarest rolls in the game and still respect the
            # user's ping_minimum (e.g. Pixelation, 1 in 1,073,741,824).
            should_ping = (rarity_value is not None and rarity_value >= ping_minimum)
        elif always_send:
            should_ping = True
        elif rarity is not None and 'rarity_value' in locals() and rarity_value >= ping_minimum:
            should_ping = True
        if is_force_ping and not is_event_aura:
            should_ping = True
            
        if should_ping:
            aura_user_id = self.config.get("aura_user_id", "")
            if aura_user_id:
                content = webhook_mentions(aura_user_id)
        mentions = webhook_allowed_mentions(content)
        try:
            if screenshot_path and os.path.exists(screenshot_path):
                for webhook_url in urls:
                    embed_copy = dict(embed)
                    embed_copy["image"] = {"url": f"attachment://{os.path.basename(screenshot_path)}"}
                    with open(screenshot_path, "rb") as image_file:
                        files = {"file": (os.path.basename(screenshot_path), image_file, "image/png")}
                        data = {"payload_json": json.dumps({"content": content, "embeds": [embed_copy], "allowed_mentions": mentions})}
                        response = safe_post(webhook_url, data=data, files=files, timeout=15)
                        if response is None:
                            self.append_log(f"Delivery unconfirmed for {aura_name} screenshot")
                        elif 200 <= response.status_code < 300:
                            self.append_log(f"Aura webhook with screenshot sent for {aura_name}")
                        else:
                            self.append_log(f"Aura webhook rejected for {aura_name}: HTTP {response.status_code}")
            else:
                payload = {"content": content, "embeds": [embed], "allowed_mentions": mentions}
                for webhook_url in urls:
                    try:
                        response = safe_post(webhook_url, json=payload, timeout=10)
                        if response is None:
                            self.append_log(f"Failed to send aura webhook: no response from Discord")
                        else:
                            response.raise_for_status()
                            self.append_log(f"Aura webhook sent for {aura_name}")
                    except requests.exceptions.RequestException as e:
                        self.append_log(f"Failed to send aura webhook: {e}")
        except Exception as e:
            self.error_logging(e, "Error in send_aura_webhook")

    def send_webhook_status_async(self, status, color=None):
        """Status embed on a worker thread.

        Used on latency-sensitive paths (cycle start, offline parking) where a
        webhook must never hold up the macro: a dead line used to block Start
        for the whole retry budget of every configured URL.
        """
        def _run():
            try:
                self.send_webhook_status(status, color=color)
            except Exception:
                pass

        try:
            threading.Thread(target=_run, name="StatusWebhook", daemon=True).start()
        except Exception:
            pass

    def send_webhook_status(self, status, color=None):
        try:
            urls = self.get_webhook_list()
            if not urls:
                self.append_log("Webhook URL is missing/not included in the config")
                return
            default_color = 3066993 if "started" in status.lower() else 15158332
            embed_color = color if color is not None else default_color
            icon_url = MACRO_FOOTER_ICON_URL
            if "started" in status.lower():
                n = len(urls)
                status = f"{status} ({n} webhook{'s' if n != 1 else ''} active)"
            fields = []
            if "started" in status.lower():
                fields.append({
                    "name": "Active webhook channels:",
                    "value": self._build_active_webhook_channels_field_value(),
                    "inline": False
                })
            current_utc_time = discord_timestamp()
            embeds = [{
                "title": "== 🌟 Macro Status 🌟 ==",
                "description": f"> ## {status}",
                "color": embed_color,
                "timestamp": current_utc_time,
                "footer": {
                    "text": f"EndSol Macro {current_ver}",
                    "icon_url": icon_url
                },
                "fields": fields
            }]
            for webhook_url in urls:
                try:
                    response = safe_post(webhook_url, json={"embeds": embeds}, timeout=8)
                    if response is None:
                        self.append_log("Failed to send webhook status: no response from Discord")
                    else:
                        response.raise_for_status()
                except requests.exceptions.RequestException as e:
                    self.append_log(f"Failed to send webhook status: {e}")
        except Exception as e:
            self.error_logging(e, "Error in webhook_status")

    def send_macro_summary(self, last24h_seconds, reason_text="Macro stopped!"):
        try:
            last24h_str = self.format_seconds_to_hhmmss(min(int(last24h_seconds), 86400))
            session_str = self.format_seconds_to_hhmmss(int(self.current_session))
            urls = self.get_webhook_list()
            if not urls:
                return
            icon_url = MACRO_FOOTER_ICON_URL
            current_utc_time = discord_timestamp()
            embed = {
                "title": "== 🌟 Macro Status 🌟 ==",
                "description": f"> ## {reason_text} Here is your session summary:",
                "color": 0xff0000,
                "timestamp": current_utc_time,
                "footer": {
                    "text": f"EndSol Macro {current_ver}",
                    "icon_url": icon_url
                },
                "fields": [
                    {
                        "name": "Session Times:",
                        "value": f"- in the last 24 hours: {last24h_str}\n- in this session: {session_str}",
                        "inline": False
                    }
                ]
            }
            payload = {"embeds": [embed]}
            for webhook_url in urls:
                try:
                    safe_post(webhook_url, json=payload, timeout=5)
                except Exception:
                    pass
        except Exception as e:
            self.error_logging(e, "Error in send_macro_summary")

    def send_eden_ocr_webhook(self, discord_user_id="", screenshot_path=None):
        try:
            urls = self.get_webhook_list()
            if not urls: return
            icon_url = MACRO_FOOTER_ICON_URL
            eden_thumbnail = "https://i.postimg.cc/q7jFZVMp/eden.png"
            current_utc_time = discord_timestamp()

            content = webhook_mentions(discord_user_id)
            mentions = webhook_allowed_mentions(content)

            embed = {
                "description": f"> ## The Devourer of the Void is here...",
                "color": 0x2f3136,
                "timestamp": current_utc_time,
                "thumbnail": {"url": eden_thumbnail},
                "footer": {
                    "text": f"EndSol Macro {current_ver}",
                    "icon_url": icon_url
                }
            }

            if screenshot_path and os.path.isfile(screenshot_path):
                embed["image"] = {"url": f"attachment://{os.path.basename(screenshot_path)}"}

            for webhook_url in urls:
                try:
                    embed_copy = dict(embed)
                    if screenshot_path and os.path.isfile(screenshot_path):
                        with open(screenshot_path, "rb") as img_file:
                            files = {"file": (os.path.basename(screenshot_path), img_file, "image/png")}
                            data = {"payload_json": json.dumps({"content": content, "embeds": [embed_copy], "allowed_mentions": mentions})}
                            response = safe_post(webhook_url, data=data, files=files, timeout=15)
                    else:
                        payload = {"content": content, "embeds": [embed_copy], "allowed_mentions": mentions}
                        response = safe_post(webhook_url, json=payload, timeout=10)
                    if response is None:
                        self.append_log("Delivery unconfirmed for Eden OCR webhook")
                    else:
                        response.raise_for_status()
                        self.append_log("Eden OCR webhook sent")
                except requests.exceptions.RequestException as e:
                    self.append_log(f"Failed to send Eden OCR webhook: {e}")
        except Exception as e:
            self.error_logging(e, "Error in send_eden_ocr_webhook")
