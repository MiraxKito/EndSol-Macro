"""Account-owned work queues. No foreground switching, keyboard hooks or OS input here."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from math import isfinite
import re
from threading import RLock
from typing import Protocol

from .account_profiles import profile_settings
from .window_rotation import Lease, Profile, Task, Window, WindowRotation


@dataclass(frozen=True)
class AccountPlan:
    uid: str
    # Seconds after completing a task. Zero means ready at the next safe hand-off.
    intervals: dict[Task, float]
    settings: dict


@dataclass
class _Context:
    plan: AccountPlan
    due: dict[Task, float]
    completed: dict[Task, int]
    visits: int = 0


@dataclass(frozen=True)
class Snapshot:
    windows: tuple[Window, ...]
    foreground: int


@dataclass(frozen=True)
class Turn:
    uid: str
    task: Task
    lease: Lease


@dataclass(frozen=True)
class ClientClick:
    x: int
    y: int


class GuardedPort(Protocol):
    def observe(self) -> Snapshot: ...

    def commit_click(self, target: Window, click: ClientClick) -> bool:
        """One client-local gesture iff it is still the exact ready foreground binding.

        Implementations must reject out-of-client points, unconfirmed bindings and
        focus changes at dispatch. A raw OS-wide mouse/keyboard sender is not a port.
        Never sleep, activate a window, or hold down input across calls.
        """
        ...


class AccountRuntime:
    """Single dispatcher for a full-mode session, with the main user fixed at construction.

    The legacy tracker/input paths do not use this object yet. Do not construct it
    alongside them for live input. A revoked worker retains ownership until it exits;
    another account must never inherit an in-flight transaction.
    """

    def __init__(self, anchor: str, plans: list[AccountPlan], *, now: float, port: GuardedPort):
        if not plans or plans[0].uid != anchor:
            raise ValueError("The first plan must be the main account")
        self._lock = RLock()
        self._port = port
        self._jobs = {}
        for plan in plans:
            if not isinstance(plan.uid, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", plan.uid):
                raise ValueError("Verified Roblox user ID required")
            if not plan.intervals or any(not isinstance(k, Task) or type(v) not in (int, float)
                    or not isfinite(v) or not 0 <= v <= 86400 for k, v in plan.intervals.items()):
                raise ValueError("Invalid task schedule")
            if plan.uid in self._jobs:
                raise ValueError("Duplicate account")
            copied = AccountPlan(plan.uid, dict(plan.intervals), profile_settings(plan.settings))
            self._jobs[plan.uid] = _Context(copied, dict.fromkeys(copied.intervals, now),
                                            dict.fromkeys(copied.intervals, 0))
        self._rotation = WindowRotation([Profile(p.uid, next(iter(p.intervals))) for p in plans], now=now)
        self._turn: Turn | None = None
        self._invalid = set()
        self._last = now
        self._clicked = False
        self._lost = False

    def _time(self, now):
        if type(now) not in (int, float) or not isfinite(now) or now < self._last:
            raise ValueError("Use a monotonic clock")
        self._last = now

    def _snapshot(self):
        try:
            snap = self._port.observe()
            if not isinstance(snap, Snapshot):
                raise ValueError("Missing or invalid window snapshot")
            self._rotation.observe(list(snap.windows))
            return snap
        except Exception:
            self._rotation.observe([])
            return Snapshot((), 0)

    def acquire(self, *, now: float) -> Turn | None:
        with self._lock:
            self._time(now)
            if self._turn is not None:
                return None
            self._snapshot()
            due = {}
            for uid, ctx in self._jobs.items():
                ready = [t for t, date in ctx.due.items() if date <= now]
                if ready and uid not in self._invalid:
                    due[uid] = min(ready, key=lambda t: (ctx.due[t], ctx.completed[t]))
            lease = self._rotation.acquire(now=now, due_tasks=due)
            if lease is not None:
                self._turn = Turn(lease.profile.account, lease.profile.task, lease)
                self._clicked = self._lost = False
            return self._turn

    def click(self, turn: Turn, click: ClientClick, *, now: float) -> bool:
        with self._lock:
            self._time(now)
            if self._turn is not turn or self._lost or turn.uid in self._invalid:
                return False
            if (not isinstance(click, ClientClick) or type(click.x) is not int or type(click.y) is not int
                    or min(click.x, click.y) < 0):
                return False
            snap = self._snapshot()
            if not self._rotation.can_input(turn.lease, foreground=snap.foreground, now=now):
                self._lost = True
                return False
            try:
                accepted = self._port.commit_click(turn.lease.window, click) is True
            except Exception:
                accepted = False
            self._lost = not accepted
            if accepted and not self._clicked:
                self._jobs[turn.uid].visits += 1
                self._clicked = True
            return accepted

    def finish(self, turn: Turn, *, completed: bool, now: float) -> bool:
        """Called only after worker exits its recoverable boundary. No fabricated success."""
        with self._lock:
            self._time(now)
            if self._turn is not turn:
                return False
            # A confirmation arriving from a replaced window cannot count as success.
            snap = self._snapshot()
            success = (completed is True and self._clicked and not self._lost
                       and turn.uid not in self._invalid and
                       self._rotation.can_input(turn.lease, foreground=snap.foreground, now=now))
            if success:
                ctx = self._jobs[turn.uid]
                ctx.completed[turn.task] += 1
                ctx.due[turn.task] = now + ctx.plan.intervals[turn.task]
            self._rotation.checkpoint(turn.lease, now=now, next_due=now)
            self._turn = None
            return success

    def park(self, uid: str):
        """Park only this account after a failed route/reconnect; never kill its neighbours."""
        with self._lock:
            if uid not in self._jobs:
                raise KeyError(uid)
            self._invalid.add(uid)
            if self._turn and self._turn.uid == uid:
                self._lost = True

    def resume_account(self, uid: str):
        with self._lock:
            if uid not in self._jobs:
                raise KeyError(uid)
            if self._turn and self._turn.uid == uid:
                raise RuntimeError("Wait for this worker to exit")
            self._invalid.discard(uid)

    def resume_foreground(self):
        with self._lock:
            self._rotation.resume()

    def state(self, uid: str) -> dict:
        with self._lock:
            ctx = self._jobs[uid]
            return {"settings": deepcopy(ctx.plan.settings), "parked": uid in self._invalid,
                    "visits": ctx.visits, "due": {k.value: v for k,v in ctx.due.items()},
                    "completed": {k.value: v for k,v in ctx.completed.items()}}
