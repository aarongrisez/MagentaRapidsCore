"""Tests for meter maps and tempo maps: bars of varying size, and time by integration."""
# pylint: disable=missing-function-docstring

from fractions import Fraction

import pytest

from magenta_rapids.channels import (
    ChannelSpecError,
    Meter,
    MeterMap,
    TempoMap,
    parse_meter,
    parse_position,
)

M44, M34, M516, M74, M78 = (parse_meter(m) for m in ("4/4", "3/4", "5/16", "7/4", "7/8"))

#: bar 1 is 4/4, bars 2-3 are 5/16 (600 ticks each), bar 4 on is 7/4
MIXED = MeterMap.from_changes([(0, M44), (1920, M516), (3120, M74)])


# --- meter maps ---------------------------------------------------------------------


def test_single_meter_map_is_one_change_at_tick_zero():
    assert MeterMap.single(M44).changes == ((0, M44),)
    assert MeterMap.single(M44) == MeterMap(((0, M44),))


def test_meter_at_a_tick():
    assert [MIXED.meter_at(t) for t in (0, 1919, 1920, 3119, 3120, 99999)] == [
        M44, M44, M516, M516, M74, M74,
    ]


def test_bar_starts_follow_each_bars_own_meter():
    assert [MIXED.bar_start(bar) for bar in (1, 2, 3, 4, 5, 6)] == [
        0, 1920, 2520, 3120, 6480, 9840,
    ]


def test_the_last_meter_continues_past_the_map():
    assert MIXED.ticks_for(3) == 3120
    assert MIXED.ticks_for(10) == 3120 + 7 * 3360


def test_bar_at_gives_the_bar_its_start_and_its_meter():
    assert MIXED.bar_at(0) == (1, 0, M44)
    assert MIXED.bar_at(2519) == (2, 1920, M516)
    assert MIXED.bar_at(2520) == (3, 2520, M516)
    assert MIXED.bar_at(6479) == (4, 3120, M74)
    assert MIXED.bar_at(6480) == (5, 6480, M74)


def test_position_counts_beats_in_the_bars_denominator():
    assert MIXED.position(0) == (1, 1, 0)
    assert MIXED.position(1919) == (1, 4, 479)
    assert MIXED.position(1920 + 4 * 120 + 119) == (2, 5, 119)  # last tick of a 5/16 bar
    assert MIXED.position(2520) == (3, 1, 0)
    assert MIXED.position(3120 + 6 * 480 + 7) == (4, 7, 7)


def test_tick_of_is_the_inverse_of_position():
    for tick in range(MIXED.ticks_for(6)):
        assert MIXED.tick_of(*MIXED.position(tick)) == tick


def test_format_is_the_position_as_text():
    assert MIXED.format(0) == "1:1"
    assert MIXED.format(2520) == "3:1"
    assert MIXED.format(2519) == "2:5:119"


def test_tick_of_rejects_a_beat_the_bar_doesnt_have_and_names_its_meter():
    with pytest.raises(ChannelSpecError, match=r"beat 6 > 5 beats per bar \(bar 2 is 5/16\)"):
        MIXED.tick_of(2, 6)
    with pytest.raises(ChannelSpecError, match=r"tick 120 >= 120 ticks per beat \(bar 3 is 5/16\)"):
        MIXED.tick_of(3, 1, 120)
    assert MIXED.tick_of(4, 7, 479) == 3120 + 3360 - 1


def test_bars_covering_a_length_in_ticks():
    assert [MIXED.bars_covering(t) for t in (0, 1, 1920, 1921, 2520, 3120, 3121, 6480, 6481)] == [
        1, 1, 1, 2, 2, 3, 4, 4, 5,
    ]


def test_same_tick_meters_last_wins():
    assert MeterMap.from_changes([(0, M34), (0, M44), (1920, M34)]).changes == ((0, M44), (1920, M34))


def test_repeated_meters_are_dropped():
    assert MeterMap.from_changes([(0, M44), (1920, M44), (3840, M34), (5280, M34)]).changes == (
        (0, M44), (3840, M34),
    )


def test_changes_may_arrive_out_of_order_but_same_tick_order_is_kept():
    assert MeterMap.from_changes([(1920, M34), (0, M34), (0, M44)]).changes == ((0, M44), (1920, M34))


def test_meter_change_off_a_barline_is_rejected_with_its_position():
    with pytest.raises(ChannelSpecError) as err:
        MeterMap.from_changes([(0, M44), (1920, M516), (2400, M34)])
    assert str(err.value) == (
        "meter change to 3/4 at 2:5 (tick 2400) is not on a barline: "
        "bar 2 is 5/16, from tick 1920 to 2520"
    )


def test_a_repeated_meter_off_a_barline_is_rejected_too():
    with pytest.raises(ChannelSpecError, match="not on a barline"):
        MeterMap.from_changes([(0, M44), (1000, M44)])


def test_meter_map_must_start_at_tick_zero():
    with pytest.raises(ChannelSpecError, match="start at tick 0"):
        MeterMap.from_changes([(1920, M44)])
    with pytest.raises(ChannelSpecError, match="start at tick 0"):
        MeterMap.from_changes([])


@pytest.mark.parametrize(
    "changes",
    [
        ((0, M44), (0, M34)),  # two at one tick
        ((0, M44), (1920, M44)),  # a repeat
        ((0, M44), (1000, M34)),  # off a barline
        ((1920, M44),),  # not from tick 0
        ((0, M44), (-1920, M34)),
        ((0, "4/4"),),  # not a Meter
        ((0, M44), (1920.0, M34)),  # not an integer tick
        ((0, Meter(4, 3)),),  # unsupported denominator
    ],
)
def test_meter_map_constructor_only_takes_a_normalised_map(changes):
    with pytest.raises(ChannelSpecError):
        MeterMap(changes)


def test_meter_map_before_a_tick():
    assert MIXED.before(3120).changes == ((0, M44), (1920, M516))
    assert MIXED.before(3121) == MIXED
    assert MIXED.before(1).changes == ((0, M44),)


def test_meter_map_as_a_list():
    assert MIXED.to_list() == [
        {"tick": 0, "bar": 1, "meter": "4/4"},
        {"tick": 1920, "bar": 2, "meter": "5/16"},
        {"tick": 3120, "bar": 4, "meter": "7/4"},
    ]


# --- positions through a meter map --------------------------------------------------


def test_parse_position_through_a_meter_map():
    assert parse_position("2:5:119", MIXED, 6) == 2519
    assert parse_position("4:7", MIXED, 6) == 3120 + 6 * 480
    assert parse_position("7:1", MIXED, 6, allow_end=True) == MIXED.ticks_for(6)


def test_parse_position_errors_name_the_bars_meter():
    with pytest.raises(ChannelSpecError, match=r"'2:6'.*beat 6 > 5 beats per bar \(bar 2 is 5/16\)"):
        parse_position("2:6", MIXED, 6)
    with pytest.raises(ChannelSpecError, match=r"'1:5'.*beat 5 > 4 beats per bar \(bar 1 is 4/4\)"):
        parse_position("1:5", MIXED, 6)
    with pytest.raises(ChannelSpecError, match=r"'3:1:120'.*tick 120 >= 120 ticks per beat"):
        parse_position("3:1:120", MIXED, 6)
    with pytest.raises(ChannelSpecError, match="past the 6-bar loop"):
        parse_position("7:1", MIXED, 6)


def test_parse_position_with_one_meter_is_as_before():
    for text in ("1:1", "5:3", "2:1:120", "16:4:479"):
        assert parse_position(text, MeterMap.single(M44), 16) == parse_position(text, M44, 16)


def test_parse_position_round_trips_format():
    for tick in range(0, MIXED.ticks_for(6), 7):
        assert parse_position(MIXED.format(tick), MIXED, 6) == tick


# --- tempo maps ---------------------------------------------------------------------

RAMP = TempoMap.from_changes([(0, 120.0), (1000, 90.0), (1017, 60.0)])


def exact_ms(changes, tick):
    """Milliseconds from tick 0, by exact rational arithmetic (independent of TempoMap)."""
    total = Fraction(0)
    for i, (start, bpm) in enumerate(changes):
        end = changes[i + 1][0] if i + 1 < len(changes) else tick
        end = min(end, tick)
        if end > start:
            total += Fraction(end - start) * 60000 / (Fraction(bpm) * 480)
    return total


def test_single_tempo_map():
    assert TempoMap.single(96).changes == ((0, 96.0),)
    assert TempoMap.single(96).tempo_at(123456) == 96.0


def test_tempo_at_a_tick():
    assert [RAMP.tempo_at(t) for t in (0, 999, 1000, 1016, 1017, 10**9)] == [
        120.0, 120.0, 90.0, 90.0, 60.0, 60.0,
    ]


def test_ms_integrates_the_tempo_piecewise():
    # 120 BPM: 480 ticks = 500 ms
    assert RAMP.ms_at(0) == 0.0
    assert RAMP.ms_at(480) == 500.0
    assert RAMP.ms_at(1000) == pytest.approx(1000 * 60000 / (120 * 480))
    assert RAMP.ms_at(1017) == pytest.approx(RAMP.ms_at(1000) + 17 * 60000 / (90 * 480))
    assert RAMP.ms_at(2017) == pytest.approx(RAMP.ms_at(1017) + 1000 * 60000 / (60 * 480))


def test_ms_is_the_exact_value_rounded_once():
    changes = RAMP.changes
    for tick in (1, 999, 1000, 1001, 1016, 1017, 1018, 123457):
        assert RAMP.ms_at(tick) == float(exact_ms(changes, tick))


def test_one_tempo_ms_matches_the_constant_rate():
    one = TempoMap.single(107.999914)
    for tick in (1, 480, 1920, 61439):
        assert one.ms_at(tick) == pytest.approx(tick * (60000.0 / (107.999914 * 480)), rel=1e-15)


def test_the_map_restarts_every_loop():
    loop = 1920
    loop_ms = RAMP.ms_at(loop)
    assert RAMP.ms_at(loop, loop) == loop_ms
    assert RAMP.ms_at(loop + 480, loop) == pytest.approx(loop_ms + 500.0)  # back at 120 BPM
    assert RAMP.ms_at(3 * loop + 1017, loop) == pytest.approx(3 * loop_ms + RAMP.ms_at(1017))


def test_no_drift_across_many_passes():
    loop = 1920
    exact_loop = exact_ms(RAMP.changes, loop)
    for passes in (1, 7, 1000, 10**6, 10**9 + 7):
        for tick in (0, 1, 1016, 1919):
            expected = float(passes * exact_loop + exact_ms(RAMP.changes, tick))
            assert RAMP.ms_at(passes * loop + tick, loop) == expected


def test_same_tick_tempos_last_wins_and_repeats_are_dropped():
    assert TempoMap.from_changes(
        [(0, 107.987473), (0, 107.999914), (0, 120.00024), (480, 120.00024), (960, 90), (960, 100)]
    ).changes == ((0, 120.00024), (960, 100.0))


def test_tempo_changes_may_be_anywhere():
    assert TempoMap.from_changes([(0, 120), (27103, 106.991541), (27145, 106.463959)]).changes == (
        (0, 120.0), (27103, 106.991541), (27145, 106.463959),
    )


@pytest.mark.parametrize("bpm", [0, 0.5, 1000.5, -120, float("inf"), float("nan"), True, "120"])
def test_tempo_bounds_hold_for_every_entry(bpm):
    with pytest.raises(ChannelSpecError, match="tempo .*at tick 960.* between 1 and 1000 BPM"):
        TempoMap.from_changes([(0, 120), (960, bpm)])


def test_tempo_map_must_start_at_tick_zero():
    with pytest.raises(ChannelSpecError, match="start at tick 0"):
        TempoMap.from_changes([(10, 120)])
    with pytest.raises(ChannelSpecError, match="start at tick 0"):
        TempoMap.from_changes([])


@pytest.mark.parametrize(
    "changes",
    [
        ((0, 120.0), (0, 90.0)),
        ((0, 120.0), (480, 120.0)),
        ((480, 120.0),),
        ((0, 120.0), (-1, 90.0)),
        ((0, 120.0), (480.5, 90.0)),
        ((0, 2000.0),),
    ],
)
def test_tempo_map_constructor_only_takes_a_normalised_map(changes):
    with pytest.raises(ChannelSpecError):
        TempoMap(changes)


def test_tempo_map_before_a_tick():
    assert RAMP.before(1017).changes == ((0, 120.0), (1000, 90.0))
    assert RAMP.before(1) == TempoMap.single(120)


def test_tempo_map_as_a_list_gives_each_change_its_time():
    assert RAMP.to_list() == [
        {"tick": 0, "bpm": 120.0, "ms": 0.0},
        {"tick": 1000, "bpm": 90.0, "ms": RAMP.ms_at(1000)},
        {"tick": 1017, "bpm": 60.0, "ms": RAMP.ms_at(1017)},
    ]
