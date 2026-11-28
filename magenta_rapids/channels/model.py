"""Notes and sections of a channel's loop."""

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping


@dataclass(frozen=True)
class Note:
    """A note in a channel's loop. tick is a position in [0, loop_ticks)."""

    tick: int
    duration_ticks: int
    midi: int
    velocity: float
    origin: str = "loop"

    def is_valid(self) -> bool:
        """MIDI 0-127, velocity in [0, 1] (NaN is invalid), duration of at least 1 tick."""
        return (
            0 <= self.midi <= 127
            and 0.0 <= self.velocity <= 1.0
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
