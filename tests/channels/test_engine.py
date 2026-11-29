"""Tests for next_pass on events: onset membership, fan-out, moves, dedupe, cap"""
# pylint: disable=missing-function-docstring,unused-argument,redefined-outer-name

import pytest

from magenta_rapids.channels import Event, Note, PassResult, load_channel, register_rule, sections_at
from magenta_rapids.channels import rules as rules_module

from .music import next_pass

BAR = 1920
L = 16 * BAR


def moved(event, tick):
    return Event(tick, event.notes, event.origin)


def transposed(event, semitones):
    return Event(
        event.tick,
        tuple(Note(n.offset_ticks, n.duration_ticks, n.midi + semitones, n.velocity) for n in event.notes),
        event.origin,
    )


@pytest.fixture(autouse=True)
def test_rules():
    before = dict(rules_module._REGISTRY)  # pylint: disable=protected-access

    @register_rule("_up12")
    def up12(event, section, pass_no, rng):
        return [transposed(event, 12)]

    @register_rule("_next_bar")
    def next_bar(event, section, pass_no, rng):
        return [moved(event, event.tick + BAR)]

    @register_rule("_far")
    def far(event, section, pass_no, rng):
        return [moved(event, event.tick + L + 5)]

    @register_rule("_back")
    def back(event, section, pass_no, rng):
        return [moved(event, event.tick - 200)]

    @register_rule("_split")
    def split(event, section, pass_no, rng):
        return [Event(event.tick + n.offset_ticks, (Note(0, n.duration_ticks, n.midi, n.velocity),), event.origin) for n in event.notes]

    @register_rule("_random_vel")
    def random_vel(event, section, pass_no, rng):
        return [Event(event.tick, tuple(Note(n.offset_ticks, n.duration_ticks, n.midi, rng.random()) for n in event.notes), event.origin)]

    yield
    rules_module._REGISTRY.clear()  # pylint: disable=protected-access
    rules_module._REGISTRY.update(before)  # pylint: disable=protected-access


def channel(sections, max_notes=512):
    return load_channel(
        {
            "slug": "t", "title": "T", "tempo": 120, "meter": "4/4", "length": 16,
            "sections": sections, "limits": {"max_notes_per_pass": max_notes},
        }
    )


def whole(rule):
    return {"start": "1:1", "end": "1:1", "rule": rule}


def ev(tick, *midis, vel=1.0, offsets=None):
    offsets = offsets or [0] * len(midis)
    return Event(tick, tuple(Note(o, 480, m, vel) for o, m in zip(offsets, midis)))


def test_event_in_no_section_disappears():
    ch = channel({"a": {"start": "1:1", "end": "2:1", "rule": "identity"}})
    assert next_pass(ch, [ev(5 * BAR, 60)], 0).events == ()


def test_empty_channel_stays_empty():
    assert next_pass(channel({}), [ev(0, 60), ev(BAR, 62)], 0) == PassResult((), 0, 0)


def test_identity_repeats_chord():
    chord = ev(100, 60, 64, 67)
    assert next_pass(channel({"a": whole("identity")}), [chord], 0).events == (chord,)


def test_sections_at_in_spec_order():
    ch = channel({"b": whole("identity"), "a": {"start": "1:1", "end": "2:1", "rule": "drop"}})
    assert [s.name for s in sections_at(ch, 10)] == ["b", "a"]
    assert [s.name for s in sections_at(ch, 2 * BAR)] == ["b"]


def test_event_membership_by_onset_only():
    ch = channel(
        {
            "a": {"start": "1:1", "end": "2:1", "rule": "_up12"},
            "b": {"start": "2:1", "end": "3:1", "rule": "drop"},
        }
    )
    phrase = ev(BAR - 480, 60, 62, offsets=[0, 960])  # second note sounds in bar 2
    assert next_pass(ch, [phrase], 0).events == (transposed(phrase, 12),)


def test_event_running_past_loop_point_kept_whole():
    ch = channel({"last": {"start": "16:1", "end": "17:1", "rule": "identity"}})
    phrase = ev(L - 480, 60, 62, offsets=[0, 960])
    assert next_pass(ch, [phrase], 0).events == (phrase,)


def test_fanout_two_rules():
    ch = channel({"a": whole("identity"), "b": {"start": "1:1", "end": "2:1", "rule": "_up12"}})
    chord = ev(0, 60, 64)
    assert next_pass(ch, [chord], 0).events == (chord, transposed(chord, 12))


def test_overlapping_identity_dedupes():
    ch = channel({f"s{i}": whole("identity") for i in range(5)}, max_notes=10_000)
    events = [ev(i * 10, 40 + i % 40) for i in range(300)]
    assert len(next_pass(ch, events, 0).events) == 300


def test_chord_dedupe_order_insensitive_keeps_loudest():
    ch = channel({"a": whole("identity")})
    quiet = Event(0, (Note(0, 480, 60, 0.2), Note(0, 480, 64, 0.2), Note(0, 480, 67, 0.2)))
    loud = Event(0, (Note(0, 480, 67, 0.9), Note(0, 480, 60, 0.3), Note(0, 480, 64, 0.3)))
    assert next_pass(ch, [quiet, loud], 0).events == (loud,)


def test_cap_counts_notes():
    ch = channel({"a": whole("identity")}, max_notes=10)
    events = [ev(i * 100, 60, 62, 64, 65) for i in range(3)]
    result = next_pass(ch, events, 0)
    assert result.events == tuple(events[:2])
    assert result.overflow == 1


def test_event_bigger_than_cap_dropped_not_truncated():
    ch = channel({"a": whole("identity")}, max_notes=3)
    big, small = ev(0, 60, 62, 64, 65), ev(100, 70)
    result = next_pass(ch, [big, small], 0)
    assert result.events == (small,)
    assert result.overflow == 1


def test_output_sorted_by_onset_then_notes():
    ch = channel({"a": whole("identity")})
    result = next_pass(ch, [ev(50, 70), ev(10, 80), ev(50, 60)], 0)
    assert [(e.tick, e.notes[0].midi) for e in result.events] == [(10, 80), (50, 60), (50, 70)]


def test_moved_copy_governed_by_new_section_next_pass():
    ch = channel(
        {
            "a": {"start": "1:1", "end": "2:1", "rule": "_next_bar"},
            "b": {"start": "2:1", "end": "3:1", "rule": "drop"},
        }
    )
    pass1 = next_pass(ch, [ev(100, 60)], 0).events
    assert pass1 == (ev(BAR + 100, 60),)
    assert next_pass(ch, pass1, 1).events == ()


def test_moved_copy_can_wrap_into_wrapping_section():
    ch = channel(
        {
            "last": {"start": "16:1", "end": "17:1", "rule": "_next_bar"},
            "wrap": {"start": "16:1", "end": "2:1", "rule": "identity"},
        }
    )
    pass1 = next_pass(ch, [ev(15 * BAR + 7, 60)], 0).events
    assert ev(7, 60) in pass1 and ev(15 * BAR + 7, 60) in pass1


def test_wrapping_output_tick():
    assert next_pass(channel({"a": whole("_far")}), [ev(100, 60)], 0).events == (ev(105, 60),)


def test_negative_output_tick_wraps():
    assert next_pass(channel({"a": whole("_back")}), [ev(100, 60)], 0).events == (ev(L - 100, 60),)


def test_rule_splits_event():
    phrase = ev(0, 60, 62, offsets=[0, 480])
    result = next_pass(channel({"a": whole("_split")}), [phrase], 0)
    assert result.events == (ev(0, 60), ev(480, 62))


def test_seeded_rng_deterministic():
    ch = channel({"a": whole("_random_vel")})
    first = next_pass(ch, [ev(0, 60)], 3, seed=7).events
    assert first == next_pass(ch, [ev(0, 60)], 3, seed=7).events
    assert first != next_pass(ch, [ev(0, 60)], 4, seed=7).events


def test_origin_preserved_through_identity():
    live = Event(0, (Note(0, 480, 60, 1.0),), "live:9")
    assert next_pass(channel({"a": whole("identity")}), [live], 0).events[0].origin == "live:9"
