"""A single unusual or broken file must not stop mutation of the rest"""

import asyncio
import io
import os

import mido

from magenta_rapids.backends import LocalFileBackend
from magenta_rapids.environment import Environment
from magenta_rapids.mutators import SimpleMutator


def midi_with_note(note: int) -> io.BytesIO:
    track = mido.MidiTrack(
        [
            mido.Message("note_on", note=note, velocity=100, time=0),
            mido.Message("note_off", note=note, velocity=0, time=480),
        ]
    )
    midi = mido.MidiFile()
    midi.tracks.append(track)
    buf = io.BytesIO()
    midi.save(file=buf)
    buf.seek(0)
    return buf


def test_mutating_note_zero_does_not_raise():
    SimpleMutator().mutate(midi_with_note(0), 1)


def test_one_unreadable_file_does_not_block_the_others(tmp_path):
    env = Environment(LocalFileBackend(str(tmp_path)), SimpleMutator())
    env.initialize()
    good = env.store(midi_with_note(60))
    bad = tmp_path / "unprocessed" / "not-really-midi.mid"
    bad.write_bytes(b"definitely not a MIDI file")

    asyncio.run(env.mutate(1))

    assert (tmp_path / "processed" / os.path.basename(good)).exists()
    assert not (tmp_path / "processed" / bad.name).exists()
