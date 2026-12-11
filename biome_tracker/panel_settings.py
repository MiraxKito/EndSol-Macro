"""Merge edits from a settings view without reverting changes made elsewhere."""
from threading import RLock


commit_lock = RLock()
_missing = object()


def merge_view_edit(current, before, edited):
    if not isinstance(edited, dict) or not isinstance(before, dict):
        return edited
    merged = dict(current) if isinstance(current, dict) else {}
    for key in before.keys() - edited.keys():
        merged.pop(key, None)
    for key, value in edited.items():
        previous = before.get(key, _missing)
        if previous != value:
            merged[key] = merge_view_edit(merged.get(key), {} if previous is _missing else previous, value)
    return merged
