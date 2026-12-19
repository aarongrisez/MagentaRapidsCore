"""A channel's starting content: a MIDI file turned into seed events.

- Each note becomes its own single-note Event (origin "seed"). Events stay distinct
  even when they start together; only an identical note at the same moment (same
  pitch, same onset) collapses into one, keeping the longer duration and the higher
  velocity.
- The file's tempos and time signatures become the channel's tempo map and meter
  map, and override the design's `tempo` and `meter`. Of several at one tick the
  last in the file wins, as in any MIDI player; a repeat changes nothing. A tempo may
  change at any tick; a time signature must land on a barline of the one before it.
  Where the file's first tempo (or time signature) comes after tick 0, the design's
  holds until then. A file with no tempo (or no time signature) leaves the design's.
- The loop keeps the design's number of bars, now of the file's sizes, and the
  design's sections keep their bar:beat:tick.
- Key signatures are kept, with their ticks, on the channel. They mean nothing to
  the engine.
- All tracks are merged; MIDI channels, controllers, program changes and pitch bend
  are ignored for now.
"""

import io
import math
from dataclasses import dataclass, replace
from typing import Dict, List, Tuple

import mido

from .model import Event
from .spec import Channel
from .time import (
    MAX_TEMPO,
    MIN_TEMPO,
    PPQ,
    SUPPORTED_DENOMINATORS,
    ChannelSpecError,
    Meter,
    MeterMap,
    TempoMap,
)


@dataclass(frozen=True)
class Seed:
    """A validated seed: the channel as the file times it, and its events.

    `tempo_from_midi` and `meter_from_midi` say whether the file carried any tempo
    or any time signature. `end_tick` is where the file ends (its last message,
    usually end_of_track), which may be later than its last note.
    """

    channel: Channel
    events: Tuple[Event, ...]
    tempo_from_midi: bool
    meter_from_midi: bool = False
    end_tick: int = 0


def _where(tick: int, meters: MeterMap) -> str:
    bar, beat, _ = meters.position(tick)
    return f"{bar}:{beat} (tick {tick})"


def _read(data: bytes, name: str) -> mido.MidiFile:
    try:
        midi = mido.MidiFile(file=io.BytesIO(data))
    except Exception as exc:  # mido raises many types (OSError, EOFError, ValueError, ...)
        raise ChannelSpecError(f"{name}: not a readable MIDI file ({exc})") from None
    if midi.type == 2:
        raise ChannelSpecError(f"{name}: MIDI type 2 (independent tracks) isn't supported")
    if midi.ticks_per_beat <= 0:
        raise ChannelSpecError(f"{name}: SMPTE timing isn't supported; use ticks per beat")
    return midi


def _meter_map(signatures: Dict[int, Tuple[int, int]], channel: Channel) -> MeterMap:
    """The file's time signatures (one per tick: the last given) as a meter map."""
    changes: List[Tuple[int, Meter]] = [] if 0 in signatures else [(0, channel.meter)]
    for tick, (numerator, denominator) in signatures.items():
        reason = None
        if numerator < 1:
            reason = "numerator must be >= 1"
        elif denominator not in SUPPORTED_DENOMINATORS:
            reason = f"denominator must be one of {SUPPORTED_DENOMINATORS}"
        if reason:
            before = MeterMap.from_changes(changes) if changes else MeterMap.single(channel.meter)
            raise ChannelSpecError(
                f"time signature {numerator}/{denominator} at {_where(tick, before)}: {reason}"
            )
        changes.append((tick, Meter(numerator, denominator)))
    return MeterMap.from_changes(changes)


def _tempo_map(tempos: Dict[int, int], channel: Channel, meters: MeterMap) -> TempoMap:
    """The file's tempos (microseconds per beat, one per tick: the last given) as a tempo map."""
    changes: List[Tuple[int, float]] = [] if 0 in tempos else [(0, channel.tempo)]
    for tick, microseconds in tempos.items():
        bpm = round(60_000_000 / microseconds, 6) if microseconds > 0 else math.inf
        if not MIN_TEMPO <= bpm <= MAX_TEMPO:
            raise ChannelSpecError(
                f"tempo {bpm:g} BPM at {_where(tick, meters)} must be between "
                f"{MIN_TEMPO} and {MAX_TEMPO} BPM"
            )
        changes.append((tick, bpm))
    return TempoMap.from_changes(changes)


def _timed(messages: List[Tuple[int, mido.Message]], channel: Channel, name: str) -> Channel:
    """The channel under the file's tempos, time signatures and key signatures."""
    tempos: Dict[int, int] = {}
    signatures: Dict[int, Tuple[int, int]] = {}
    keys: List[Tuple[int, str]] = []
    for tick, msg in messages:  # in file order, so a later one at a tick replaces the earlier
        if msg.type == "set_tempo":
            tempos[tick] = msg.tempo
        elif msg.type == "time_signature":
            signatures[tick] = (msg.numerator, msg.denominator)
        elif msg.type == "key_signature":
            keys.append((tick, str(msg.key)))
    meters = tempo_map = None
    try:
        if signatures:
            meters = _meter_map(signatures, channel)
        if tempos:
            tempo_map = _tempo_map(tempos, channel, meters or channel.meter_map)
    except ChannelSpecError as exc:
        raise ChannelSpecError(f"{name}: {exc}") from None
    try:
        channel = channel.with_maps(tempo_map=tempo_map, meter_map=meters)
    except ChannelSpecError as exc:
        raise ChannelSpecError(f"{name}: the file's meters don't fit the design: {exc}") from None
    return replace(channel, key_signatures=tuple(keys)) if keys else channel


def load_seed(  # pylint: disable=too-many-locals
    data: bytes, channel: Channel, name: str = "seed.mid"
) -> Seed:
    """Turn MIDI bytes into seed events for `channel`; raises ChannelSpecError.

    The returned seed's channel is `channel` under the file's tempo map and meter map
    (see the module docstring).
    """
    midi = _read(data, name)

    def to_ticks(file_ticks: int) -> int:
        return round(file_ticks * PPQ / midi.ticks_per_beat)

    now = 0
    messages: List[Tuple[int, mido.Message]] = []
    for msg in mido.merge_tracks(midi.tracks):
        now += msg.time
        messages.append((to_ticks(now), msg))
    timed = _timed(messages, channel, name)
    meters = timed.meter_map

    starts: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}  # (channel, pitch) -> [(tick, vel)]
    notes: Dict[Tuple[int, int], Tuple[int, int]] = {}  # (pitch, onset) -> (duration, velocity)
    for tick, msg in messages:
        if msg.type == "note_on" and msg.velocity > 0:
            starts.setdefault((msg.channel, msg.note), []).append((tick, msg.velocity))
        elif msg.type in ("note_off", "note_on"):
            pending = starts.get((msg.channel, msg.note))
            if not pending:
                raise ChannelSpecError(
                    f"{name}: note {msg.note} ends at {_where(tick, meters)} with no note-on"
                )
            onset, velocity = pending.pop(0)
            if onset >= timed.loop_ticks:
                raise ChannelSpecError(
                    f"{name}: note {msg.note} at {_where(onset, meters)} is past the loop end "
                    f"({timed.length_bars} bars)"
                )
            duration = max(1, tick - onset)
            key = (msg.note, onset)
            if key in notes:
                old_duration, old_velocity = notes[key]
                duration, velocity = max(duration, old_duration), max(velocity, old_velocity)
            notes[key] = (duration, velocity)
    for (_, pitch), pending in starts.items():
        if pending:
            raise ChannelSpecError(
                f"{name}: note {pitch} at {_where(pending[0][0], meters)} has no note-off"
            )
    if len(notes) > timed.max_notes_per_pass:
        raise ChannelSpecError(
            f"{name}: {len(notes)} notes is more than the channel's "
            f"max_notes_per_pass ({timed.max_notes_per_pass})"
        )

    events = tuple(
        Event.single(onset, duration, pitch, velocity / 127, origin="seed")
        for (pitch, onset), (duration, velocity) in sorted(
            notes.items(), key=lambda item: (item[0][1], item[0][0])
        )
    )
    return Seed(
        timed,
        events,
        tempo_from_midi="set_tempo" in {msg.type for _, msg in messages},
        meter_from_midi="time_signature" in {msg.type for _, msg in messages},
        end_tick=messages[-1][0] if messages else 0,
    )
