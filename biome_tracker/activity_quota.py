from dataclasses import dataclass, field
from secrets import token_hex
from threading import Event

SAMPLE_SECONDS = 5
REPORT_SECONDS = 300


@dataclass
class ActivityRun:
    destination: str
    generation: int
    opened_at: float
    run_id: str = field(default_factory=lambda: token_hex(16))
    done: Event = field(default_factory=Event)
    active_seconds: float = 0.0
    was_ready: bool = False
    last_sample: float = field(init=False)
    next_report: float = field(init=False)

    def __post_init__(self):
        self.last_sample = self.opened_at
        self.next_report = self.opened_at + REPORT_SECONDS

    def sample(self, now, ready):
        elapsed = now - self.last_sample
        if ready and self.was_ready and 0 < elapsed <= SAMPLE_SECONDS * 2:
            self.active_seconds += elapsed
        self.last_sample = now
        self.was_ready = ready
        if ready and now >= self.next_report:
            self.next_report = now + REPORT_SECONDS
            return True
        return False


def activity_payload(run, state):
    return {
        "embeds": [{
            "title": "EndSol Activity v1",
            "description": state,
            "fields": [
                {"name": "Run", "value": run.run_id},
                {"name": "Active seconds", "value": str(int(run.active_seconds))},
            ],
        }],
        "allowed_mentions": {"parse": []},
        "flags": 1 << 12,  # Discord: suppress notifications, not the message
    }
