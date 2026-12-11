"""Experimental foreground-task coordinator; no launching or background input.

One dispatcher owns this object. Observe only user-bound, identity-checked
windows. A runtime adapter must use the active lease to guard *every* input,
and call checkpoint only after reaching a recoverable task boundary.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from math import isfinite


MAX_ACTIVE_ACCOUNTS = 3
TARGET_RETURN_SECONDS = 15 * 60
MAX_CHECKPOINT_GRACE_SECONDS = 45


class Task(str, Enum):
    FISHING = "fishing"
    CRAFT = "craft"


@dataclass(frozen=True)
class Profile:
    account: str
    task: Task


@dataclass(frozen=True)
class Window:
    """Identity evidence supplied by caller, not a title or a bare HWND."""
    account: str
    hwnd: int
    pid: int
    started_at: float
    ready: bool


@dataclass(frozen=True)
class Lease:
    serial: int
    profile: Profile
    window: Window
    deadline: float


class WindowRotation:
    """Schedule due foreground tasks only; never generate keepalive input."""

    def __init__(self, profiles: list[Profile], *, now: float) -> None:
        profiles = tuple(profiles)
        if not 1 <= len(profiles) <= MAX_ACTIVE_ACCOUNTS:
            raise ValueError("Rotation requires one to three active profiles")
        if any(not isinstance(p.task, Task) or not p.account.strip() for p in profiles):
            raise ValueError("Each profile needs an account and a supported task")
        if len({p.account for p in profiles}) != len(profiles):
            raise ValueError("Each account can be bound only once")
        self.profiles = profiles
        self.quantum = min(360, 720 / len(profiles))
        self._clock = float("-inf")
        self._time(now)
        self._serial = 0
        self._last_turn = dict.fromkeys((p.account for p in profiles), 0)
        self._windows: dict[str, Window] = {}
        self._last_run = dict.fromkeys((p.account for p in profiles), now)
        self._next_due = self._last_run.copy()
        self._lease: Lease | None = None
        self._revoked = False
        self._paused = False

    def _time(self, now: float) -> None:
        if not isfinite(now) or now < self._clock:
            raise ValueError("Use a monotonic clock")
        self._clock = now

    def observe(self, windows: list[Window]) -> None:
        """Ambiguous, missing, changed or loading windows are ineligible."""
        accounts: dict[str, int] = {}
        handles: dict[int, int] = {}
        pids: dict[int, int] = {}
        for w in windows:
            accounts[w.account] = accounts.get(w.account, 0) + 1
            handles[w.hwnd] = handles.get(w.hwnd, 0) + 1
            pids[w.pid] = pids.get(w.pid, 0) + 1
        self._windows = {
            w.account: w for w in windows if w.ready and w.hwnd > 0 and w.pid > 0
            and isfinite(w.started_at) and w.started_at > 0
            and accounts[w.account] == handles[w.hwnd] == pids[w.pid] == 1
        }
        if self._lease and self._windows.get(self._lease.profile.account) != self._lease.window:
            self._revoked = True

    def acquire(self, *, now: float, due_tasks: dict[str, Task] | None = None) -> Lease | None:
        self._time(now)
        if self._paused or self._lease:
            return None
        if due_tasks is not None and any(not isinstance(t, Task) for t in due_tasks.values()):
            raise ValueError("Invalid due task")
        eligible = [
            p for p in self.profiles
            if p.account in self._windows and self._next_due[p.account] <= now
            and (due_tasks is None or p.account in due_tasks)
        ]
        if not eligible:
            return None
        profile = min(eligible, key=lambda p: (self._last_run[p.account], self._last_turn[p.account]))
        if due_tasks is not None:
            profile = Profile(profile.account, due_tasks[profile.account])
        self._serial += 1
        self._last_turn[profile.account] = self._serial
        self._revoked = False
        self._lease = Lease(self._serial, profile, self._windows[profile.account], now + self.quantum)
        return self._lease

    def can_input(self, lease: Lease, *, foreground: int, now: float) -> bool:
        self._time(now)
        if self._paused or self._revoked or self._lease is not lease:
            return False
        if now >= lease.deadline + MAX_CHECKPOINT_GRACE_SECONDS:
            self._revoked = True
            return False
        if foreground != lease.window.hwnd:
            self.pause()
            return False
        return True

    def pause(self) -> None:
        """Stop input immediately but retain ownership until the worker exits."""
        self._paused = True
        self._revoked = True

    def resume(self) -> None:
        if self._lease is not None:
            raise RuntimeError("Wait for the previous worker to exit")
        self._paused = False

    def checkpoint(self, lease: Lease, *, now: float, next_due: float | None = None) -> bool:
        """Release at a safe boundary if due to rotate, done, or revoked.

        For a recurring job, set next_due to its next configured start only
        after completion. For a loop such as fishing, omit it at each boundary.
        Return True when the dispatcher can select another profile.
        """
        self._time(now)
        if self._lease is not lease:
            return False
        if next_due is not None and (not isfinite(next_due) or next_due < now):
            raise ValueError("Next due time must be finite and not in the past")
        if not self._revoked and now < lease.deadline and next_due is None:
            return False
        if not self._revoked:
            self._last_run[lease.profile.account] = now
            self._next_due[lease.profile.account] = now if next_due is None else next_due
        else:
            # Give another ready task a turn after an interrupted worker exits.
            # A paused session can still retry this profile later.
            self._last_run[lease.profile.account] = now
        self._lease = None
        return True

    def delayed(self, *, now: float) -> tuple[str, ...]:
        """Diagnostic, not a guarantee or instruction to send fake input."""
        self._time(now)
        return tuple(
            p.account for p in self.profiles
            if self._next_due[p.account] <= now
            and now - max(self._last_run[p.account], self._next_due[p.account]) >= TARGET_RETURN_SECONDS
            and (self._lease is None or self._lease.profile.account != p.account or self._revoked)
        )
