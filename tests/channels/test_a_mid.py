"""The acceptance case for tempo and meter maps: the owner's a.mid, read unmodified.

The expected values below were taken from the file with mido alone (no Core code),
and the tests that recompute them use mido alone too.
"""
# pylint: disable=missing-function-docstring,redefined-outer-name

import hashlib
import pathlib

import mido
import pytest

from magenta_rapids.channels import (
    PPQ,
    Meter,
    load_channel,
    load_seed,
    next_pass,
    parse_position,
    seed_ids,
)

PATH = pathlib.Path(__file__).parent / "fixtures" / "a.mid"
DATA = PATH.read_bytes()

BARS = 42
LOOP = 57360  # 38 bars up to tick 49680, then 4 bars of 4/4

#: after last-wins at tick 0 (107.987473, 107.999914, then 120.00024)
TEMPOS = (
    (0, 120.00024),
    (27103, 106.991541), (27145, 106.463959), (27188, 105.995456), (27231, 105.467988),
    (27273, 104.999554), (27316, 104.472102), (27359, 103.944521), (27600, 107.987473),
    (39737, 107.460826), (39754, 106.991541), (39788, 106.463959), (39821, 105.995456),
    (39960, 107.987473),
    (42411, 107.460826), (42462, 106.991541), (42564, 106.463959), (42667, 105.995456),
    (42840, 107.987473),
)
#: after last-wins at tick 0 (1/4, then 4/4)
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
KEYS = ((0, "C#m"), (6360, "Am"), (11640, "Ab"), (16440, "F#"), (21720, "Cm"))


def design(length=BARS, rule="identity"):
    """A test harness around the file: one section over the whole loop."""
    return load_channel(
        {
            "slug": "fixture",
            "title": "Fixture",
            "tempo": 60,  # the file's own tempos replace it
            "meter": "4/4",
            "length": length,
            "sections": {"all": {"start": "1:1", "end": "1:1", "rule": rule}},
        }
    )


@pytest.fixture(scope="module")
def seed():
    return load_seed(DATA, design(), "a.mid")


def file_notes():
    """(onset, duration, pitch, velocity) of every note, straight from mido."""
    midi = mido.MidiFile(PATH)
    assert midi.ticks_per_beat == PPQ
    now, open_notes, notes = 0, {}, []
    for msg in mido.merge_tracks(midi.tracks):
        now += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            open_notes.setdefault(msg.note, []).append((now, msg.velocity))
        elif msg.type in ("note_on", "note_off"):
            start, velocity = open_notes[msg.note].pop(0)
            notes.append((start, now - start, msg.note, velocity))
    return sorted(notes, key=lambda n: (n[0], n[2]))


def file_ms(tick):
    """Milliseconds from the start of the file to `tick`: mido's own tick2second over
    the file's tempos in microseconds per beat (the last at a tick wins)."""
    midi = mido.MidiFile(PATH)
    now, tempos = 0, {}
    for msg in mido.merge_tracks(midi.tracks):
        now += msg.time
        if msg.type == "set_tempo":
            tempos[now] = msg.tempo
    spans = sorted(tempos.items())
    seconds = 0.0
    for i, (start, tempo) in enumerate(spans):
        end = min(spans[i + 1][0] if i + 1 < len(spans) else tick, tick)
        if end > start:
            seconds += mido.tick2second(end - start, midi.ticks_per_beat, tempo)
    return seconds * 1000


def test_the_fixture_is_the_owners_file_unmodified():
    assert hashlib.sha256(DATA).hexdigest() == (
        "78611bba80373c266651c980fa21860377ee3e96a99fcd3aca7c2cd6f188a5d0"
    )


def test_loads(seed):
    assert len(seed.events) == 199
    assert seed.tempo_from_midi and seed.meter_from_midi


def test_tempo_map(seed):
    assert seed.channel.tempo_map.changes == TEMPOS
    assert len(seed.channel.tempo_map.changes) == 19
    assert seed.channel.tempo == 120.00024


def test_meter_map(seed):
    assert seed.channel.meter_map.changes == METERS
    assert len(seed.channel.meter_map.changes) == 31
    assert seed.channel.meter == Meter(4, 4)


def test_loop_is_42_bars_of_varying_size(seed):
    bars = sum(
        (METERS[i + 1][0] - tick) // meter.ticks_per_bar
        for i, (tick, meter) in enumerate(METERS[:-1])
    )
    assert bars == 38
    assert (seed.channel.length_bars, seed.channel.loop_ticks) == (BARS, LOOP)
    assert LOOP == 49680 + (BARS - 38) * 1920


def test_length_derived_from_the_file(seed):
    meters = seed.channel.meter_map
    last_note_end = max(onset + duration for onset, duration, _, _ in file_notes())
    assert last_note_end == 54596 and seed.end_tick == 55680
    # the file runs into its 42nd bar; its last note ends in the 41st
    assert meters.bars_covering(seed.end_tick) == BARS
    assert meters.bars_covering(last_note_end) == BARS - 1
    assert load_seed(DATA, design(length=BARS - 1), "a.mid").channel.loop_ticks == LOOP - 1920


def test_every_note_keeps_its_tick(seed):
    got = [
        (e.tick, e.notes[0].duration_ticks, e.notes[0].midi, round(e.notes[0].velocity * 127))
        for e in seed.events
    ]
    assert got == file_notes()
    assert all(len(e.notes) == 1 and e.origin == "seed" for e in seed.events)


def test_time_of_the_last_note(seed):
    last = max(e.tick for e in seed.events)
    assert last == 54489
    expected = file_ms(last)
    assert expected == pytest.approx(59960.765945833, abs=1e-6)
    # Core keeps tempos as BPM to six decimals, as it always has: within a microsecond
    assert seed.channel.ms_at(last) == pytest.approx(expected, abs=1e-3)
    assert seed.channel.loop_ms == pytest.approx(file_ms(LOOP), abs=1e-3)
    # and the next pass starts from the top of the map
    assert seed.channel.ms_at(LOOP + last) == pytest.approx(file_ms(LOOP) + expected, abs=2e-3)


def test_key_signatures_are_kept(seed):
    assert seed.channel.key_signatures == KEYS


def test_positions_round_trip_in_every_meter(seed):
    meters = seed.channel.meter_map
    seen = set()
    for bar in range(1, BARS + 1):
        meter = meters.meter_of(bar)
        seen.add(str(meter))
        for beat in range(1, meter.numerator + 1):
            for sub in (0, 1, meter.ticks_per_beat - 1):
                tick = meters.tick_of(bar, beat, sub)
                assert meters.position(tick) == (bar, beat, sub)
                assert parse_position(meters.format(tick), meters, BARS) == tick
    assert seen == {"1/4", "2/4", "3/4", "4/4", "5/4", "7/4", "5/8", "5/16", "7/16"}
    assert all(meters.tick_of(*meters.position(tick)) == tick for tick in range(LOOP))
    assert parse_position(f"{BARS + 1}:1", meters, BARS, allow_end=True) == LOOP


def test_the_sixteenth_note_bars(seed):
    meters = seed.channel.meter_map
    # bars 2-3 are 5/16, bars 20-22 are 7/16, bar 28 is 5/16
    assert [meters.bar_start(bar) for bar in (2, 3, 4)] == [1920, 2520, 3120]
    assert [meters.bar_start(bar) for bar in (20, 21, 22, 23)] == [25920, 26760, 27600, 28440]
    assert [str(meters.meter_of(bar)) for bar in (2, 3, 20, 21, 22, 28)] == [
        "5/16", "5/16", "7/16", "7/16", "7/16", "5/16",
    ]
    assert meters.position(27103) == (21, 3, 103)  # the first tempo step, off the grid
    assert parse_position("22:7:119", meters, BARS) == 28439
    assert parse_position("2:5:119", meters, BARS) == 2519


def test_what_players_get(seed):
    summary = seed.channel.summary()
    assert (summary["tempo"], summary["meter"], summary["length_ticks"]) == (120.00024, "4/4", LOOP)
    assert [(c["tick"], c["bpm"]) for c in summary["tempo_map"]] == list(TEMPOS)
    assert [(c["tick"], c["meter"]) for c in summary["meter_map"]] == [
        (tick, str(meter)) for tick, meter in METERS
    ]
    assert summary["meter_map"][-1] == {"tick": 49680, "bar": 39, "meter": "4/4"}
    assert summary["tempo_map"][8]["ms"] == pytest.approx(file_ms(27600), abs=1e-3)
    assert summary["length_ms"] == seed.channel.loop_ms
    assert summary["key_signatures"] == [{"tick": tick, "key": key} for tick, key in KEYS]


def test_a_pass_keeps_every_note_where_it_is(seed):
    events = seed_ids(seed.events, 1)
    result = next_pass(seed.channel, events, 0)
    assert [(e.tick, e.notes) for e in result.events] == [(e.tick, e.notes) for e in events]
    assert (result.overflow, result.invalid, result.errors) == (0, 0, 0)


def run(passes=4):
    """Load the file and run it: every pass's events and facts, and when each event sounds."""
    seed = load_seed(DATA, design(rule="shift"), "a.mid")
    events, out = seed_ids(seed.events, 1), []
    for pass_no in range(passes):
        result = next_pass(seed.channel, events, pass_no, seed=5)
        events = result.events
        out.append(
            (
                result,
                [seed.channel.ms_at((pass_no + 1) * seed.channel.loop_ticks + e.tick) for e in events],
            )
        )
    return seed, out


def test_the_same_channel_run_twice_is_identical():
    first_seed, first = run()
    second_seed, second = run()
    assert first_seed == second_seed
    assert first == second
    assert any(e.tick != s.tick for e, s in zip(first[-1][0].events, first_seed.events))  # it moved
