"""Tests for events, notes and wrap-aware span membership"""
# pylint: disable=missing-function-docstring

import pytest

from magenta_rapids.channels import Event, Note, contains

L = 16 * 1920


def test_plain_span_edges():
    assert contains(1920, 3840, 1920, L)
    assert not contains(1920, 3840, 3840, L)
    assert not contains(1920, 3840, 1919, L)


def test_wrapping_span():
    start, end = L - 480, 480
    assert contains(start, end, L - 480, L)
    assert contains(start, end, 0, L)
    assert contains(start, end, 479, L)
    assert not contains(start, end, 480, L)
    assert not contains(start, end, L - 481, L)


def test_start_equals_end_is_whole_loop():
    assert all(contains(960, 960, t, L) for t in (0, 959, 960, L - 1))


def test_end_at_loop_length_is_whole_loop():
    assert all(contains(0, L, t, L) for t in (0, L - 1))


def test_end_at_loop_length_from_midloop():
    assert contains(L - 1920, L, L - 1, L) and not contains(L - 1920, L, 0, L)


def test_tick_reduced_modulo():
    assert contains(0, 480, L + 10, L)
    assert contains(0, 480, -L + 10, L)


C, E, G = Note(0, 480, 60, 0.5), Note(0, 480, 64, 0.6), Note(0, 480, 67, 0.7)


def test_event_round_trip():
    ev = Event(10, (C, Note(240, 120, 72, 1.0)), "live:7")
    assert Event.from_dict(ev.to_dict()) == ev
    assert set(ev.to_dict()) == {"tick", "origin", "notes", "id", "by", "born", "age"}
    assert set(ev.to_dict()["notes"][0]) == {"offset_ticks", "duration_ticks", "midi", "velocity"}


def test_event_default_origin():
    data = {"tick": 0, "notes": [{"offset_ticks": 0, "duration_ticks": 1, "midi": 60, "velocity": 1}]}
    assert Event.from_dict(data).origin == "loop"


def test_single_note_event():
    ev = Event.single(100, 480, 60, 0.8, "live:1")
    assert ev == Event(100, (Note(0, 480, 60, 0.8),), "live:1")


def test_span_ticks():
    assert Event(0, (C, Note(960, 480, 72, 1.0))).span_ticks == 1440


def test_key_ignores_note_order_and_velocity():
    louder = Event(5, (Note(0, 480, 67, 1.0), C, E))
    assert Event(5, (C, E, G)).key() == louder.key()
    assert Event(6, (C, E, G)).key() != louder.key()


@pytest.mark.parametrize(
    "ev,ok",
    [
        (Event(0, (C,)), True),
        (Event(0, (C, E, G)), True),
        (Event(0, ()), False),
        (Event(0, (Note(-1, 480, 60, 1.0),)), False),
        (Event(0, [C]), False),
        (Event(0, ("not a note",)), False),
        (Event(0, (Note(0, 480, True, 1.0),)), False),
        (Event(0, (Note(0, 480, 60, float("nan")),)), False),
        (Event(0.5, (C,)), False),
        (Event(True, (C,)), False),
        (Event(0, (C,), None), False),
    ],
)
def test_event_validity(ev, ok):
    assert ev.is_valid() is ok


@pytest.mark.parametrize(
    "n,ok",
    [
        (Note(0, 480, 60, 1.0), True),
        (Note(0, 480, 0, 0.0), True),
        (Note(10, 480, 127, 1.0), True),
        (Note(0, 480, 128, 1.0), False),
        (Note(0, 480, 60, 1.01), False),
        (Note(0, 0, 60, 1.0), False),
        (Note(0, 480, -1, 0.5), False),
        (Note(-5, 480, 60, 0.5), False),
        (Note(0, 480, 60, float("nan")), False),
        (Note(0.5, 480, 60, 0.5), False),
    ],
)
def test_note_validity(n, ok):
    assert n.is_valid() is ok


def test_provenance_round_trip():
    e = Event(5, (Note(0, 10, 60, 0.5),), "contribution", id="c.abc", by="u1", born=(7, 3), age=2)
    assert Event.from_dict(e.to_dict()) == e


def test_key_ignores_provenance():
    a = Event.single(5, 10, 60, 0.5)
    assert a.key() == a.with_(id="x", by="u", born=(1, 1), age=9).key()


def test_old_dicts_load_without_provenance():
    e = Event.from_dict(
        {
            "tick": 1,
            "origin": "seed",
            "notes": [{"offset_ticks": 0, "duration_ticks": 1, "midi": 60, "velocity": 1.0}],
        }
    )
    assert (e.id, e.by, e.born, e.age) == ("", None, None, 0)


@pytest.mark.parametrize(
    "changes",
    [{"id": 3}, {"age": -1}, {"age": 1.5}, {"born": (1,)}, {"born": (1, "2")}, {"by": 5}],
)
def test_invalid_provenance(changes):
    assert not Event.single(0, 1, 60, 1.0).with_(**changes).is_valid()
