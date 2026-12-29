"""Build the same panel and tracker for Linux, without local settings or development files."""
import argparse
import ast
import gzip
import hashlib
import io
import json
import math
import os
import re
import tarfile
import tempfile
from pathlib import Path

if __package__:
    from .panel import FRONTEND
else:
    from panel import FRONTEND

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "EndSol-Macro-Linux"
CATALOGS = ("auras", "biomes", "gauntlets", "items", "achievements", "npcs")
ROUTES = ("eden", "fishing", "jake_workshop", "memory_match", "obby", "potion_station", "quest_board")
LINUX = ("api.py", "desktop.py", "inputs.py", "ocr.py", "panel.py", "reconnect.py",
         "recorder.py", "session.py", "x11.py", "requirements.txt")
SHARED = """
__init__ account_profiles activity_quota app_restart aura_alerts aura_classification aura_lookup base_support biome_icons biome_selector book_catalog
calibration_detection calibration_preview captain_sale config coordinates core custom_path_manager daily_quests defaults
diagnostics field_input fish_label fishing fishing_controls item_labels jake_catalog jake_craft legacy_tracker local_reset merchant merchant_cache_hint
mixin_actions mixin_config mixin_detection mixin_extras mixin_lifecycle mixin_memory_match
mixin_quest_board mixin_recorder mixin_remote mixin_webhook multi_instance npc_dialogue open_profiles panel_settings
profile_activity profile_binding profile_events profile_games profile_recovery profile_runtime profile_screenshots profile_tasks profile_urgent profile_world
reconnect_launcher rejoin_camera rejoin_schedule roblox_graphics sol_book_data spot_fishing windows_process
""".split()
ICONS = (
    "aurora", "blazing sun", "blood rain", "corruption", "cyberspace", "dreamspace", "eggland",
    "glitched", "graveyard", "heaven", "hell", "incinerator", "lost forest", "normal", "null",
    "pumpkin moon", "radiant forest", "rainy", "sand storm", "singularity", "snowy", "starfall",
    "the citadel of orders", "the hyperspace realm", "the null's existence", "windy",
)


def regular(path):
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f"Missing, linked or unexpected source: {path.name}")
    return path.read_bytes()


def manifest(frontend):
    frontend = Path(frontend).absolute()
    files = {"main.py": ROOT / "main.py", "LICENSE.txt": ROOT / "LICENSE.txt",
             "endsol": ROOT / "ports/linux/endsol", "README.md": ROOT / "ports/linux/README.md"}
    for names, pattern in ((LINUX, "ports/linux/{}"), (SHARED, "biome_tracker/{}.py"),
                           (ROUTES, "paths/{}.json"), (CATALOGS, "biome_tracker/{}_fandom.json"),
                           (ICONS, "assets/biome_icons/{}.png")):
        for name in names:
            relative = pattern.format(name)
            files[relative] = ROOT / relative

    if frontend.name == "dist-ports":
        raise ValueError("Use the desktop frontend, not the mobile bundle.")
    index = regular(frontend / "index.html").decode()
    referenced = re.findall(r'(?:src|href)="\./([^"]+)"', index)
    if not any(p.endswith(".js") for p in referenced) or not any(p.endswith(".css") for p in referenced):
        raise ValueError("Build the React desktop panel before packaging.")
    for path in sorted(frontend.rglob("*")):
        if path.is_dir() and not path.is_symlink():
            continue
        name = path.relative_to(frontend).as_posix()
        if not FRONTEND.fullmatch(name):
            raise ValueError(f"Unexpected frontend output: {name}")
        if name.endswith((".css", ".js")) and name not in referenced:
            raise ValueError(f"Remove stale frontend output: {name}")
        if name.endswith(".js") and not re.search(rb"desktop.{0,25}linux", regular(path)):
            raise ValueError("This panel lacks Linux desktop controls. Rebuild the desktop frontend.")
        files["frontend/dist/" + name] = path
    if any("frontend/dist/" + name not in files for name in referenced):
        raise ValueError("A bundled frontend resource is missing.")
    return files


def route_safe(data):
    events = data.get("events")
    meta = data.get("meta", {})
    if not (isinstance(events, list) and events and isinstance(meta, dict)):
        return False
    if set(data) - {"meta", "events", "screen", "created"} or set(meta) - {
            "client_rect", "recorded_nonvip", "speed_multiplier", "feature", "label", "created"}:
        return False
    if (("feature" in meta and meta["feature"] not in ROUTES) or ("label" in meta and meta["label"] != "board_path")
            or ("created" in meta and not re.fullmatch(r"[0-9T:Z+.-]{10,40}", str(meta["created"])))):
        return False
    screen = data.get("screen", {})
    rect = meta.get("client_rect", [])
    if not isinstance(screen, dict) or set(screen) - {"w", "h"} or not isinstance(rect, list):
        return False

    def number(x):
        return type(x) in (int, float) and abs(x) < 10**12 and math.isfinite(x)

    if not all(number(v) for v in [*rect, *screen.values(), data.get("created", 0), meta.get("speed_multiplier", 1)]):
        return False
    if not isinstance(meta.get("recorded_nonvip", False), bool):
        return False
    for event in events:
        if not isinstance(event, dict) or set(event) - {"t", "type", "x", "y", "button", "key", "delta"}:
            return False
        if not number(event.get("t")) or any(not number(event[k]) for k in ("x", "y", "delta") if k in event):
            return False
        if event.get("type") not in {"key_up", "key_down", "mouse_move", "mouse_up", "mouse_down", "mouse_wheel"}:
            return False
        if event.get("key") not in (None, "", "w", "a", "s", "d", "f", "e", "q", "z", "space", "shift"):
            return False
        if event.get("button") not in (None, "", "left", "right", "middle"):
            return False
    return True


def release_bytes(name, path):
    data = regular(path)
    if name.endswith((".py", ".md", ".txt")) or name == "endsol":
        data = data.replace(b"\r\n", b"\n")
    if re.search(rb"https://(?:canary\.|ptb\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d{15,}/[a-zA-Z0-9._-]{30,}", data):
        raise ValueError(f"Remove the Discord webhook before packaging: {name}")
    if name.endswith(".py"):
        tree = ast.parse(data.decode("utf-8-sig"), filename=name)
        if name.startswith("biome_tracker/") or name == "ports/linux/desktop.py":
            # Imports at module scope must resolve before the tracker can start.
            # Lazy Windows-only imports live inside functions and stay optional.
            imports = ast.walk(tree) if name == "ports/linux/desktop.py" else tree.body
            for stmt in imports:
                if isinstance(stmt, ast.ImportFrom):
                    prefix = stmt.module or ""
                    if stmt.level == 1:
                        names = [prefix.split(".")[0]] if prefix else [a.name for a in stmt.names]
                    elif not stmt.level and prefix == "biome_tracker":
                        names = [a.name for a in stmt.names]
                    elif not stmt.level and prefix.startswith("biome_tracker."):
                        names = [prefix.split(".")[1]]
                    else:
                        continue
                elif isinstance(stmt, ast.Import):
                    names = [a.name.split(".")[1] for a in stmt.names if a.name.startswith("biome_tracker.")]
                else:
                    continue
                for dep in names:
                    if dep not in SHARED and (ROOT / "biome_tracker" / (dep + ".py")).is_file():
                        raise ValueError(f"{name} imports {dep}, which is missing from the Linux manifest.")
    if name.endswith(".json"):
        obj = json.loads(data)
        if not isinstance(obj, dict) or not obj:
            raise ValueError(f"Empty catalog or route: {name}")
        if name.startswith("paths/") and not route_safe(obj):
            raise ValueError(f"Unexpected route format: {name}")
    return data


def build(frontend, output):
    files = manifest(frontend)
    output = Path(output).absolute()
    if output.suffixes[-2:] != [".tar", ".gz"] or output.resolve() != output:
        raise ValueError("Choose a regular .tar.gz output path.")
    output.parent.mkdir(parents=True, exist_ok=True)
    checksum = output.with_name(output.name + ".sha256")
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        target = Path(temp) / output.name
        with target.open("wb") as stream, gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as zipped:
            with tarfile.open(fileobj=zipped, mode="w") as archive:
                for name, path in sorted(files.items()):
                    data = release_bytes(name, path)
                    entry = tarfile.TarInfo(f"{PREFIX}/{name}")
                    entry.size = len(data)
                    entry.mode = 0o755 if name == "endsol" else 0o644
                    archive.addfile(entry, io.BytesIO(data))
        with tarfile.open(target) as archive:
            if archive.getnames() != [f"{PREFIX}/{name}" for name in sorted(files)]:
                raise RuntimeError("The package manifest changed during the build.")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        note = Path(temp) / checksum.name
        note.write_bytes(f"{digest}  {output.name}\n".encode())
        os.replace(target, output)
        os.replace(note, checksum)
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend", type=Path, default=ROOT / "frontend/dist")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/ports/EndSol-Macro-Linux.tar.gz")
    args = parser.parse_args()
    print(build(args.frontend, args.output), args.output)
