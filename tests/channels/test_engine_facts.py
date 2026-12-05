"""next_pass emits facts, and folding them reproduces it exactly"""
# pylint: disable=missing-function-docstring,unused-argument,redefined-outer-name

import random

import pytest

from magenta_rapids.channels import Event, Note, load_channel, next_pass, register_rule
from magenta_rapids.channels import rules as rules_module
from magenta_rapids.channels.facts import (
    Batch,
    Collapsed,
    Contributed,
    Dropped,
    LogState,
    Spawned,
    Transformed,
    fold,
)

BAR = 1920
BARS = 4
L = BARS * BAR


def note(midi, vel=0.5, dur=100):
    return Note(0, dur, midi, vel)


def ev(tick, midi=60, vel=0.5, **prov):
    return Event(tick, (note(midi, vel),), "seed", **prov)


@pytest.fixture(autouse=True)
def test_rules():
    before = dict(rules_module._REGISTRY)  # pylint: disable=protected-access

    @register_rule("_split2")
    def split2(event, section, pass_no, rng):
        return [event, Event(event.tick + 1, event.notes, event.origin)]

    @register_rule("_up")
    def up(event, section, pass_no, rng):
        return [Event(event.tick, tuple(note(n.midi + 1, n.velocity) for n in event.notes))]

    @register_rule("_raise")
    def raise_(event, section, pass_no, rng):
        raise RuntimeError("boom")

    @register_rule("_bad")
    def bad(event, section, pass_no, rng):
        return ["not an event"]

    @register_rule("_wild")
    def wild(event, section, pass_no, rng):  # anything, deterministically from rng
        out = []
        for _ in range(rng.randrange(0, 3)):
            out.append(
                Event(
                    (event.tick + rng.randrange(0, 3) * 240) % L,
                    tuple(note(60 + rng.randrange(0, 3), rng.choice([0.3, 0.8])) for _ in range(1 + rng.randrange(0, 2))),
                )
            )
        return out

    yield
    rules_module._REGISTRY.clear()  # pylint: disable=protected-access
    rules_module._REGISTRY.update(before)  # pylint: disable=protected-access


def channel(sections, cap=None):
    data = {
        "slug": "t",
        "title": "T",
        "tempo": 120,
        "meter": "4/4",
        "length": BARS,
        "sections": {
            name: {"start": start, "end": end, "rule": rule} for name, (start, end, rule) in sections.items()
        },
    }
    if cap is not None:
        data["limits"] = {"max_notes_per_pass": cap}
    return load_channel(data)


ALL = {"all": ("1:1", f"{BARS + 1}:1", "identity")}


def test_identity_emits_no_facts():
    result = next_pass(channel(ALL), [ev(0, id="a", age=2)], 0)
    assert result.facts == ()
    assert [(e.id, e.age) for e in result.events] == [("a", 3)]


def test_transform_is_a_fact_and_keeps_provenance():
    ch = channel({"all": ("1:1", f"{BARS + 1}:1", "_up")})
    result = next_pass(ch, [ev(0, id="a", by="u", born=(1, 2), age=1)], 0)
    assert result.facts == (Transformed("a", "_up", "all", 0, (note(61),)),)
    [out] = result.events
    assert (out.id, out.by, out.born, out.age, out.origin, out.notes) == ("a", "u", (1, 2), 2, "seed", (note(61),))


def test_split_spawns_numbered_children():
    ch = channel({"all": ("1:1", f"{BARS + 1}:1", "_split2")})
    result = next_pass(ch, [ev(0, id="a", by="u", age=1)], 0)
    assert result.facts == (Spawned("a/1.1", "a", "_split2", "all", 1, (note(60),)),)
    assert [(e.id, e.by, e.age) for e in result.events] == [("a", "u", 2), ("a/1.1", "u", 2)]


def test_drop_outcomes_have_reasons():
    ch = channel(
        {
            "drop": ("1:1", "2:1", "drop"),
            "raise": ("2:1", "3:1", "_raise"),
            "bad": ("3:1", "4:1", "_bad"),
        }
    )
    events = [ev(0, id="d"), ev(BAR, id="r"), ev(2 * BAR, id="b"), ev(3 * BAR, id="u")]
    result = next_pass(ch, events, 0)
    assert result.facts == (
        Dropped("d", "rule", "drop", "drop"),
        Dropped("r", "error", "_raise", "raise"),
        Dropped("b", "invalid", "_bad", "bad"),
        Dropped("u", "unsectioned"),
    )
    assert result.events == ()


def test_collapse_names_the_louder_winner():
    result = next_pass(channel(ALL), [ev(0, vel=0.3, id="quiet"), ev(0, vel=0.9, id="loud")], 0)
    assert result.facts == (Collapsed("quiet", "loud", "identity", "all"),)
    assert [e.id for e in result.events] == ["loud"]


def test_collapse_tie_keeps_the_lower_id():
    result = next_pass(channel(ALL), [ev(0, id="b"), ev(0, id="a")], 0)
    assert result.facts == (Collapsed("b", "a", "identity", "all"),)
    assert [e.id for e in result.events] == ["a"]


def test_cap_drops_are_facts():
    result = next_pass(channel(ALL, cap=1), [ev(0, id="a"), ev(10, id="b")], 0)
    assert result.facts == (Dropped("b", "cap"),)
    assert [e.id for e in result.events] == ["a"]


def test_two_sections_number_children_across_sections():
    ch = channel({"one": ("1:1", "2:1", "_up"), "two": ("1:1", "2:1", "_split2")})
    result = next_pass(ch, [ev(0, id="a")], 0)
    assert [type(f).__name__ for f in result.facts] == ["Transformed", "Spawned", "Spawned"]
    assert [f.id for f in result.facts] == ["a", "a/1.1", "a/1.2"]


@pytest.mark.parametrize("case", range(20))
def test_ids_stay_unique_and_fold_holds_across_many_passes(case):
    """A child id names the pass it was born on: the same parent splitting again on a
    later pass must not reuse an id still alive."""
    rng = random.Random(case)
    ch = channel({"all": ("1:1", f"{BARS + 1}:1", rng.choice(["_split2", "_wild"]))}, cap=64)
    events = (ev(rng.randrange(0, L // 240) * 240, id="a"), ev(480, 62, id="b"))
    state = LogState(events, ())
    for pass_no in range(30):
        result = next_pass(ch, state.events, pass_no)
        ids = [e.id for e in result.events]
        assert len(ids) == len(set(ids)), f"duplicate ids on pass {pass_no + 1}: {ids}"
        state = fold(state, Batch("t", 1, pass_no, 1, 0, result.facts, "pass", branch=0))
        assert state.events == result.events


RULES = ["identity", "drop", "_split2", "_up", "_wild", "_raise", "_bad"]


def random_case(rng):
    sections = {}
    for bar in range(1, BARS + 1):
        if rng.random() < 0.85:  # some bars stay unsectioned
            sections[f"b{bar}"] = (f"{bar}:1", f"{bar + 1}:1", rng.choice(RULES))
        if rng.random() < 0.3:  # and some overlap
            sections[f"o{bar}"] = (f"{bar}:1", f"{bar + 1}:1", rng.choice(RULES))
    if not sections:
        sections["b1"] = ("1:1", "2:1", "identity")
    ch = channel(sections, cap=rng.choice([None, 3, 8]))

    def random_event(eid, contribution):
        return Event(
            rng.randrange(0, L // 240) * 240,
            tuple(note(60 + rng.randrange(0, 3), rng.choice([0.3, 0.5, 0.8])) for _ in range(1 + rng.randrange(0, 2))),
            "contribution" if contribution else "seed",
            id=eid,
            by=f"u{rng.randrange(3)}" if contribution or rng.random() < 0.3 else None,
            born=(1, rng.randrange(5)),
            age=0 if contribution else rng.randrange(1, 6),
        )

    events = [random_event(f"e{i}", False) for i in range(rng.randrange(0, 12))]
    recorded = [random_event(f"c{i}", True) for i in range(rng.randrange(0, 5))]
    return ch, events, recorded


@pytest.mark.parametrize("case", range(300))
def test_fold_reproduces_next_pass_exactly(case):
    rng = random.Random(case)
    ch, events, recorded = random_case(rng)
    pass_no = rng.randrange(0, 50)
    result = next_pass(ch, events + recorded, pass_no)
    heard = tuple(Contributed(e.id, e, e.by, 0) for e in recorded)
    batch = Batch("t", 1, pass_no, 1, 0, heard + result.facts, "pass", branch=0)
    assert fold(LogState(tuple(events), ()), batch).events == result.events
