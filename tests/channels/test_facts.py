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
    Crossed,
    Dropped,
    LogState,
    Seeded,
    Spawned,
    Transformed,
    fact_from_dict,
    fold,
    fold_line,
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
    Crossed("d", D, "deep"),
    Crossed("a/6.1@1", A.with_(id="a/6.1@1"), "deep", twin="a"),
]


@pytest.mark.parametrize("fact", FACTS, ids=lambda f: type(f).__name__)
def test_each_fact_round_trips(fact):
    assert fact_from_dict(fact.to_dict()) == fact


def test_unknown_fact_kind_raises():
    with pytest.raises(ValueError):
        fact_from_dict({"kind": "teleported", "id": "a"})


@pytest.mark.parametrize("reason", ["rule", "cap", "invalid", "error", "unsectioned", "fresh", "fork", "join", "length"])
def test_drop_reasons(reason):
    assert fact_from_dict(Dropped("a", reason).to_dict()).reason == reason


def test_unknown_drop_reason_raises():
    with pytest.raises(ValueError):
        fact_from_dict({"kind": "dropped", "id": "a", "reason": "boredom"})


def test_batch_round_trip_including_skip():
    b = Batch("main", 1, 4, 2, 9000, (), "skip", branch=0, skip_to=10)
    assert Batch.from_dict(b.to_dict()) == b
    full = Batch("main", 1, 5, 2, 9000, tuple(FACTS), "pass", branch=0)
    assert Batch.from_dict(full.to_dict()) == full


def test_unknown_batch_kind_raises():
    with pytest.raises(ValueError):
        Batch.from_dict({**Batch("m", 1, 0, 1, 0, (), "pass", branch=0).to_dict(), "kind": "maybe"})


def test_genesis_announces_seeded_at_age_plus_one_and_keeps_pending():
    g = Batch("m", 1, -1, 1, 0, (Seeded("b", B), Seeded("a", A), Seeded("d", D, pending=True)), "genesis", branch=0)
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
    out = fold(state, Batch("m", 1, 0, 1, 0, facts, "pass", branch=0))
    assert [e.id for e in out.events] == ["a", "a/1", "c", "d"]
    a, a1, c, d = out.events
    assert (a.tick, a.notes[0].midi, a.by, a.born, a.age) == (7, 61, "u1", (1, 0), 4)
    assert (a1.tick, a1.by, a1.born, a1.age, a1.origin) == (8, "u1", (1, 0), 4, "seed")
    assert (c.age, d.age, d.by) == (2, 1, "u2")
    assert out.recorded == ()


def test_pass_fold_computes_carried_contributions_too():
    out = fold(LogState((B,), (D,)), Batch("m", 1, 3, 1, 0, (), "pass", branch=0))
    assert [(e.id, e.age) for e in out.events] == [("b", 3), ("d", 1)]


def test_dropped_removes():
    out = fold(LogState((A, B), ()), Batch("m", 1, 0, 1, 0, (Dropped("a", "cap"),), "pass", branch=0))
    assert [e.id for e in out.events] == ["b"]


def test_skip_changes_nothing():
    state = LogState((A, B), (D,))
    assert fold(state, Batch("m", 1, 4, 1, 0, (), "skip", branch=0, skip_to=9)) == state


def test_closing_only_records_contributions_and_fresh_drops():
    state = LogState((A, B), ())
    facts = (Contributed("d", D, "u2", 1), Dropped("a", "fresh"))
    out = fold(state, Batch("m", 1, 4, 1, 0, facts, "closing", branch=0))
    assert out.events == (B,) and out.recorded == (D,)


def test_fact_for_unknown_event_raises():
    with pytest.raises(ValueError):
        fold(LogState((A,), ()), Batch("m", 1, 0, 1, 0, (Dropped("zz", "rule"),), "pass", branch=0))


def test_seed_ids_are_deterministic():
    evts = [ev(0), ev(5)]
    assert [e.id for e in seed_ids(evts, 3)] == ["s3.0", "s3.1"]
    assert seed_ids(evts, 3)[0].born is None


def test_contribution_ids_are_distinct_and_well_formed():
    ids = {new_contribution_id() for _ in range(1000)}
    assert len(ids) == 1000 and all(re.fullmatch(r"c\.[a-z2-7]{20}", i) for i in ids)
    assert new_contribution_id(random.Random(1)) == new_contribution_id(random.Random(1))


PASS_DICT = Batch("m", 1, 0, 1, 0, (), "pass", branch=0).to_dict()


def test_branch_round_trips():
    b = Batch("s", 1, 2, 1, 0, (), "fork", branch=1, v=3)
    assert Batch.from_dict(b.to_dict()) == b
    assert b.to_dict()["branch"] == 1 and b.to_dict()["v"] == 3


@pytest.mark.parametrize("patch", [{"v": 2}, {"v": 1}, {"v": None}, {"branch": None}])
def test_old_or_unbranched_batches_are_refused(patch):
    with pytest.raises(ValueError):
        Batch.from_dict({k: v for k, v in {**PASS_DICT, **patch}.items() if v is not None})


def batch(kind, *facts, branch=0):
    return Batch("m", 1, 0, 1, 0, tuple(facts), kind, branch=branch)


def test_crossed_adds_its_event():
    state = fold(LogState((A,), ()), batch("pass", Crossed("d", D, "deep", None)))
    assert {e.id for e in state.events} == {A.id, "d"}
    crossed = next(e for e in state.events if e.id == "d")
    assert (crossed.by, crossed.born, crossed.age) == ("u2", (1, 5), 1)


def test_crossed_under_an_id_already_alive_raises():
    with pytest.raises(ValueError):
        fold(LogState((A,), ()), batch("pass", Crossed("a", D.with_(id="a"), "deep")))


def test_fork_folds_like_pass_over_parent_state():
    facts = (
        Contributed("d", D, "u2", 1),
        Transformed("a", "join", "all", 7, (Note(0, 10, 61, 0.5),)),
        Crossed("c2", C.with_(id="c2"), "deep"),
        Dropped("b", "rule"),
    )
    parent = LogState((A, B), (D,))
    assert fold(parent, batch("fork", *facts, branch=1)) == fold(parent, batch("pass", *facts, branch=1))


def test_end_removes_only_what_its_drops_name():
    state = LogState((A, B), ())
    out = fold(state, batch("end", Contributed("d", D, "u2", 1), Dropped("a", "rule"), branch=2))
    assert out.events == (B,) and out.recorded == (D,)


@pytest.mark.parametrize("case", range(100))
def test_fold_property_fork_end_and_crossed(case):
    rng = random.Random(case)
    events = [ev(rng.randrange(0, 8) * 10, 60 + i, id=f"e{i}", age=rng.randrange(1, 5)) for i in range(rng.randrange(0, 8))]
    recorded = [ev(rng.randrange(0, 8) * 10, 70 + i, id=f"r{i}", by="u", age=0) for i in range(rng.randrange(0, 3))]
    state = LogState(tuple(events), tuple(recorded))
    heard = tuple(Contributed(e.id, e, "u", 0) for e in recorded)
    gone = {e.id for e in events if rng.random() < 0.3}
    crossed = tuple(
        Crossed(f"x{i}@1", ev(rng.randrange(0, 8) * 10, 80 + i, id=f"x{i}@1", by="v", age=2), "deep")
        for i in range(rng.randrange(0, 4))
    )
    facts = heard + tuple(Dropped(i, "rule") for i in sorted(gone)) + crossed
    as_pass = fold(state, batch("pass", *facts))
    assert fold(state, batch("fork", *facts, branch=1)) == as_pass
    ids = [e.id for e in as_pass.events]
    assert len(ids) == len(set(ids))
    assert set(ids) == {e.id for e in events + recorded if e.id not in gone} | {c.id for c in crossed}
    ends = tuple(f for f in facts if not isinstance(f, Crossed))
    assert fold(state, batch("end", *ends, branch=2)) == fold(state, batch("closing", *ends))


def test_crossed_then_cap_drop_of_the_same_id():
    x = Crossed("x@1", ev(5, id="x@1", by="v", age=2), "deep")
    out = fold(LogState((A,), ()), batch("pass", x, Dropped("x@1", "cap")))
    assert [e.id for e in out.events] == ["a"]


def test_crossed_then_transformed():
    x = Crossed("x@1", ev(5, id="x@1", by="v", age=2), "deep")
    out = fold(LogState((A,), ()), batch("pass", x, Transformed("x@1", "join", "all", 9, (Note(0, 10, 72, 0.5),))))
    crossed = next(e for e in out.events if e.id == "x@1")
    assert (crossed.tick, crossed.notes[0].midi, crossed.by, crossed.age) == (9, 72, "v", 3)


def test_crossed_id_must_match_its_event_and_from_must_be_a_string():
    with pytest.raises(ValueError):
        Crossed("x", D, "deep")
    with pytest.raises(ValueError):
        Crossed("d", D, 2)
    good = Crossed("d", D, "deep").to_dict()
    with pytest.raises(ValueError):
        fact_from_dict({**good, "id": "other"})
    with pytest.raises(ValueError):
        fact_from_dict({**good, "from": 2})
    with pytest.raises(ValueError):
        fact_from_dict({**good, "twin": 7})


def test_end_and_closing_refuse_facts_they_do_not_take():
    for kind in ("end", "closing"):
        for fact in (Transformed("a", "up", "all", 7, ()), Crossed("d", D, "deep"), Seeded("z", ev(1, id="z"))):
            with pytest.raises(ValueError):
                fold(LogState((A,), ()), batch(kind, fact, branch=2 if kind == "end" else 0))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"kind": "pass", "branch": -1},
        {"kind": "pass", "branch": True},
        {"kind": "pass", "branch": "0"},
        {"kind": "pass", "branch": 0.0},
        {"kind": "pass", "branch": 0, "v": 2},
        {"kind": "genesis", "branch": 1},
        {"kind": "fork", "branch": 0},
    ],
)
def test_batch_refuses_invalid_envelopes(kwargs):
    with pytest.raises(ValueError):
        Batch("m", 1, 0, 1, 0, (), **kwargs)
    data = {**PASS_DICT, **{k: v for k, v in kwargs.items() if k != "v"}, "v": kwargs.get("v", 3)}
    with pytest.raises(ValueError):
        Batch.from_dict(data)


def test_from_dict_takes_the_callers_fact_parser():
    class Own:
        kind = "generated"

        def __init__(self, data):
            self.data = data

        def to_dict(self):
            return self.data

    def parse(data):
        if data["kind"] == "generated":
            return Own(data)
        if data["kind"] == "dropped":  # an extended drop reason
            return Dropped(data["id"], "somewhere", data.get("rule"), data.get("section"))
        return fact_from_dict(data)

    data = {**PASS_DICT, "facts": [{"kind": "generated", "id": "g"}, {"kind": "dropped", "id": "a", "reason": "somewhere"}]}
    parsed = Batch.from_dict(data, parse)
    assert isinstance(parsed.facts[0], Own) and parsed.facts[1].reason == "somewhere"
    with pytest.raises(ValueError):  # Core's own parser still refuses both
        Batch.from_dict(data)
    with pytest.raises(ValueError):  # and the envelope checks still apply
        Batch.from_dict({**data, "v": 2}, parse)
    with pytest.raises(ValueError):
        Batch.from_dict({k: v for k, v in data.items() if k != "branch"}, parse)


def test_a_fork_ends_the_parent_line_and_every_child_folds_from_its_end_state():
    parent = [
        Batch("m", 1, -1, 1, 0, (Seeded("a", A), Seeded("b", B)), "genesis", branch=0),
        Batch("m", 1, 0, 1, 0, (Contributed("d", D, "u2", 1),), "pass", branch=0),
    ]
    end = Batch("m", 1, 1, 1, 0, (Contributed("e", ev(70, id="e", by="u3", age=0), "u3", 2), Dropped("b", "fork")), "end", branch=0)
    after_end = fold_line(LogState((), ()), parent + [end])
    assert [e.id for e in after_end.events] == [e.id for e in fold_line(LogState((), ()), parent).events if e.id != "b"]
    assert [e.id for e in after_end.recorded] == ["e"]

    # two children; one of them "keeps the parent's id": Core sees only serials, both are new lines
    first = Batch("m", 1, 1, 1, 0, (Transformed("a", "fork", "all", 3, (Note(0, 10, 61, 0.5),)),), "fork", branch=1)
    second = Batch("m", 1, 1, 1, 0, (Dropped("a", "fork"),), "fork", branch=2)
    one = fold_line(after_end, [first])
    two = fold_line(after_end, [second])
    assert fold(after_end, first) == one and fold(after_end, second) == two
    assert {e.id for e in one.events} == {"a", "d", "e"} and {e.id for e in two.events} == {"d", "e"}
    assert all(e.age == 1 + next(x for x in after_end.events + after_end.recorded if x.id == e.id).age for e in one.events)

    # the parent's line accepts nothing after its end; a child's line starts with a fork
    with pytest.raises(ValueError):
        fold_line(LogState((), ()), parent + [end, Batch("m", 1, 2, 1, 0, (), "pass", branch=0)])
    with pytest.raises(ValueError):
        fold_line(after_end, [Batch("m", 1, 2, 1, 0, (), "pass", branch=1)])
    with pytest.raises(ValueError):
        fold_line(after_end, [first, Batch("m", 1, 2, 1, 0, (), "pass", branch=2)])
