"""Musical time for channels: meters and bar:beat:tick positions.

Positions are integer MIDI ticks at PPQ ticks per quarter note. A beat is one
unit of the meter's denominator (an eighth note in 6/8).
"""

import re
from dataclasses import dataclass

PPQ = 480
SUPPORTED_DENOMINATORS = (1, 2, 4, 8, 16)

_POSITION = re.compile(r"^(\d+):(\d+)(?::(\d+))?$")
_METER = re.compile(r"^(\d+)/(\d+)$")


class ChannelSpecError(ValueError):
    """A channel spec (or a part of it) is invalid."""


@dataclass(frozen=True)
class Meter:
    """A time signature, e.g. 4/4 or 6/8."""

    numerator: int
    denominator: int

    @property
    def ticks_per_beat(self) -> int:
        return PPQ * 4 // self.denominator

    @property
    def ticks_per_bar(self) -> int:
        return self.numerator * self.ticks_per_beat

    def __str__(self) -> str:
        return f"{self.numerator}/{self.denominator}"


def parse_meter(text: str) -> Meter:
    """Parse "N/D" with N >= 1 and D a power of two from 1 to 16."""
    match = _METER.match(str(text).strip())
    if not match:
        raise ChannelSpecError(f"invalid meter {text!r}: expected 'N/D', e.g. '4/4'")
    numerator, denominator = int(match.group(1)), int(match.group(2))
    if numerator < 1:
        raise ChannelSpecError(f"invalid meter {text!r}: numerator must be >= 1")
    if denominator not in SUPPORTED_DENOMINATORS:
        raise ChannelSpecError(
            f"invalid meter {text!r}: denominator must be one of {SUPPORTED_DENOMINATORS}"
        )
    return Meter(numerator, denominator)


def parse_position(
    text: str, meter: Meter, length_bars: int, *, allow_end: bool = False
) -> int:
    """Convert a 1-based "bar:beat" or "bar:beat:tick" position to a tick.

    With allow_end=True, exactly "<length_bars + 1>:1" is accepted and means the
    end of the loop (length_bars * ticks_per_bar).
    """
    match = _POSITION.match(str(text).strip())
    if not match:
        raise ChannelSpecError(
            f"invalid position {text!r}: expected 'bar:beat' or 'bar:beat:tick'"
        )
    bar, beat = int(match.group(1)), int(match.group(2))
    tick = int(match.group(3) or 0)
    loop_end = length_bars * meter.ticks_per_bar
    if allow_end and bar == length_bars + 1 and beat == 1 and tick == 0:
        return loop_end
    if bar < 1 or beat < 1:
        raise ChannelSpecError(f"invalid position {text!r}: bar and beat start at 1")
    if bar > length_bars:
        raise ChannelSpecError(
            f"invalid position {text!r}: bar {bar} is past the {length_bars}-bar loop"
        )
    if beat > meter.numerator:
        raise ChannelSpecError(
            f"invalid position {text!r}: beat {beat} > {meter.numerator} beats per bar"
        )
    if tick >= meter.ticks_per_beat:
        raise ChannelSpecError(
            f"invalid position {text!r}: tick {tick} >= {meter.ticks_per_beat} ticks per beat"
        )
    return (bar - 1) * meter.ticks_per_bar + (beat - 1) * meter.ticks_per_beat + tick
