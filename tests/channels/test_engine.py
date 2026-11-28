"""Tests for next_pass: fan-out, moves, dedupe, cap and invalid outputs"""
# pylint: disable=missing-function-docstring,unused-argument,redefined-outer-name

import pytest

from magenta_rapids.channels import Note, PassResult, load_channel, next_pass, register_rule, sections_at
from magenta_rapids.channels import rules as rules_module

BAR = 1920
L = 16 * BAR


@pytest.fixture(autouse=True)
def test_rules():
    before = dict(rules_module._REGISTRY)  # pylint: disable=protected-access

    @register_rule("_up12")
    def up12(note, section, pass_no, rng):
        return [Note(note.tick, note.duration_ticks, note.midi + 12, note.velocity)]

    @register_rule("_next_bar")
    def next_bar(note, section, pass_no, rng):
        return [Note(note.tick + BAR, note.duration_ticks, note.midi, note.velocity)]

    @register_rule("_far")
    def far(note, section, pass_no, rng):
        return [Note(note.tick + L + 5, note.duration_ticks, note.midi, note.velocity)]

    @register_rule("_bad")
    def bad(note, section, pass_no, rng):
        return [Note(note.tick, note.duration_ticks, 200, note.velocity), note]

    @register_rule("_random_vel")
    def random_vel(note, section, pass_no, rng):
        return [Note(note.tick, note.duration_ticks, note.midi, rng.random())]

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


def n(tick, midi=60, vel=1.0):
    return Note(tick, 480, midi, vel)


def test_note_in_no_section_disappears():
    ch = channel({"a": {"start": "1:1", "end": "2:1", "rule": "identity"}})
    assert next_pass(ch, [n(5 * BAR)], 0).notes == ()


def test_empty_channel_stays_empty():
    assert next_pass(channel({}), [n(0), n(BAR)], 0) == PassResult((), 0, 0)


def test_identity_repeats():
    assert next_pass(channel({"a": whole("identity")}), [n(100)], 0).notes == (n(100),)


def test_sections_at_in_spec_order():
    ch = channel({"b": whole("identity"), "a": {"start": "1:1", "end": "2:1", "rule": "drop"}})
    assert [s.name for s in sections_at(ch, 10)] == ["b", "a"]
    assert [s.name for s in sections_at(ch, 2 * BAR)] == ["b"]


def test_fanout_two_rules():
    ch = channel({"a": whole("identity"), "b": {"start": "1:1", "end": "2:1", "rule": "_up12"}})
    assert next_pass(ch, [n(0, 60)], 0).notes == (n(0, 60), n(0, 72))


def test_overlapping_identity_dedupes():
    ch = channel({f"s{i}": whole("identity") for i in range(5)}, max_notes=10_000)
    notes = [n(i * 10, 40 + i % 40) for i in range(300)]
    assert len(next_pass(ch, notes, 0).notes) == 300


def test_dedupe_keeps_highest_velocity():
    ch = channel({"a": whole("identity")})
    assert next_pass(ch, [n(0, 60, 0.2), n(0, 60, 0.9), n(0, 60, 0.5)], 0).notes == (n(0, 60, 0.9),)


def test_cap_keeps_earliest_and_reports_overflow():
    ch = channel({f"s{i}": whole("identity") for i in range(5)}, max_notes=100)
    notes = [n(i * 10, 60) for i in range(300)]
    result = next_pass(ch, list(reversed(notes)), 0)
    assert result.notes == tuple(notes[:100])
    assert result.overflow == 200


def test_output_sorted_by_tick_then_midi():
    ch = channel({"a": whole("identity")})
    result = next_pass(ch, [n(50, 70), n(10, 80), n(50, 60)], 0)
    assert [(x.tick, x.midi) for x in result.notes] == [(10, 80), (50, 60), (50, 70)]


def test_moved_copy_governed_by_new_section_next_pass():
    ch = channel(
        {
            "a": {"start": "1:1", "end": "2:1", "rule": "_next_bar"},
            "b": {"start": "2:1", "end": "3:1", "rule": "drop"},
        }
    )
    pass1 = next_pass(ch, [n(100)], 0).notes
    assert pass1 == (n(BAR + 100),)
    assert next_pass(ch, pass1, 1).notes == ()


def test_moved_copy_can_wrap_into_wrapping_section():
    ch = channel(
        {
            "last": {"start": "16:1", "end": "17:1", "rule": "_next_bar"},
            "wrap": {"start": "16:1", "end": "2:1", "rule": "identity"},
        }
    )
    pass1 = next_pass(ch, [n(15 * BAR + 7)], 0).notes
    assert n(7) in pass1 and n(15 * BAR + 7) in pass1


def test_wrapping_output_tick():
    ch = channel({"a": whole("_far")})
    assert next_pass(ch, [n(100)], 0).notes == (n(105),)


def test_negative_output_tick_wraps():
    @register_rule("_back")
    def back(note, section, pass_no, rng):
        return [Note(note.tick - 200, note.duration_ticks, note.midi, note.velocity)]

    assert next_pass(channel({"a": whole("_back")}), [n(100)], 0).notes == (n(L - 100),)


def test_invalid_outputs_counted_not_raised():
    result = next_pass(channel({"a": whole("_bad")}), [n(0)], 0)
    assert result.invalid == 1
    assert result.notes == (n(0),)


def test_seeded_rng_deterministic():
    ch = channel({"a": whole("_random_vel")})
    first = next_pass(ch, [n(0)], 3, seed=7).notes
    assert first == next_pass(ch, [n(0)], 3, seed=7).notes
    assert first != next_pass(ch, [n(0)], 4, seed=7).notes


def test_origin_preserved_through_identity():
    live = Note(0, 480, 60, 1.0, "live:9")
    assert next_pass(channel({"a": whole("identity")}), [live], 0).notes[0].origin == "live:9"
