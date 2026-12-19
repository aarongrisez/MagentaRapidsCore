"""Tests for a channel whose tempo and meter change: its loop, its clock, what players get."""
# pylint: disable=missing-function-docstring

from dataclasses import replace

import pytest

from magenta_rapids.channels import (
    ChannelSpecError,
    Event,
    MeterMap,
    TempoMap,
    load_channel,
    next_pass,
    parse_meter,
    sections_at,
    spec_hash,
)

M44, M34, M516, M74 = (parse_meter(m) for m in ("4/4", "3/4", "5/16", "7/4"))

BASE = {
    "slug": "main",
    "title": "Main",
    "tempo": 120,
    "meter": "4/4",
    "length": 6,
    "sections": {"all": {"start": "1:1", "end": "1:1", "rule": "identity"}},
}
#: bar 1 is 4/4, bars 2-3 are 5/16, bars 4-6 are 7/4
METERS = MeterMap.from_changes([(0, M44), (1920, M516), (3120, M74)])
TEMPOS = TempoMap.from_changes([(0, 120), (1000, 90), (1017, 60)])
LOOP = 3120 + 3 * 3360


def plain(**overrides):
    return load_channel({**BASE, **overrides})


def mapped(**overrides):
    return plain(**overrides).with_maps(tempo_map=TEMPOS, meter_map=METERS)


# --- a channel with one tempo and one meter is as it was ------------------------------


def test_one_tempo_one_meter_channel_has_one_entry_maps():
    ch = plain()
    assert ch.tempo_map == TempoMap.single(120) and ch.meter_map == MeterMap.single(M44)
    assert (ch.tempo_changes, ch.meter_changes, ch.key_signatures) == ((), (), ())
    assert ch.loop_ticks == 6 * 1920
    assert ch.ms_per_tick == 60000.0 / (120.0 * 480)
    assert ch.loop_ms == pytest.approx(6 * 2000.0)
    assert ch.ms_at(480) == 500.0


def test_one_tempo_one_meter_summary_has_no_map_keys():
    assert set(plain().summary()) == {
        "slug", "title", "tempo", "meter", "length_ticks", "ppq", "sections",
    }


# --- maps ----------------------------------------------------------------------------


def test_tempo_and_meter_are_the_values_at_tick_zero():
    ch = mapped()
    assert (ch.tempo, ch.meter) == (120.0, M44)
    assert ch.tempo_changes == ((1000, 90.0), (1017, 60.0))
    assert ch.meter_changes == ((1920, M516), (3120, M74))
    assert (ch.tempo_map, ch.meter_map) == (TEMPOS, METERS)


def test_loop_is_the_sum_of_its_bars():
    assert mapped().loop_ticks == LOOP
    assert mapped(length=3).loop_ticks == 3120


def test_the_last_meter_continues_to_the_end_of_the_loop():
    assert mapped(length=10).loop_ticks == 3120 + 7 * 3360


def test_ms_integrates_the_tempo_map_and_restarts_each_loop():
    ch = mapped()
    assert ch.ms_at(480) == 500.0
    assert ch.ms_at(2017) == TEMPOS.ms_at(2017)
    assert ch.loop_ms == TEMPOS.ms_at(LOOP)
    assert ch.ms_at(LOOP + 480) == pytest.approx(ch.loop_ms + 500.0)  # 120 BPM again
    assert ch.ms_at(5 * LOOP + 2017) == TEMPOS.ms_at(5 * LOOP + 2017, LOOP)


def test_ms_per_tick_is_refused_when_the_tempo_changes():
    with pytest.raises(ValueError, match="3 tempos.*ms_at"):
        _ = mapped().ms_per_tick


def test_sections_and_passes_wrap_at_the_new_loop():
    ch = mapped(sections={"tail": {"start": "6:1", "end": "1:2", "rule": "identity"}})
    tail_start = 3120 + 2 * 3360
    assert [s.name for s in sections_at(ch, tail_start)] == ["tail"]
    assert [s.name for s in sections_at(ch, LOOP + 479)] == ["tail"]  # wraps into bar 1
    assert sections_at(ch, 480) == ()
    result = next_pass(ch, [Event.single(tail_start + 7, 100, 60, 0.5, "seed")], 0)
    assert [e.tick for e in result.events] == [tail_start + 7]


def test_a_rule_that_pushes_past_the_loop_end_wraps_at_the_sum_of_the_bars():
    ch = mapped(sections={"all": {"start": "1:1", "end": "1:1", "rule": "shift", "params": {"max_percent": 100}}})
    events = [Event.single(LOOP - 1, 100, 60, 0.5, "seed")]
    result = next_pass(ch, events, 0, seed=3)
    assert all(0 <= e.tick < LOOP for e in result.events)


# --- with_maps -----------------------------------------------------------------------


def test_with_maps_keeps_each_sections_bar_and_beat():
    ch = plain(
        sections={
            "a": {"start": "2:1", "end": "4:1", "rule": "identity"},
            "b": {"start": "4:3:7", "end": "7:1", "rule": "identity"},
            "whole": {"start": "1:1", "end": "1:1", "rule": "identity"},
        }
    ).with_maps(meter_map=METERS)
    spans = {s.name: (s.start_tick, s.end_tick) for s in ch.sections}
    assert spans == {"a": (1920, 3120), "b": (3120 + 2 * 480 + 7, LOOP), "whole": (0, 0)}


def test_with_maps_rejects_a_section_position_the_new_bar_doesnt_have():
    ch = plain(sections={"a": {"start": "2:4", "end": "3:1", "rule": "identity"}})
    with pytest.raises(ChannelSpecError) as err:
        ch.with_maps(meter_map=MeterMap.from_changes([(0, M44), (1920, M34)]))
    assert str(err.value) == (
        "sections.a.start: invalid position '2:4': beat 4 > 3 beats per bar (bar 2 is 3/4)"
    )


def test_with_maps_drops_changes_the_loop_never_reaches():
    ch = plain(length=2).with_maps(
        tempo_map=TempoMap.from_changes([(0, 120), (2519, 90), (2520, 60)]), meter_map=METERS
    )
    assert ch.loop_ticks == 2520
    assert ch.meter_changes == ((1920, M516),)
    assert ch.tempo_changes == ((2519, 90.0),)


def test_with_maps_given_nothing_changes_nothing():
    assert mapped().with_maps() == mapped()
    assert mapped().with_maps(tempo_map=TempoMap.single(96)).meter_map == METERS


# --- a channel is checked when it is made --------------------------------------------


def test_replacing_the_tempo_keeps_the_later_changes():
    ch = replace(mapped(), tempo=100.0)
    assert ch.tempo_map.changes == ((0, 100.0), (1000, 90.0), (1017, 60.0))


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"meter_changes": ((1000, M34),)}, "not on a barline"),
        ({"meter_changes": ((1920, M44),)}, "differ from the one before"),
        ({"meter_changes": ((6 * 1920, M34),)}, "at or past the loop's end"),
        ({"tempo_changes": ((6 * 1920, 90.0),)}, "at or past the loop's end"),
        ({"tempo_changes": ((480, 2000.0),)}, "between 1 and 1000 BPM"),
        ({"tempo_changes": ((0, 90.0),)}, "in order, one per tick"),
        ({"key_signatures": ((-1, "C"),)}, "key_signatures"),
        ({"key_signatures": ((0, 3),)}, "key_signatures"),
    ],
)
def test_a_channel_refuses_maps_that_dont_hold(changes, message):
    with pytest.raises(ChannelSpecError, match=message):
        replace(plain(), **changes)


# --- what players get ----------------------------------------------------------------


def test_summary_with_maps():
    ch = replace(mapped(), key_signatures=((0, "C#m"), (1000, "Ab")))
    s = ch.summary()
    assert set(s) == {
        "slug", "title", "tempo", "meter", "length_ticks", "ppq", "sections",
        "tempo_map", "length_ms", "meter_map", "key_signatures",
    }
    assert (s["tempo"], s["meter"], s["length_ticks"], s["ppq"]) == (120.0, "4/4", LOOP, 480)
    assert s["tempo_map"] == [
        {"tick": 0, "bpm": 120.0, "ms": 0.0},
        {"tick": 1000, "bpm": 90.0, "ms": pytest.approx(1000 * 60000 / (120 * 480))},
        {"tick": 1017, "bpm": 60.0, "ms": TEMPOS.ms_at(1017)},
    ]
    assert s["length_ms"] == ch.loop_ms
    assert s["meter_map"] == [
        {"tick": 0, "bar": 1, "meter": "4/4"},
        {"tick": 1920, "bar": 2, "meter": "5/16"},
        {"tick": 3120, "bar": 4, "meter": "7/4"},
    ]
    assert s["key_signatures"] == [{"tick": 0, "key": "C#m"}, {"tick": 1000, "key": "Ab"}]


def test_summary_carries_only_the_map_that_changes():
    only_tempo = plain().with_maps(tempo_map=TEMPOS).summary()
    assert "tempo_map" in only_tempo and "length_ms" in only_tempo
    assert "meter_map" not in only_tempo and "key_signatures" not in only_tempo
    only_meter = plain().with_maps(meter_map=METERS).summary()
    assert "meter_map" in only_meter
    assert "tempo_map" not in only_meter and "length_ms" not in only_meter


def test_hash_covers_the_maps():
    base = plain()
    hashes = {
        spec_hash(base),
        spec_hash(base.with_maps(tempo_map=TEMPOS)),
        spec_hash(base.with_maps(meter_map=METERS)),
        spec_hash(mapped()),
        spec_hash(replace(mapped(), key_signatures=((0, "C#m"),))),
    }
    assert len(hashes) == 5
    assert spec_hash(mapped()) == spec_hash(mapped())
