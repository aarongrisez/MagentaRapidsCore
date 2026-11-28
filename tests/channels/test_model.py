"""Tests for notes, sections and wrap-aware interval membership"""
# pylint: disable=missing-function-docstring

import pytest

from magenta_rapids.channels import Note, Section, contains

L = 16 * 1920


def sec(start, end):
    return Section("s", start, end, "identity", {})


def test_plain_interval_edges():
    s = sec(1920, 3840)
    assert contains(s, 1920, L)
    assert not contains(s, 3840, L)
    assert not contains(s, 1919, L)


def test_wrapping_interval():
    s = sec(L - 480, 480)
    assert contains(s, L - 480, L)
    assert contains(s, 0, L)
    assert contains(s, 479, L)
    assert not contains(s, 480, L)
    assert not contains(s, L - 481, L)


def test_start_equals_end_is_whole_loop():
    assert all(contains(sec(960, 960), t, L) for t in (0, 959, 960, L - 1))


def test_end_at_loop_length_is_whole_loop():
    assert all(contains(sec(0, L), t, L) for t in (0, L - 1))


def test_end_at_loop_length_from_midloop():
    s = sec(L - 1920, L)
    assert contains(s, L - 1, L) and not contains(s, 0, L)


def test_tick_reduced_modulo():
    assert contains(sec(0, 480), L + 10, L)
    assert contains(sec(0, 480), -L + 10, L)


def test_note_round_trip():
    n = Note(10, 480, 60, 0.5, "live:7")
    assert Note.from_dict(n.to_dict()) == n
    assert set(n.to_dict()) == {"tick", "duration_ticks", "midi", "velocity", "origin"}


def test_note_default_origin():
    assert Note.from_dict({"tick": 0, "duration_ticks": 1, "midi": 60, "velocity": 1}).origin == "loop"


@pytest.mark.parametrize(
    "n,ok",
    [
        (Note(0, 480, 60, 1.0), True),
        (Note(0, 480, 0, 0.0), True),
        (Note(0, 480, 127, 1.0), True),
        (Note(0, 480, 128, 1.0), False),
        (Note(0, 480, 60, 1.01), False),
        (Note(0, 0, 60, 1.0), False),
        (Note(0, 480, -1, 0.5), False),
        (Note(0, 480, 60, float("nan")), False),
    ],
)
def test_note_validity(n, ok):
    assert n.is_valid() is ok
