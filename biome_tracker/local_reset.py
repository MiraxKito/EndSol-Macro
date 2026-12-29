from pathlib import Path
import os
import shutil
import stat

_MARKER = ".EndSolMacro.reset"
_REQUEST = b"EndSol local data reset v1\n"


def _is_reparse(info):
    return bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _root_and_marker(base):
    local = os.environ.get("LOCALAPPDATA") or str(Path.home())
    if not local or not Path(local).is_absolute():
        raise ValueError("Local app data directory is unavailable.")
    parent = Path(local).resolve(strict=True)
    root = Path(base)
    expected = parent / "EndSolMacro"
    if root.name != "EndSolMacro" or root.parent.resolve(strict=True) != parent:
        raise ValueError("Invalid EndSol local data directory.")
    return expected, parent / _MARKER


def _paths(base):
    root, marker = _root_and_marker(base)
    try:
        info = root.lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISDIR(info.st_mode) or _is_reparse(info) or root.resolve(strict=True) != root:
            raise ValueError("EndSol local data directory is not a regular folder.")
    return root, marker


def _pending(marker):
    try:
        info = marker.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or _is_reparse(info) or info.st_size != len(_REQUEST) or marker.read_bytes() != _REQUEST:
        raise ValueError("Invalid local reset request.")
    return True


def reset_pending(base):
    _, marker = _root_and_marker(base)
    return _pending(marker)


def request_reset(base):
    _, marker = _paths(base)
    if not _pending(marker):
        with marker.open("xb") as file:
            file.write(_REQUEST)
            file.flush()
            os.fsync(file.fileno())


def cancel_reset(base):
    _, marker = _paths(base)
    if _pending(marker):
        marker.unlink()


def apply_pending_reset(base, *, keep_desktop_lock=False):
    _, marker = _root_and_marker(base)
    if not _pending(marker):
        return False
    root, marker = _paths(base)

    if root.exists():
        if keep_desktop_lock:
            for entry in root.iterdir():
                if entry.name == ".desktop.lock":
                    continue
                info = entry.lstat()
                if stat.S_ISDIR(info.st_mode) and not _is_reparse(info):
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
        else:
            shutil.rmtree(root)
    root.mkdir(mode=0o700, exist_ok=True)

    from .config import _write_config
    from .defaults import get_default_config

    config = get_default_config()
    config["_calibration_source"] = "preset"
    config["_calibration_reference_rect"] = [0, 0, 1920, 1080]
    _write_config(root / "config.json", config, keep_last_good=False)
    marker.unlink()
    return True
