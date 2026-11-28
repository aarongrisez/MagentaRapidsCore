"""Notes and sections of a channel's loop."""

import math
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class Note:
    """A note in a channel's loop. tick is a position in [0, loop_ticks)."""

    tick: int
    duration_ticks: int
    midi: int
    velocity: float
    origin: str = "loop"

    def is_valid(self) -> bool:
        """Integer tick, duration (>= 1) and MIDI (0-127); finite velocity in [0, 1].

        Type-strict (bools are not numbers here), because notes go to the wire as-is.
        """
        if not all(_is_int(v) for v in (self.tick, self.duration_ticks, self.midi)):
            return False
        velocity = self.velocity
        if isinstance(velocity, bool) or not isinstance(velocity, (int, float)):
            return False
        return (
            0 <= self.midi <= 127
            and math.isfinite(velocity)
            and 0.0 <= velocity <= 1.0
            and self.duration_ticks >= 1
        )

    def to_dict(self) -> dict:
        return {
            "tick": self.tick,
            "duration_ticks": self.duration_ticks,
            "midi": self.midi,
            "velocity": self.velocity,
            "origin": self.origin,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Note":
        return cls(
            tick=int(data["tick"]),
            duration_ticks=int(data["duration_ticks"]),
            midi=int(data["midi"]),
            velocity=float(data["velocity"]),
            origin=str(data.get("origin", "loop")),
        )


@dataclass(frozen=True)
class Section:
    """A named, half-open interval [start_tick, end_tick) on the loop's circle.

    end_tick < start_tick wraps past the loop point; start_tick == end_tick is
    the whole loop. end_tick may equal the loop length.
    """

    name: str
    start_tick: int
    end_tick: int
    rule: str
    params: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))


def contains(section: Section, tick: int, loop_ticks: int) -> bool:
    """Whether a loop position (reduced modulo loop_ticks) lies in the section."""
    start, end = section.start_tick, section.end_tick
    tick %= loop_ticks
    if start == end:
        return True
    if start < end:
        return start <= tick < end
    return tick >= start or tick < end
