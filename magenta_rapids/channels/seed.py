"""A channel's starting content: a MIDI file turned into seed events.

- Each note becomes its own single-note Event (origin "seed"). Events stay distinct
  even when they start together; only an identical note at the same moment (same
  pitch, same onset) collapses into one, keeping the longer duration and the higher
  velocity.
- A tempo at the start of the file overrides the channel's YAML tempo. A tempo change
  later in the file is an error: a channel has one tempo.
- All tracks are merged; MIDI channels and program changes are ignored for now.
"""

import io
import math
from dataclasses import dataclass, replace
from typing import Dict, List, Tuple

import mido

from .model import Event
from .spec import MAX_TEMPO, MIN_TEMPO, Channel
from .time import PPQ, ChannelSpecError


@dataclass(frozen=True)
class Seed:
    """A validated seed: the channel (tempo from the MIDI if it has one) and its events."""

    channel: Channel
    events: Tuple[Event, ...]
    tempo_from_midi: bool


def _where(tick: int, channel: Channel) -> str:
    beat = PPQ * 4 // channel.meter.denominator
    per_bar = channel.meter.ticks_per_bar
    return f"{tick // per_bar + 1}:{tick % per_bar // beat + 1} (tick {tick})"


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


def load_seed(  # pylint: disable=too-many-locals,too-many-branches
    data: bytes, channel: Channel, name: str = "seed.mid"
) -> Seed:
    """Turn MIDI bytes into seed events for `channel`; raises ChannelSpecError."""
    midi = _read(data, name)

    def to_ticks(file_ticks: int) -> int:
        return round(file_ticks * PPQ / midi.ticks_per_beat)

    tempo_us = None
    starts: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}  # (channel, pitch) -> [(tick, vel)]
    notes: Dict[Tuple[int, int], Tuple[int, int]] = {}  # (pitch, onset) -> (duration, velocity)
    now = 0
    for msg in mido.merge_tracks(midi.tracks):
        now += msg.time
        if msg.type == "set_tempo":
            if tempo_us is None and now == 0:
                tempo_us = msg.tempo
            elif msg.tempo != tempo_us:
                raise ChannelSpecError(
                    f"{name}: tempo changes at {_where(to_ticks(now), channel)}; "
                    "a channel has one tempo"
                )
        elif msg.type == "note_on" and msg.velocity > 0:
            starts.setdefault((msg.channel, msg.note), []).append((now, msg.velocity))
        elif msg.type in ("note_off", "note_on"):
            pending = starts.get((msg.channel, msg.note))
            if not pending:
                raise ChannelSpecError(
                    f"{name}: note {msg.note} ends at {_where(to_ticks(now), channel)} "
                    "with no note-on"
                )
            start, velocity = pending.pop(0)
            onset = to_ticks(start)
            if onset >= channel.loop_ticks:
                raise ChannelSpecError(
                    f"{name}: note {msg.note} at {_where(onset, channel)} is past the loop end "
                    f"({channel.length_bars} bars)"
                )
            duration = max(1, to_ticks(now) - onset)
            key = (msg.note, onset)
            if key in notes:
                old_duration, old_velocity = notes[key]
                duration, velocity = max(duration, old_duration), max(velocity, old_velocity)
            notes[key] = (duration, velocity)
    for (_, pitch), pending in starts.items():
        if pending:
            raise ChannelSpecError(
                f"{name}: note {pitch} at {_where(to_ticks(pending[0][0]), channel)} "
                "has no note-off"
            )
    if len(notes) > channel.max_notes_per_pass:
        raise ChannelSpecError(
            f"{name}: {len(notes)} notes is more than the channel's "
            f"max_notes_per_pass ({channel.max_notes_per_pass})"
        )

    events = tuple(
        Event.single(onset, duration, pitch, velocity / 127, origin="seed")
        for (pitch, onset), (duration, velocity) in sorted(
            notes.items(), key=lambda item: (item[0][1], item[0][0])
        )
    )
    if tempo_us is None:
        return Seed(channel, events, tempo_from_midi=False)
    tempo = round(60_000_000 / tempo_us, 6) if tempo_us > 0 else math.inf
    if not MIN_TEMPO <= tempo <= MAX_TEMPO:
        raise ChannelSpecError(
            f"{name}: tempo {tempo:g} BPM must be between {MIN_TEMPO} and {MAX_TEMPO} BPM"
        )
    return Seed(replace(channel, tempo=tempo), events, tempo_from_midi=True)
