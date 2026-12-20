"""Tests for the tempo map, meter map and key signatures a MIDI seed carries."""
# pylint: disable=missing-function-docstring

import mido
import pytest

from magenta_rapids.channels import ChannelSpecError, Meter, load_channel, load_seed

from .test_seed import midi, off, on, tempo

BAR = 384  # a 4/4 bar in file ticks (96 per beat); 1920 in Core's
M44, M34, M516, M74 = Meter(4, 4), Meter(3, 4), Meter(5, 16), Meter(7, 4)


def ts(numerator, denominator):
    return mido.MetaMessage("time_signature", numerator=numerator, denominator=denominator)


def key(name):
    return mido.MetaMessage("key_signature", key=name)


def channel(length=4, meter="4/4", bpm=96, sections=None):
    return load_channel(
        {
            "slug": "main",
            "title": "Main",
            "tempo": bpm,
            "meter": meter,
            "length": length,
            "sections": sections or {"all": {"start": "1:1", "end": "1:1", "rule": "identity"}},
        }
    )


#: 4/4 for a bar, 5/16 for two bars, then 7/4
MIXED = [(0, ts(4, 4)), (BAR, ts(5, 16)), (240, ts(7, 4))]


# --- tempo ---------------------------------------------------------------------------


def test_tempo_changes_anywhere_become_the_tempo_map():
    seed = load_seed(midi([(0, tempo(500000)), (100, tempo(600000)), (7, tempo(750000))]), channel())
    assert seed.channel.tempo_map.changes == ((0, 120.0), (500, 100.0), (535, 80.0))
    assert seed.channel.tempo == 120.0 and seed.tempo_from_midi


def test_a_first_tempo_after_the_start_leaves_the_designs_tempo_before_it():
    seed = load_seed(midi([(192, tempo(400000))]), channel(bpm=96))
    assert seed.channel.tempo_map.changes == ((0, 96.0), (960, 150.0))
    assert seed.tempo_from_midi


def test_across_tracks_the_last_tempo_at_a_tick_wins():
    seed = load_seed(midi([(0, tempo(500000))], [(0, tempo(400000))]), channel())
    assert seed.channel.tempo == 150.0


def test_tempo_bounds_hold_mid_file_and_the_error_says_where():
    with pytest.raises(
        ChannelSpecError,
        match=r"^seed\.mid: tempo .* BPM at 2:2 \(tick 2400\) must be between 1 and 1000 BPM",
    ):
        load_seed(midi([(0, tempo(500000)), (BAR + 96, tempo(1))]), channel())


# --- meter ---------------------------------------------------------------------------


def test_no_time_signature_keeps_the_designs_meter():
    seed = load_seed(midi([(0, on(60)), (96, off(60))]), channel(meter="6/8"))
    assert seed.channel.meter == Meter(6, 8) and seed.meter_from_midi is False


def test_a_time_signature_at_the_start_overrides_the_designs_meter():
    seed = load_seed(midi([(0, ts(3, 4))]), channel(meter="4/4", length=2))
    assert seed.channel.meter == M34 and seed.channel.meter_changes == ()
    assert seed.channel.loop_ticks == 2 * 1440 and seed.meter_from_midi


def test_the_designs_own_meter_in_the_file_changes_nothing():
    plain = channel()
    seed = load_seed(midi([(0, ts(4, 4))]), plain)
    assert seed.channel == plain and seed.meter_from_midi


def test_time_signatures_become_the_meter_map():
    seed = load_seed(midi(MIXED), channel(length=4))
    assert seed.channel.meter_map.changes == ((0, M44), (1920, M516), (3120, M74))
    assert seed.channel.meter == M44
    assert seed.channel.loop_ticks == 3120 + 3360


def test_a_first_time_signature_after_the_start_leaves_the_designs_meter_before_it():
    seed = load_seed(midi([(BAR, ts(3, 4))]), channel(meter="4/4"))
    assert seed.channel.meter_map.changes == ((0, M44), (1920, M34))


def test_of_two_time_signatures_at_a_tick_the_last_wins():
    seed = load_seed(midi([(0, ts(1, 4)), (0, ts(4, 4)), (BAR, ts(3, 4)), (0, ts(7, 4))]), channel())
    assert seed.channel.meter_map.changes == ((0, M44), (1920, M74))


def test_a_meter_change_off_a_barline_is_rejected_with_its_position():
    with pytest.raises(
        ChannelSpecError,
        match=r"^seed\.mid: meter change to 3/4 at 1:2:20 \(tick 500\) is not on a barline: "
        r"bar 1 is 4/4, from tick 0 to 1920$",
    ):
        load_seed(midi([(0, ts(4, 4)), (100, ts(3, 4))]), channel())


def test_a_meter_change_off_a_barline_of_a_changed_meter_is_rejected():
    # bar 2 is 5/16 (ticks 1920 to 2520); 3/4 arrives a quarter note into it
    with pytest.raises(ChannelSpecError, match=r"at 2:5 \(tick 2400\) is not on a barline: bar 2 is 5/16"):
        load_seed(midi([(0, ts(4, 4)), (BAR, ts(5, 16)), (96, ts(3, 4))]), channel())


def test_an_unsupported_denominator_is_rejected_with_its_position():
    with pytest.raises(
        ChannelSpecError,
        match=r"^seed\.mid: time signature 4/32 at 2:1 \(tick 1920\): denominator must be one of",
    ):
        load_seed(midi([(BAR, ts(4, 32))]), channel())


# --- the loop under a map ------------------------------------------------------------


def test_changes_at_or_past_the_loop_end_are_dropped():
    seed = load_seed(
        midi([(0, tempo(500000)), (BAR, tempo(400000)), (0, ts(3, 4)), (BAR, tempo(300000))]),
        channel(length=1),
    )
    assert (seed.channel.tempo_changes, seed.channel.meter_changes) == ((), ())
    assert seed.channel.loop_ticks == 1920


def test_a_note_past_the_loop_end_is_measured_in_the_files_bars():
    # two bars of 3/4 = 2880 ticks = 576 file ticks; under the design's 4/4 it would fit
    data = midi([(0, ts(3, 4)), (576, on(60)), (96, off(60))])
    with pytest.raises(
        ChannelSpecError, match=r"note 60 at 3:1 \(tick 2880\) is past the loop end \(2 bars\)"
    ):
        load_seed(data, channel(length=2))
    assert len(load_seed(midi([(0, ts(3, 4)), (575, on(60)), (96, off(60))]), channel(length=2)).events) == 1


def test_error_positions_follow_the_meter_map():
    # bar 3 (5/16) starts at tick 2520; a 16th later is 3:2
    with pytest.raises(ChannelSpecError, match=r"note 60 at 3:2 \(tick 2640\) has no note-off"):
        load_seed(midi(MIXED, [(BAR + 120 + 24, on(60))]), channel())


def test_sections_keep_their_bar_and_beat_under_the_files_meters():
    sections = {
        "b": {"start": "2:1", "end": "4:1", "rule": "identity"},
        "c": {"start": "4:2", "end": "5:1", "rule": "drop"},
    }
    seed = load_seed(midi(MIXED), channel(length=4, sections=sections))
    assert [(s.name, s.start_tick, s.end_tick) for s in seed.channel.sections] == [
        ("b", 1920, 3120), ("c", 3120 + 480, 6480),
    ]


def test_a_section_position_the_files_meters_dont_have_is_an_error():
    sections = {"b": {"start": "2:4", "end": "3:1", "rule": "identity"}}
    with pytest.raises(
        ChannelSpecError,
        match=r"^seed\.mid: the file's meters don't fit the design: sections\.b\.start: "
        r"invalid position '2:4': beat 4 > 3 beats per bar \(bar 2 is 3/4\)$",
    ):
        load_seed(midi([(BAR, ts(3, 4))]), channel(sections=sections))


# --- key signatures and the file's end -----------------------------------------------


def test_key_signatures_are_kept_with_their_ticks():
    seed = load_seed(midi([(0, key("C#m")), (50, key("Am")), (0, key("Ab"))]), channel())
    assert seed.channel.key_signatures == ((0, "C#m"), (250, "Am"), (250, "Ab"))


def test_no_key_signature_is_no_key_signature():
    assert load_seed(midi([(0, on(60)), (96, off(60))]), channel()).channel.key_signatures == ()


def test_the_seed_says_where_the_file_ends():
    assert load_seed(midi([(48, on(60)), (48, off(60))]), channel()).end_tick == 480
    data = midi([(48, on(60)), (48, off(60)), (96, mido.MetaMessage("end_of_track"))])
    assert load_seed(data, channel()).end_tick == 960
    assert load_seed(midi([]), channel()).end_tick == 0
