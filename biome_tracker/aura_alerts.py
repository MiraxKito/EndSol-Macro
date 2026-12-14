"""Aura filters shared by the main window and the instance monitor."""

from dataclasses import dataclass
import json
import re
import unicodedata

from .aura_lookup import normalize_aura_name

_EQUIPPED = re.compile(r'"state"\s*:\s*"Equipped\s+\\"(.+?)\\"')


def equipped_aura(line):
    if "ExpChat" in line or "mountClientApp" in line or "Equipped" not in line:
        return None
    match = _EQUIPPED.search(line)
    if not match:
        return None
    name = match[1].strip()
    if "\\" in name:
        try:
            name = json.loads(f'"{name}"')
        except ValueError:
            pass
    return name or None


def _name(value):
    text = unicodedata.normalize("NFKC", str(value or "")).strip().casefold()
    # ★, ★★ and ★★★ are three different auras.
    return normalize_aura_name(text) or text


def listed(names, *aliases):
    if not names:
        return False
    targets = {_name(alias) for alias in aliases if alias}
    targets.discard("")
    return bool(targets) and any(
        _name(part) in targets for part in str(names).split(",") if part.strip()
    )


def rarity_number(value, default=None):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:[ ,][0-9]{3})+)", text) or len(text) > 32:
        return default
    return int(text.replace(",", "").replace(" ", ""))


def roll_rarity(info, biome):
    base = rarity_number(info.get("rarity"))
    native = info.get("native_biome")
    if base and isinstance(native, (list, tuple)) and native:
        name = str(native[0] or "").strip().upper()
        if name not in ("", "NONE") and str(biome or "").upper() in name.split(" OR "):
            native_rarity = rarity_number(info.get("native_rarity"))
            if native_rarity:
                return native_rarity
            multiplier = rarity_number(native[1]) if len(native) > 1 else None
            if multiplier and multiplier > 1:
                return max(1, round(base / multiplier))
    return base


@dataclass(frozen=True)
class Alert:
    report: bool
    ping: bool


def aura_alert(config, name, key, info, rarity, *, secondary=False):
    aliases = (name, key, info.get("name"), info.get("_fandom_title"))
    if not config.get("enable_aura_detection", False) or listed(config.get("no_report_auras"), *aliases):
        return Alert(False, False)
    value = rarity_number(rarity, rarity_number(info.get("rarity")))
    silent = listed(config.get("no_ping_auras"), *aliases)
    forced = listed(config.get("force_ping_auras"), *aliases) or _name(key or name) == "tomorrow"
    ping_min = rarity_number(config.get("ping_minimum"), 100000)
    ping = not silent and (forced or (value is not None and value >= ping_min))
    if secondary:
        minimum = rarity_number(config.get("multi_instance_aura_min_rarity"), 100000)
    else:
        minimum = rarity_number(config.get("aura_webhook_minimum_rarity"), 0)
    # An unranked craft has no odds to compare to the main roll threshold.
    report = not minimum or (value >= minimum if value is not None else not secondary)
    if forced and ping and str(config.get("aura_user_id") or "").strip():
        report = True
    return Alert(report, report and ping)
