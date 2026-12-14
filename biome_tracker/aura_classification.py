"""Describe the Fandom obtainment conditions. Delivery rules live in aura_alerts."""

from __future__ import annotations
import re
from typing import Any


def classify_aura(aura_name: str, aura_info: dict[str, Any]) -> dict[str, Any]:
    """Return a display category and its condition, never a delivery override."""
    result = {
        "type": "normal",
        "always_webhook": False,
        "condition": "",
        "biome": "",
    }

    if not isinstance(aura_info, dict):
        return result

    obtainment = str(aura_info.get("obtainment") or "").strip()
    exclusive_biome_list = aura_info.get("exclusive_biome", [])
    native_biome_list = aura_info.get("native_biome", [])

    # --- Check for biome-exclusive (only in specific biome) ---
    if isinstance(exclusive_biome_list, list) and len(exclusive_biome_list) >= 1:
        biome = exclusive_biome_list[0] if exclusive_biome_list[0] != "None" else ""
        if biome:
            if str(biome).strip().upper() == "THE LIMBO":
                result["type"] = "limbo"
                result["condition"] = "Only in The Limbo"
                result["biome"] = "THE LIMBO"
                return result
            result["type"] = "biome_exclusive"
            result["condition"] = f"Only in {biome}"
            result["biome"] = biome
            return result

    # --- Check for biome-native (boosted in specific biome) ---
    if isinstance(native_biome_list, list) and len(native_biome_list) >= 1:
        biome = native_biome_list[0] if native_biome_list[0] != "None" else ""
        if biome:
            multiplier = native_biome_list[1] if len(native_biome_list) > 1 else 1
            result["type"] = "biome_native"
            result["condition"] = f"Native to {biome} (x{multiplier})"
            result["biome"] = biome
            return result

    # --- Check for crafted/shop obtainment ---
    if obtainment:
        obtain_lower = obtainment.lower()
        if any(kw in obtain_lower for kw in ["craft", "workshop", "jake"]):
            result["type"] = "crafted"
            result["condition"] = f"Crafted: {obtainment}"
            return result
        if "potion" in obtain_lower:
            result["type"] = "potion_required"
            result["condition"] = f"Requires potion: {obtainment}"
            return result
        if any(kw in obtain_lower for kw in ["shop", "buy", "purchase", "merchant"]):
            result["type"] = "shop"
            result["condition"] = f"Shop: {obtainment}"
            return result
        if "event" in obtain_lower or "limited" in obtain_lower:
            result["type"] = "event_exclusive"
            result["condition"] = f"Event: {obtainment}"
            return result
        if "limbo" in obtain_lower:
            result["type"] = "limbo"
            result["condition"] = "Limbo exclusive"
            return result
        if "breakthrough" in obtain_lower or re.search(r"\bbt\b", obtain_lower):
            result["type"] = "breakthrough"
            result["condition"] = "Breakthrough exclusive"
            return result
        if "quest" in obtain_lower:
            result["type"] = "quest_reward"
            result["condition"] = f"Quest reward: {obtainment}"
            return result

    return result


def should_always_webhook(aura_name: str, aura_info: dict[str, Any], rarity_value: int | None = None) -> bool:
    """Kept for older callers. Obtainment alone never forces an alert."""
    return False


def get_aura_condition(aura_name: str, aura_info: dict[str, Any]) -> str:
    """Get human-readable condition for an aura."""
    classification = classify_aura(aura_name, aura_info)
    return classification["condition"]


def is_conditional_aura(aura_name: str, aura_info: dict[str, Any]) -> bool:
    """Check if an aura has special obtainment conditions."""
    classification = classify_aura(aura_name, aura_info)
    return classification["type"] != "normal"
