"""Events, notes and sections of a channel's loop.

The unit in the loop is an Event: an onset (tick) plus one or more Notes, each
placed relative to the onset. A single note is an event with one note at
offset 0; a chord is several notes at offset 0; a phrase spreads its notes over
several offsets. Section membership is decided by the event's onset.
"""

import math
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any, Mapping, Optional, Tuple


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class Note:
    """A note inside an event, sounding at event.tick + offset_ticks."""

    offset_ticks: int
    duration_ticks: int
    midi: int
    velocity: float

    def is_valid(self) -> bool:
        """Integer offset (>= 0), duration (>= 1) and MIDI (0-127); finite velocity in [0, 1].

        Type-strict (bools are not numbers here), because notes go to the wire as-is.
        """
        if not all(_is_int(v) for v in (self.offset_ticks, self.duration_ticks, self.midi)):
            return False
        velocity = self.velocity
        if isinstance(velocity, bool) or not isinstance(velocity, (int, float)):
            return False
        return (
            self.offset_ticks >= 0
            and self.duration_ticks >= 1
            and 0 <= self.midi <= 127
            and math.isfinite(velocity)
            and 0.0 <= velocity <= 1.0
        )

    def to_dict(self) -> dict:
        return {
            "offset_ticks": self.offset_ticks,
            "duration_ticks": self.duration_ticks,
            "midi": self.midi,
            "velocity": self.velocity,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Note":
        return cls(
            offset_ticks=int(data.get("offset_ticks", 0)),
            duration_ticks=int(data["duration_ticks"]),
            midi=int(data["midi"]),
            velocity=float(data["velocity"]),
        )


#: (epoch, pass_no): the pass on which an event was first heard
Born = Tuple[int, int]


def _valid_born(born: Any) -> bool:
    return born is None or (
        isinstance(born, tuple) and len(born) == 2 and all(_is_int(x) for x in born)
    )


@dataclass(frozen=True)
class Event:  # pylint: disable=too-many-instance-attributes
    """One or more notes with a shared onset `tick` in [0, loop_ticks).

    Provenance (event sourcing): `id` is stable for the event's whole life, `by` is
    the contributing user (None for seed events), `born` is the pass it was first
    heard on, and `age` counts the passes it has been announced on.
    """

    tick: int
    notes: Tuple[Note, ...]
    origin: str = "loop"
    id: str = ""  # pylint: disable=invalid-name
    by: Optional[str] = None
    born: Optional[Born] = None
    age: int = 0

    @classmethod
    def single(
        cls, tick: int, duration_ticks: int, midi: int, velocity: float, origin: str = "loop"
    ) -> "Event":
        """An event holding one note at offset 0."""
        return cls(tick, (Note(0, duration_ticks, midi, velocity),), origin)

    def is_valid(self) -> bool:
        """Integer onset, a non-empty tuple of valid Notes, and a string origin."""
        return (
            _is_int(self.tick)
            and isinstance(self.origin, str)
            and isinstance(self.id, str)
            and (self.by is None or isinstance(self.by, str))
            and _valid_born(self.born)
            and _is_int(self.age)
            and self.age >= 0
            and isinstance(self.notes, tuple)
            and len(self.notes) > 0
            and all(isinstance(n, Note) and n.is_valid() for n in self.notes)
        )

    @property
    def span_ticks(self) -> int:
        """How long the event lasts from its onset to the end of its last note."""
        return max(n.offset_ticks + n.duration_ticks for n in self.notes)

    def key(self) -> Tuple[int, Tuple[Tuple[int, int, int], ...]]:
        """Identity for dedupe and ordering: onset plus the notes, ignoring order and velocity."""
        return (
            self.tick,
            tuple(sorted((n.offset_ticks, n.midi, n.duration_ticks) for n in self.notes)),
        )

    def with_(self, **changes: Any) -> "Event":
        """A copy with some fields replaced."""
        return replace(self, **changes)

    def to_dict(self) -> dict:
        return {
            "tick": self.tick,
            "origin": self.origin,
            "notes": [n.to_dict() for n in self.notes],
            "id": self.id,
            "by": self.by,
            "born": list(self.born) if self.born is not None else None,
            "age": self.age,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Event":
        born = data.get("born")
        by = data.get("by")
        return cls(
            tick=int(data["tick"]),
            notes=tuple(Note.from_dict(n) for n in data["notes"]),
            origin=str(data.get("origin", "loop")),
            id=str(data.get("id", "")),
            by=str(by) if by is not None else None,
            born=(int(born[0]), int(born[1])) if born is not None else None,
            age=int(data.get("age", 0)),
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
