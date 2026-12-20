"""Tests for MIDI seeds: each note its own event, tempo override, validation."""
# pylint: disable=missing-function-docstring

import io

import mido
import pytest

from magenta_rapids.channels import ChannelSpecError, load_channel, load_seed

FILE_PPQ = 96


def channel(tempo=96, max_notes=512, length=1):
    return load_channel(
        {
            "slug": "main",
            "title": "Main",
            "tempo": tempo,
            "meter": "4/4",
            "length": length,
            "sections": {"all": {"start": "1:1", "end": "1:1", "rule": "identity"}},
            "limits": {"max_notes_per_pass": max_notes},
        }
    )


def midi(*tracks, ppq=FILE_PPQ, type_=1) -> bytes:
    """Each track: a list of (delta_ticks, message) pairs."""
    f = mido.MidiFile(ticks_per_beat=ppq, type=type_)
    for msgs in tracks:
        t = mido.MidiTrack()
        for delta, msg in msgs:
            t.append(msg.copy(time=delta))
        f.tracks.append(t)
    buf = io.BytesIO()
    f.save(file=buf)
    return buf.getvalue()


def on(note, vel=100, ch=0):
    return mido.Message("note_on", note=note, velocity=vel, channel=ch)


def off(note, ch=0):
    return mido.Message("note_off", note=note, velocity=0, channel=ch)


def tempo(us):
    return mido.MetaMessage("set_tempo", tempo=us)


def test_each_note_is_its_own_event():
    data = midi([(0, on(60)), (0, on(64)), (0, on(67)), (96, off(60)), (0, off(64)), (0, off(67))])
    seed = load_seed(data, channel())
    assert [e.tick for e in seed.events] == [0, 0, 0]
    assert sorted(e.notes[0].midi for e in seed.events) == [60, 64, 67]
    assert all(len(e.notes) == 1 and e.notes[0].duration_ticks == 480 for e in seed.events)
    assert all(e.origin == "seed" for e in seed.events)


def test_ticks_rescaled_to_480():
    seed = load_seed(midi([(48, on(60)), (48, off(60))]), channel())
    assert seed.events[0].tick == 240 and seed.events[0].notes[0].duration_ticks == 240


def test_identical_notes_collapse_keeping_longest_and_loudest():
    data = midi(
        [(0, on(60, vel=64)), (96, off(60))],
        [(0, on(60, vel=100)), (192, off(60))],
    )
    [event] = load_seed(data, channel()).events
    assert event.notes[0].duration_ticks == 960
    assert event.notes[0].velocity == pytest.approx(100 / 127)


def test_same_onset_different_pitch_stay_distinct():
    seed = load_seed(midi([(0, on(60)), (0, on(61)), (96, off(60)), (0, off(61))]), channel())
    assert len(seed.events) == 2


def test_velocity_zero_note_on_ends_note():
    seed = load_seed(midi([(0, on(60)), (96, on(60, vel=0))]), channel())
    assert seed.events[0].notes[0].duration_ticks == 480


def test_tempo_at_start_overrides_yaml():
    seed = load_seed(midi([(0, tempo(500000)), (0, on(60)), (96, off(60))]), channel(tempo=96))
    assert seed.channel.tempo == 120.0 and seed.tempo_from_midi
    seed = load_seed(midi([(0, tempo(400000))]), channel(tempo=96))
    assert seed.channel.tempo == 150.0


def test_absurd_midi_tempo_rejected():
    # 1 microsecond per beat = 60,000,000 BPM
    with pytest.raises(ChannelSpecError, match=r"^seed\.mid: tempo .*between 1 and 1000"):
        load_seed(midi([(0, tempo(1))]), channel())


def test_of_two_tempos_at_the_start_the_last_wins():
    seed = load_seed(midi([(0, tempo(500000)), (0, tempo(400000))]), channel())
    assert seed.channel.tempo == 150.0 and seed.channel.tempo_changes == ()


def test_no_tempo_keeps_yaml():
    seed = load_seed(midi([(0, on(60)), (96, off(60))]), channel(tempo=96))
    assert seed.channel.tempo == 96 and seed.tempo_from_midi is False


def test_tempo_change_mid_file_is_kept():
    # 192 file ticks at 96 per beat = 2 beats = tick 960
    seed = load_seed(midi([(0, tempo(500000)), (192, tempo(400000))]), channel())
    assert seed.channel.tempo == 120.0
    assert seed.channel.tempo_map.changes == ((0, 120.0), (960, 150.0))
    seed = load_seed(midi([(0, tempo(500000)), (192, tempo(500000))]), channel())
    assert seed.channel.tempo == 120.0 and seed.channel.tempo_changes == ()  # a repeat


def test_note_past_loop_end_is_error():
    # 1 bar of 4/4 = 4 beats = 384 file ticks; the note starts on bar 2
    with pytest.raises(ChannelSpecError, match="past the loop end"):
        load_seed(midi([(384, on(60)), (96, off(60))]), channel(length=1))


def test_unpaired_note_is_error():
    with pytest.raises(ChannelSpecError, match="no note-off"):
        load_seed(midi([(0, on(60))]), channel())
    with pytest.raises(ChannelSpecError, match="no note-on"):
        load_seed(midi([(0, off(60))]), channel())


def test_too_many_notes_is_error():
    data = midi([(0, on(60)), (0, on(62)), (0, on(64)), (96, off(60)), (0, off(62)), (0, off(64))])
    with pytest.raises(ChannelSpecError, match="max_notes_per_pass"):
        load_seed(data, channel(max_notes=2))


def test_empty_midi_is_valid():
    assert load_seed(midi([]), channel()).events == ()


def test_garbage_bytes_is_error():
    with pytest.raises(ChannelSpecError, match=r"^seed\.mid: not a readable MIDI file"):
        load_seed(b"not midi", channel())


def test_type_2_rejected():
    with pytest.raises(ChannelSpecError, match="type 2"):
        load_seed(midi([], [], type_=2), channel())


def test_events_sorted_by_tick_then_pitch():
    data = midi([(96, on(64)), (0, on(60)), (96, off(64)), (0, off(60)), (0, on(62)), (96, off(62))])
    seed = load_seed(data, channel())
    assert [(e.tick, e.notes[0].midi) for e in seed.events] == [(480, 60), (480, 64), (960, 62)]
