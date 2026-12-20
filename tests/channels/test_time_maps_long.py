"""Tempo and meter maps at the size of a real file: 19 tempos and 31 meters.

The ticks, meters and tempos (in microseconds per beat) were read from a MIDI file
with mido alone, with the last change at one tick winning. The expected times are
worked out here from the microseconds, without Core.
"""
# pylint: disable=missing-function-docstring

import pytest

from magenta_rapids.channels import Meter, MeterMap, TempoMap, parse_position

BARS = 42
LOOP = 57360  # 38 bars up to tick 49680, then 4 bars of 4/4

TEMPOS_US = (
    (0, 499999),
    (27103, 560792), (27145, 563571), (27188, 566062), (27231, 568893),
    (27273, 571431), (27316, 574316), (27359, 577231), (27600, 555620),
    (39737, 558343), (39754, 560792), (39788, 563571), (39821, 566062),
    (39960, 555620),
    (42411, 558343), (42462, 560792), (42564, 563571), (42667, 566062),
    (42840, 555620),
)
METERS = tuple(
    (tick, Meter(n, d))
    for tick, n, d in (
        (0, 4, 4), (1920, 5, 16), (3120, 7, 4), (6480, 1, 4), (6960, 4, 4), (8880, 2, 4),
        (9840, 4, 4), (11760, 2, 4), (14640, 4, 4), (16560, 3, 4), (19440, 5, 4),
        (21840, 1, 4), (22320, 5, 8), (23520, 1, 4), (24000, 4, 4), (25920, 7, 16),
        (28440, 1, 4), (28920, 3, 4), (30360, 4, 4), (32280, 1, 4), (32760, 4, 4),
        (34680, 5, 16), (35280, 7, 4), (38640, 2, 4), (39600, 1, 4), (40080, 4, 4),
        (42000, 2, 4), (42960, 4, 4), (44880, 2, 4), (46800, 3, 4), (49680, 4, 4),
    )
)

METER_MAP = MeterMap(METERS)
#: BPM to six decimals, which is how a tempo read from a MIDI file is kept
TEMPO_MAP = TempoMap((tick, round(60_000_000 / us, 6)) for tick, us in TEMPOS_US)


def file_ms(tick):
    """Milliseconds from tick 0 to `tick`, from the microseconds per beat at 480 PPQ."""
    total = 0
    for i, (start, us) in enumerate(TEMPOS_US):
        end = min(TEMPOS_US[i + 1][0] if i + 1 < len(TEMPOS_US) else tick, tick)
        if end > start:
            total += (end - start) * us
    return total / 480 / 1000


def test_the_maps_keep_every_change():
    assert METER_MAP.changes == METERS
    assert len(TEMPO_MAP.changes) == 19
    assert TEMPO_MAP.changes[0] == (0, 120.00024)
    assert TEMPO_MAP.changes[8] == (27600, 107.987473)


def test_42_bars_of_varying_size():
    bars = sum(
        (METERS[i + 1][0] - tick) // meter.ticks_per_bar
        for i, (tick, meter) in enumerate(METERS[:-1])
    )
    assert bars == 38
    assert METER_MAP.ticks_for(BARS) == LOOP == 49680 + (BARS - 38) * 1920
    assert METER_MAP.bars_covering(55680) == BARS
    assert METER_MAP.bars_covering(54596) == BARS - 1
    assert METER_MAP.to_list()[-1] == {"tick": 49680, "bar": 39, "meter": "4/4"}


def test_positions_round_trip_in_every_meter():
    seen = set()
    for bar in range(1, BARS + 1):
        meter = METER_MAP.meter_of(bar)
        seen.add(str(meter))
        for beat in range(1, meter.numerator + 1):
            for sub in (0, 1, meter.ticks_per_beat - 1):
                tick = METER_MAP.tick_of(bar, beat, sub)
                assert METER_MAP.position(tick) == (bar, beat, sub)
                assert parse_position(METER_MAP.format(tick), METER_MAP, BARS) == tick
    assert seen == {"1/4", "2/4", "3/4", "4/4", "5/4", "7/4", "5/8", "5/16", "7/16"}
    assert all(METER_MAP.tick_of(*METER_MAP.position(tick)) == tick for tick in range(LOOP))
    assert parse_position(f"{BARS + 1}:1", METER_MAP, BARS, allow_end=True) == LOOP


def test_the_sixteenth_note_bars():
    # bars 2-3 are 5/16, bars 20-22 are 7/16, bar 28 is 5/16
    assert [METER_MAP.bar_start(bar) for bar in (2, 3, 4)] == [1920, 2520, 3120]
    assert [METER_MAP.bar_start(bar) for bar in (20, 21, 22, 23)] == [25920, 26760, 27600, 28440]
    assert [str(METER_MAP.meter_of(bar)) for bar in (2, 3, 20, 21, 22, 28)] == [
        "5/16", "5/16", "7/16", "7/16", "7/16", "5/16",
    ]
    assert METER_MAP.position(27103) == (21, 3, 103)  # the first tempo step, off the grid
    assert parse_position("22:7:119", METER_MAP, BARS) == 28439
    assert parse_position("2:5:119", METER_MAP, BARS) == 2519


def test_times_match_the_microseconds():
    assert file_ms(54489) == pytest.approx(59960.765945833, abs=1e-6)
    # a tempo kept as BPM to six decimals is within a microsecond of the file's own
    assert TEMPO_MAP.ms_at(54489) == pytest.approx(file_ms(54489), abs=1e-3)
    assert TEMPO_MAP.ms_at(LOOP) == pytest.approx(file_ms(LOOP), abs=1e-3)
    assert TEMPO_MAP.to_list()[8]["ms"] == pytest.approx(file_ms(27600), abs=1e-3)


def test_the_map_restarts_with_the_loop():
    one = TEMPO_MAP.ms_at(LOOP)
    assert TEMPO_MAP.ms_at(LOOP + 54489, LOOP) == pytest.approx(one + file_ms(54489), abs=2e-3)
    # exact inside, rounded once: a thousand loops on, the error is still one rounding
    far = TEMPO_MAP.ms_at(1000 * LOOP + 54489, LOOP)
    assert far == pytest.approx(1000 * one + TEMPO_MAP.ms_at(54489), abs=1e-6)
    assert TEMPO_MAP.ms_at(-LOOP, LOOP) == -one
