"""The shift rule: later notes are pushed back further, and lengthened by the same %"""
# pylint: disable=missing-function-docstring

import random

import pytest

from magenta_rapids.channels import Event, Note, Section, get_rule

SHIFT = get_rule("shift")


def section(**params):
    return Section("s", 0, 0, "shift", params)


def chord(tick):
    return Event(tick, (Note(0, 400, 60, 0.5), Note(120, 200, 64, 0.7)), "seed")


def test_delay_and_stretch_use_the_same_percent():
    [out] = SHIFT(chord(1000), section(max_percent=10), 3, random.Random(1))
    p = (out.tick - 1000) / 1000
    assert 0 <= p <= 0.10
    assert out.notes[0].duration_ticks == round(400 * (1 + p))
    assert out.notes[1].duration_ticks == round(200 * (1 + p))
    assert [n.offset_ticks for n in out.notes] == [0, 120]  # the chord stays together
    assert [(n.midi, n.velocity) for n in out.notes] == [(60, 0.5), (64, 0.7)]


def test_later_notes_are_pushed_further():
    # same random percent (same rng seed) at two positions
    early = SHIFT(chord(1000), section(max_percent=10), 0, random.Random(7))[0].tick - 1000
    late = SHIFT(chord(9000), section(max_percent=10), 0, random.Random(7))[0].tick - 9000
    assert late > early * 8  # pushed about 9x further
    assert late / 9000 == pytest.approx(early / 1000, abs=0.001)  # by the same percent


def test_the_loop_start_never_moves():
    [out] = SHIFT(chord(0), section(max_percent=50), 0, random.Random(3))
    assert out.tick == 0


def test_default_max_is_ten_percent():
    rng = random.Random(0)
    for _ in range(200):
        [out] = SHIFT(chord(10_000), section(), 0, rng)
        assert 10_000 <= out.tick <= 11_000


@pytest.mark.parametrize("bad", [-1, "x", 1001])
def test_bad_max_percent_is_rejected(bad):
    with pytest.raises(ValueError):
        SHIFT(chord(1000), section(max_percent=bad), 0, random.Random(0))
