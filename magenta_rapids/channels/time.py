"""Musical time for channels: meters, tempos and bar:beat:tick positions.

Positions are integer MIDI ticks at PPQ ticks per quarter note. A beat is one
unit of the meter's denominator (an eighth note in 6/8).

A loop may change meter and tempo as it goes:

- a MeterMap gives every bar its own meter. A meter starts on a barline of the
  meter before it, and the last one continues for as long as the loop does;
- a TempoMap gives every tick its tempo. A tempo may start at any tick, and holds
  until the next one (no ramps).

Both start at tick 0 and restart with the loop.
"""

import math
import re
from bisect import bisect_right
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Iterable, List, Optional, Tuple, Union

PPQ = 480
SUPPORTED_DENOMINATORS = (1, 2, 4, 8, 16)
#: tempo bounds (BPM): for designs and MIDI seeds alike, and for every entry of a tempo map
MIN_TEMPO = 1
MAX_TEMPO = 1000

_POSITION = re.compile(r"^(\d+):(\d+)(?::(\d+))?$")
_METER = re.compile(r"^(\d+)/(\d+)$")


class ChannelSpecError(ValueError):
    """A channel spec (or a part of it) is invalid."""


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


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


def _position_text(bar: int, beat: int, tick: int) -> str:
    return f"{bar}:{beat}:{tick}" if tick else f"{bar}:{beat}"


def _pairs(changes: Any, what: str) -> List[Tuple[Any, Any]]:
    """The (tick, value) pairs of a map, with integer ticks >= 0."""
    pairs: List[Tuple[Any, Any]] = []
    try:
        for tick, value in changes:
            pairs.append((tick, value))
    except (TypeError, ValueError):
        raise ChannelSpecError(f"a {what} map is a sequence of (tick, {what}) pairs") from None
    for tick, _ in pairs:
        if not _is_int(tick) or tick < 0:
            raise ChannelSpecError(f"a {what} map's ticks are integers >= 0, not {tick!r}")
    return pairs


def _in_order(pairs: List[Tuple[int, Any]]) -> bool:
    """Whether the ticks rise strictly: in order, and one change per tick."""
    return all(a[0] < b[0] for a, b in zip(pairs, pairs[1:]))


def _last_wins(pairs: List[Tuple[int, Any]]) -> List[Tuple[int, Any]]:
    """Order by tick; of several values at one tick, the last given wins."""
    kept: List[Tuple[int, Any]] = []
    for tick, value in sorted(pairs, key=lambda pair: pair[0]):  # sorted is stable
        if kept and kept[-1][0] == tick:
            kept[-1] = (tick, value)
        else:
            kept.append((tick, value))
    return kept


def _check_meter(meter: Any) -> None:
    if (
        not isinstance(meter, Meter)
        or not _is_int(meter.numerator)
        or meter.numerator < 1
        or meter.denominator not in SUPPORTED_DENOMINATORS
    ):
        raise ChannelSpecError(
            f"invalid meter {str(meter)!r}: expected a Meter with a numerator >= 1 and a "
            f"denominator in {SUPPORTED_DENOMINATORS}"
        )


def _barlines(pairs: List[Tuple[int, Meter]]) -> List[Tuple[int, int, Meter]]:
    """Walk meter changes (in order, one per tick, the first at tick 0): each as
    (tick, 0-based bar, meter), leaving out repeats of the meter in force.

    Every change, a repeat too, must land on a barline of the meter before it.
    """
    if not pairs or pairs[0][0] != 0:
        raise ChannelSpecError("a meter map must start at tick 0")
    for _, meter in pairs:
        _check_meter(meter)
    walked = [(0, 0, pairs[0][1])]
    for tick, meter in pairs[1:]:
        start, bar, current = walked[-1]
        bars, rest = divmod(tick - start, current.ticks_per_bar)
        if rest:
            number, bar_start = bar + bars + 1, start + bars * current.ticks_per_bar
            beat, sub = divmod(rest, current.ticks_per_beat)
            raise ChannelSpecError(
                f"meter change to {meter} at {_position_text(number, beat + 1, sub)} "
                f"(tick {tick}) is not on a barline: bar {number} is {current}, "
                f"from tick {bar_start} to {bar_start + current.ticks_per_bar}"
            )
        if meter != current:
            walked.append((tick, bar + bars, meter))
    return walked


@dataclass(frozen=True)
class MeterMap:
    """The meter of every bar: `changes` is ((tick, Meter), ...) from tick 0.

    A change lands on a barline of the meter before it, and each differs from the
    one before; build one from loose input with `from_changes`. Bars and beats are
    1-based, as in "bar:beat:tick" positions. Past the last change, its meter
    continues.
    """

    changes: Tuple[Tuple[int, Meter], ...]
    _ticks: Tuple[int, ...] = field(init=False, repr=False, compare=False)
    _bars: Tuple[int, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        pairs = _pairs(self.changes, "meter")
        if not _in_order(pairs):
            raise ChannelSpecError("a meter map's changes are in order, one per tick")
        walked = _barlines(pairs)
        if len(walked) != len(pairs):
            raise ChannelSpecError("a meter map's changes each differ from the one before")
        object.__setattr__(self, "changes", tuple(pairs))
        object.__setattr__(self, "_ticks", tuple(tick for tick, _, _ in walked))
        object.__setattr__(self, "_bars", tuple(bar for _, bar, _ in walked))

    @classmethod
    def single(cls, meter: Meter) -> "MeterMap":
        """One meter throughout."""
        return cls(((0, meter),))

    @classmethod
    def from_changes(cls, changes: Iterable[Tuple[int, Meter]]) -> "MeterMap":
        """Normalise (tick, Meter) pairs: of several at one tick the last given wins
        (as in a MIDI file), and a repeat of the meter in force is dropped.

        Raises ChannelSpecError, with its position, for a change off a barline.
        """
        walked = _barlines(_last_wins(_pairs(changes, "meter")))
        return cls(tuple((tick, meter) for tick, _, meter in walked))

    def _at(self, tick: int) -> int:
        if not _is_int(tick) or tick < 0:
            raise ChannelSpecError(f"a tick is an integer >= 0, not {tick!r}")
        return bisect_right(self._ticks, tick) - 1

    def _bar_index(self, bar: int) -> int:
        if not _is_int(bar) or bar < 1:
            raise ChannelSpecError(f"bars start at 1, not {bar!r}")
        return bisect_right(self._bars, bar - 1) - 1

    def meter_at(self, tick: int) -> Meter:
        """The meter of the bar holding `tick`."""
        return self.changes[self._at(tick)][1]

    def meter_of(self, bar: int) -> Meter:
        """The meter of a (1-based) bar."""
        return self.changes[self._bar_index(bar)][1]

    def bar_start(self, bar: int) -> int:
        """The tick at which a (1-based) bar starts."""
        index = self._bar_index(bar)
        tick, meter = self.changes[index]
        return tick + (bar - 1 - self._bars[index]) * meter.ticks_per_bar

    def bar_at(self, tick: int) -> Tuple[int, int, Meter]:
        """The bar holding `tick`: its (1-based) number, its first tick and its meter."""
        index = self._at(tick)
        start, meter = self.changes[index]
        bars = (tick - start) // meter.ticks_per_bar
        return self._bars[index] + bars + 1, start + bars * meter.ticks_per_bar, meter

    def position(self, tick: int) -> Tuple[int, int, int]:
        """A tick as (bar, beat, tick within the beat); bar and beat are 1-based."""
        bar, start, meter = self.bar_at(tick)
        beat, rest = divmod(tick - start, meter.ticks_per_beat)
        return bar, beat + 1, rest

    def tick_of(self, bar: int, beat: int, tick: int = 0) -> int:
        """The inverse of `position`. Raises ChannelSpecError for a beat or a tick the
        bar doesn't have, naming the bar's meter."""
        if not all(_is_int(v) for v in (bar, beat, tick)) or bar < 1 or beat < 1 or tick < 0:
            raise ChannelSpecError("bar and beat start at 1")
        meter = self.meter_of(bar)
        if beat > meter.numerator:
            raise ChannelSpecError(
                f"beat {beat} > {meter.numerator} beats per bar (bar {bar} is {meter})"
            )
        if tick >= meter.ticks_per_beat:
            raise ChannelSpecError(
                f"tick {tick} >= {meter.ticks_per_beat} ticks per beat (bar {bar} is {meter})"
            )
        return self.bar_start(bar) + (beat - 1) * meter.ticks_per_beat + tick

    def format(self, tick: int) -> str:
        """A tick as "bar:beat", or as "bar:beat:tick" off the beat."""
        return _position_text(*self.position(tick))

    def ticks_for(self, bars: int) -> int:
        """How many ticks the first `bars` bars last: the length of a loop."""
        if not _is_int(bars) or bars < 0:
            raise ChannelSpecError(f"a number of bars is an integer >= 0, not {bars!r}")
        return self.bar_start(bars + 1)

    def bars_covering(self, tick: int) -> int:
        """The fewest whole bars (at least 1) that last `tick` ticks or more."""
        return self.bar_at(tick - 1)[0] if tick > 0 else 1

    def before(self, tick: int) -> "MeterMap":
        """The map without the changes at `tick` or later (tick >= 1)."""
        return MeterMap(tuple(change for change in self.changes if change[0] < tick))

    def to_list(self) -> List[dict]:
        """For the wire: [{"tick", "bar" (1-based: where the meter starts), "meter"}]."""
        return [
            {"tick": tick, "bar": bar + 1, "meter": str(meter)}
            for (tick, meter), bar in zip(self.changes, self._bars)
        ]


def _check_tempo(tick: int, bpm: Any) -> float:
    if (
        isinstance(bpm, bool)
        or not isinstance(bpm, (int, float))
        or not math.isfinite(bpm)
        or not MIN_TEMPO <= bpm <= MAX_TEMPO
    ):
        raise ChannelSpecError(
            f"tempo {bpm!r} at tick {tick} must be a number between {MIN_TEMPO} and "
            f"{MAX_TEMPO} BPM"
        )
    return float(bpm)


@dataclass(frozen=True)
class TempoMap:
    """The tempo at every tick: `changes` is ((tick, BPM), ...) from tick 0.

    A tempo may start at any tick and holds until the next (piecewise constant), and
    each differs from the one before; build one from loose input with `from_changes`.
    Time is integrated in exact rational arithmetic and rounded once, so it doesn't
    drift, however many loops have passed.
    """

    changes: Tuple[Tuple[int, float], ...]
    _ticks: Tuple[int, ...] = field(init=False, repr=False, compare=False)
    _rates: Tuple[Fraction, ...] = field(init=False, repr=False, compare=False)  # ms per tick
    _starts: Tuple[Fraction, ...] = field(init=False, repr=False, compare=False)  # ms at a change

    def __post_init__(self) -> None:
        pairs = [(tick, _check_tempo(tick, bpm)) for tick, bpm in _pairs(self.changes, "tempo")]
        if not pairs or pairs[0][0] != 0:
            raise ChannelSpecError("a tempo map must start at tick 0")
        if not _in_order(pairs):
            raise ChannelSpecError("a tempo map's changes are in order, one per tick")
        if any(a[1] == b[1] for a, b in zip(pairs, pairs[1:])):
            raise ChannelSpecError("a tempo map's changes each differ from the one before")
        rates = tuple(Fraction(60000) / (Fraction(bpm) * PPQ) for _, bpm in pairs)
        starts = [Fraction(0)]
        for (before, _), (tick, _), rate in zip(pairs, pairs[1:], rates):
            starts.append(starts[-1] + (tick - before) * rate)
        object.__setattr__(self, "changes", tuple(pairs))
        object.__setattr__(self, "_ticks", tuple(tick for tick, _ in pairs))
        object.__setattr__(self, "_rates", rates)
        object.__setattr__(self, "_starts", tuple(starts))

    @classmethod
    def single(cls, bpm: float) -> "TempoMap":
        """One tempo throughout."""
        return cls(((0, bpm),))

    @classmethod
    def from_changes(cls, changes: Iterable[Tuple[int, float]]) -> "TempoMap":
        """Normalise (tick, BPM) pairs: of several at one tick the last given wins
        (as in a MIDI file), and a repeat of the tempo in force is dropped."""
        kept: List[Tuple[int, float]] = []
        for tick, bpm in _last_wins(_pairs(changes, "tempo")):
            bpm = _check_tempo(tick, bpm)
            if not kept or kept[-1][1] != bpm:
                kept.append((tick, bpm))
        return cls(tuple(kept))

    def _at(self, tick: int) -> int:
        if not _is_int(tick) or tick < 0:
            raise ChannelSpecError(f"a tick is an integer >= 0, not {tick!r}")
        return bisect_right(self._ticks, tick) - 1

    def tempo_at(self, tick: int) -> float:
        """The tempo (BPM) in force at `tick`."""
        return self.changes[self._at(tick)][1]

    def _exact_ms(self, tick: int) -> Fraction:
        index = self._at(tick)
        return self._starts[index] + (tick - self._ticks[index]) * self._rates[index]

    def ms_at(self, tick: int, loop_ticks: Optional[int] = None) -> float:
        """Milliseconds from tick 0 to `tick`.

        With `loop_ticks` the map restarts every loop: `tick` counts on through the
        passes (pass n starts at n * loop_ticks), and changes at or past the loop's
        end are never reached. The time is taken from the start of the loop and of
        the tempo in force, never by adding passes up.
        """
        if loop_ticks is None:
            return float(self._exact_ms(tick))
        if not _is_int(loop_ticks) or loop_ticks < 1:
            raise ChannelSpecError(f"a loop is an integer number of ticks >= 1, not {loop_ticks!r}")
        if not _is_int(tick):
            raise ChannelSpecError(f"a tick is an integer, not {tick!r}")
        passes, rest = divmod(tick, loop_ticks)
        return float(passes * self._exact_ms(loop_ticks) + self._exact_ms(rest))

    def before(self, tick: int) -> "TempoMap":
        """The map without the changes at `tick` or later (tick >= 1)."""
        return TempoMap(tuple(change for change in self.changes if change[0] < tick))

    def to_list(self) -> List[dict]:
        """For the wire: [{"tick", "bpm", "ms" (the time from tick 0 to the change)}]."""
        return [
            {"tick": tick, "bpm": bpm, "ms": float(start)}
            for (tick, bpm), start in zip(self.changes, self._starts)
        ]


def parse_position(
    text: str, meter: Union[Meter, MeterMap], length_bars: int, *, allow_end: bool = False
) -> int:
    """Convert a 1-based "bar:beat" or "bar:beat:tick" position to a tick.

    `meter` is the loop's one meter or its MeterMap: each bar is measured in its own
    meter. With allow_end=True, exactly "<length_bars + 1>:1" is accepted and means
    the end of the loop.
    """
    meters = meter if isinstance(meter, MeterMap) else MeterMap.single(meter)
    match = _POSITION.match(str(text).strip())
    if not match:
        raise ChannelSpecError(
            f"invalid position {text!r}: expected 'bar:beat' or 'bar:beat:tick'"
        )
    bar, beat = int(match.group(1)), int(match.group(2))
    tick = int(match.group(3) or 0)
    if allow_end and bar == length_bars + 1 and beat == 1 and tick == 0:
        return meters.ticks_for(length_bars)
    if bar < 1 or beat < 1:
        raise ChannelSpecError(f"invalid position {text!r}: bar and beat start at 1")
    if bar > length_bars:
        raise ChannelSpecError(
            f"invalid position {text!r}: bar {bar} is past the {length_bars}-bar loop"
        )
    try:
        return meters.tick_of(bar, beat, tick)
    except ChannelSpecError as exc:
        raise ChannelSpecError(f"invalid position {text!r}: {exc}") from None
