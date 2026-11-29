"""Facts, pass batches and the fold (event sourcing)"""
# pylint: disable=missing-function-docstring

import random
import re

import pytest

from magenta_rapids.channels import Event, Note
from magenta_rapids.channels.facts import (
    Batch,
    Collapsed,
    Contributed,
    Dropped,
    LogState,
    Seeded,
    Spawned,
    Transformed,
    fact_from_dict,
    fold,
    new_contribution_id,
    seed_ids,
)


def ev(tick, midi=60, **prov):
    return Event(tick, (Note(0, 10, midi, 0.5),), "seed", **prov)


A = ev(0, id="a", by="u1", born=(1, 0), age=3)
B = ev(10, id="b", age=2)
C = ev(10, 62, id="c", age=1)
D = ev(30, 64, id="d", by="u2", born=(1, 5), age=0)

FACTS = [
    Seeded("a", A),
    Seeded("d", D, pending=True),
    Contributed("d", D, "u2", 123),
    Transformed("a", "up", "all", 7, (Note(0, 10, 61, 0.5),)),
    Spawned("a/1", "a", "split", "all", 8, (Note(0, 10, 60, 0.5),)),
    Collapsed("b", "c", "identity", "all"),
    Dropped("c", "rule", "drop", "all"),
    Dropped("x", "cap"),
]


@pytest.mark.parametrize("fact", FACTS, ids=lambda f: type(f).__name__)
def test_each_fact_round_trips(fact):
    assert fact_from_dict(fact.to_dict()) == fact


def test_unknown_fact_kind_raises():
    with pytest.raises(ValueError):
        fact_from_dict({"kind": "teleported", "id": "a"})


@pytest.mark.parametrize("reason", ["rule", "cap", "invalid", "error", "unsectioned", "fresh"])
def test_drop_reasons(reason):
    assert fact_from_dict(Dropped("a", reason).to_dict()).reason == reason


def test_unknown_drop_reason_raises():
    with pytest.raises(ValueError):
        fact_from_dict({"kind": "dropped", "id": "a", "reason": "boredom"})


def test_batch_round_trip_including_skip():
    b = Batch("main", 1, 4, 2, 9000, (), "skip", skip_to=10)
    assert Batch.from_dict(b.to_dict()) == b
    full = Batch("main", 1, 5, 2, 9000, tuple(FACTS), "pass")
    assert Batch.from_dict(full.to_dict()) == full


def test_unknown_batch_kind_raises():
    with pytest.raises(ValueError):
        Batch.from_dict({**Batch("m", 1, 0, 1, 0, (), "pass").to_dict(), "kind": "maybe"})


def test_genesis_announces_seeded_at_age_plus_one_and_keeps_pending():
    g = Batch("m", 1, -1, 1, 0, (Seeded("b", B), Seeded("a", A), Seeded("d", D, pending=True)), "genesis")
    state = fold(LogState((), ()), g)
    assert [(e.id, e.age) for e in state.events] == [("a", 4), ("b", 3)]  # sorted by key()
    assert state.recorded == (D,)


def test_pass_fold_applies_each_fact_kind():
    state = LogState((A, B, C), ())
    facts = (
        Contributed("d", D, "u2", 1),
        Transformed("a", "up", "all", 7, (Note(0, 10, 61, 0.5),)),
        Spawned("a/1", "a", "split", "all", 8, (Note(0, 10, 60, 0.5),)),
        Collapsed("b", "c", "identity", "all"),
    )
    out = fold(state, Batch("m", 1, 0, 1, 0, facts, "pass"))
    assert [e.id for e in out.events] == ["a", "a/1", "c", "d"]
    a, a1, c, d = out.events
    assert (a.tick, a.notes[0].midi, a.by, a.born, a.age) == (7, 61, "u1", (1, 0), 4)
    assert (a1.tick, a1.by, a1.born, a1.age, a1.origin) == (8, "u1", (1, 0), 4, "seed")
    assert (c.age, d.age, d.by) == (2, 1, "u2")
    assert out.recorded == ()


def test_pass_fold_computes_carried_contributions_too():
    out = fold(LogState((B,), (D,)), Batch("m", 1, 3, 1, 0, (), "pass"))
    assert [(e.id, e.age) for e in out.events] == [("b", 3), ("d", 1)]


def test_dropped_removes():
    out = fold(LogState((A, B), ()), Batch("m", 1, 0, 1, 0, (Dropped("a", "cap"),), "pass"))
    assert [e.id for e in out.events] == ["b"]


def test_skip_changes_nothing():
    state = LogState((A, B), (D,))
    assert fold(state, Batch("m", 1, 4, 1, 0, (), "skip", skip_to=9)) == state


def test_closing_only_records_contributions_and_fresh_drops():
    state = LogState((A, B), ())
    facts = (Contributed("d", D, "u2", 1), Dropped("a", "fresh"))
    out = fold(state, Batch("m", 1, 4, 1, 0, facts, "closing"))
    assert out.events == (B,) and out.recorded == (D,)


def test_fact_for_unknown_event_raises():
    with pytest.raises(ValueError):
        fold(LogState((A,), ()), Batch("m", 1, 0, 1, 0, (Dropped("zz", "rule"),), "pass"))


def test_seed_ids_are_deterministic():
    evts = [ev(0), ev(5)]
    assert [e.id for e in seed_ids(evts, 3)] == ["s3.0", "s3.1"]
    assert seed_ids(evts, 3)[0].born is None


def test_contribution_ids_are_distinct_and_well_formed():
    ids = {new_contribution_id() for _ in range(1000)}
    assert len(ids) == 1000 and all(re.fullmatch(r"c\.[a-z2-7]{20}", i) for i in ids)
    assert new_contribution_id(random.Random(1)) == new_contribution_id(random.Random(1))
