"""One-tempo, one-meter channels behave exactly as they did before tempo and meter maps.

`fixtures/golden/single-tempo-v0.9.0.json` was rendered by `render()` below with Core
v0.9.0, before the maps existed. `render()` uses only the API of that release, so the
comparison is byte for byte: the channel as players see it, its hash, its loop and
clock, a seed read from MIDI, and four passes of the engine with their facts.

To render it again (only ever with a release that is known good):
    uv run python -m tests.channels.test_single_tempo_regression
"""
# pylint: disable=missing-function-docstring

import io
import json
import pathlib

import mido

from magenta_rapids.channels import (
    Event,
    load_channel,
    load_channel_file,
    load_seed,
    next_pass,
    seed_ids,
    spec_hash,
)

FIX = pathlib.Path(__file__).parent / "fixtures"
GOLDEN = FIX / "golden" / "single-tempo-v0.9.0.json"
PASSES = 4

#: the three built-in rules, in a meter whose beat isn't a quarter note
SHIFTING = {
    "slug": "shifting",
    "title": "Shifting",
    "tempo": 132.5,
    "meter": "6/8",
    "length": 8,
    "sections": {
        "all": {"start": "1:1", "end": "1:1", "rule": "shift", "params": {"max_percent": 7}},
        "front": {"start": "1:1", "end": "5:1", "rule": "identity"},
        "tail": {"start": "8:4", "end": "1:1:120", "rule": "drop"},
    },
    "limits": {"max_notes_per_pass": 30},
}


def _grid(loop_ticks: int, step: int) -> tuple:
    """A mechanical test grid (not music): one single-note event every `step` ticks."""
    return seed_ids(
        tuple(
            Event.single(tick, 90 + 30 * (i % 5), 36 + (i * 7) % 48, round(0.2 + (i % 9) / 10, 2), "seed")
            for i, tick in enumerate(range(0, loop_ticks, step))
        ),
        1,
    )


def _midi_grid() -> bytes:
    """The same kind of grid as a type 1 MIDI file at 96 ticks per beat, with one tempo."""
    midi = mido.MidiFile(ticks_per_beat=96, type=1)
    track = mido.MidiTrack()
    track.append(mido.MetaMessage("set_tempo", tempo=545455, time=0))
    for i in range(12):
        track.append(mido.Message("note_on", note=40 + (i * 5) % 40, velocity=30 + 4 * i, time=24))
        track.append(mido.Message("note_off", note=40 + (i * 5) % 40, velocity=0, time=36))
    midi.tracks.append(track)
    buf = io.BytesIO()
    midi.save(file=buf)
    return buf.getvalue()


def _run(channel, events) -> dict:
    passes = []
    for pass_no in range(PASSES):
        result = next_pass(channel, events, pass_no, seed=11)
        events = result.events
        passes.append(
            {
                "events": [e.to_dict() for e in result.events],
                "facts": [f.to_dict() for f in result.facts],
                "overflow": result.overflow,
                "invalid": result.invalid,
                "errors": result.errors,
            }
        )
    return {
        "summary": channel.summary(),
        "spec_hash": spec_hash(channel),
        "tempo": channel.tempo,
        "meter": str(channel.meter),
        "length_bars": channel.length_bars,
        "loop_ticks": channel.loop_ticks,
        "ms_per_tick": channel.ms_per_tick,
        "passes": passes,
    }


def render() -> str:
    main = load_channel_file(FIX / "main.yaml")
    shifting = load_channel(SHIFTING)
    seed = load_seed(_midi_grid(), main)
    out = {
        "main": _run(main, _grid(main.loop_ticks, 1200)),
        "shifting": _run(shifting, _grid(shifting.loop_ticks, 500)),
        "seeded": {
            "tempo_from_midi": seed.tempo_from_midi,
            **_run(seed.channel, seed_ids(seed.events, 1)),
        },
    }
    return json.dumps(out, sort_keys=True, separators=(",", ":")) + "\n"


def test_single_tempo_channels_render_byte_for_byte_as_before():
    assert render().encode("utf-8") == GOLDEN.read_bytes()


if __name__ == "__main__":
    GOLDEN.parent.mkdir(exist_ok=True)
    GOLDEN.write_text(render(), encoding="utf-8")
