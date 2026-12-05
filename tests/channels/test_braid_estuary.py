"""The Estuary golden fixture, folded by Core: every line of every path reproduces what it heard."""
# pylint: disable=missing-function-docstring

import hashlib
import json
from pathlib import Path

import pytest

from magenta_rapids.channels import Event
from magenta_rapids.channels.facts import Batch, LogState, fold

ROOT = Path(__file__).parent / "fixtures" / "braids"

#: variant -> sha256 over (relative path, NUL, bytes, NUL) of every file under expected/, sorted.
#: The engine fixture and the realtime copy must stay byte-identical.
DIGESTS = {
    "estuary": "71b1b25e06d0ac31ca884dad893bf29e273ae1508145fac9c92ede0a7017f6e8",
    "estuary-light": "ac5c6189265776437a4655c11e90f95a6b389c2b3d199a5b79de3e81c80e56a1",
    "estuary-below/stay": "668533be4a3b656fe9635e0dbf5f9078a514a5b8f2e4a7ca0bfb017f6cd5944f",
    "estuary-below/shore": "7cd34f66cd369d123bd0cb4f4fd494d4048f1de61263d43aab1feb52e543d863",
}

#: Fact kinds that only the studio engine or the conductor write. Core's fold skips them,
#: so the Core view drops them before parsing. Every other kind must parse as a Core fact.
STUDIO_ONLY_KINDS = frozenset(
    {
        "cue", "signals",  # the audience: cues and per-pass counts
        "moved", "notified", "held", "refused", "light",  # the conductor's
        "branch", "forked", "joined", "ended",  # the braid's structure
        "merged", "generated", "state", "transition",  # the studio engine's
        "scene",  # the conductor's genesis fact
    }
)

VARIANTS = list(DIGESTS)


def digest(directory: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(directory.rglob("*.json")):
        h.update(f.relative_to(directory).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def load_lines(variant):
    """{serial: {pass_no: raw batch dict}}, with the genesis at -1."""
    lines = {}
    for path in sorted((ROOT / variant / "expected").glob("*/*.json")):
        raw = json.loads(path.read_text())
        assert path.stem == ("genesis" if raw["pass_no"] == -1 else str(raw["pass_no"]))
        assert int(path.parent.name) == raw["branch"]
        lines.setdefault(raw["branch"], {})[raw["pass_no"]] = raw
    return lines


def core_view(raw):
    return Batch.from_dict({**raw, "facts": [f for f in raw["facts"] if f["kind"] not in STUDIO_ONLY_KINDS]})


def fold_line(batches, state):
    """Fold one line from `state`; yield (batch's pass_no, batch, state after it) for each batch."""
    for pass_no in sorted(batches):
        batch = core_view(batches[pass_no])
        state = fold(state, batch)
        yield pass_no, batch, state


def by_id(events):
    return {e.id: e for e in events}


@pytest.mark.parametrize("variant", VARIANTS)
def test_copy_is_the_pinned_one(variant):
    assert digest(ROOT / variant / "expected") == DIGESTS[variant]


@pytest.mark.parametrize("variant", VARIANTS)
def test_every_batch_parses_in_the_core_view_and_round_trips(variant):
    for batches in load_lines(variant).values():
        for raw in batches.values():
            batch = core_view(raw)
            assert batch.branch == raw["branch"] and batch.v == 3
            assert Batch.from_dict(batch.to_dict()) == batch


@pytest.mark.parametrize("variant", VARIANTS)
def test_folding_each_line_reproduces_what_it_heard(variant):
    lines = load_lines(variant)
    heard = json.loads((ROOT / variant / "expected" / "heard.json").read_text())["passes"]
    serial_of = {"main": 0}
    states_at_batch = {}  # (serial, pass_no) -> state after that batch
    checked = {}
    ended = []  # (state left when a source's line ended, destination branch id, join id)
    for serial in sorted(lines):
        batches = lines[serial]
        first = batches[min(batches)]
        if serial == 0:
            assert first["kind"] == "genesis"
            state = LogState((), ())
        else:
            assert first["kind"] == "fork"
            branch_fact = next(f for f in first["facts"] if f["kind"] == "branch")
            assert branch_fact["serial"] == serial
            serial_of[branch_fact["id"]] = serial
            state = states_at_batch[(serial_of[branch_fact["parent"]], first["pass_no"])]
        for pass_no, batch, state in fold_line(batches, state):
            states_at_batch[(serial, pass_no)] = state
            for fact in (f for f in batches[pass_no]["facts"] if f["kind"] == "ended"):
                ended.append((state, fact["into"], fact["join"]))
            if batch.kind in ("end", "closing"):
                continue
            expected = heard[str(serial)][str(pass_no + 1)]
            want = by_id(Event.from_dict(e) for e in expected)
            assert by_id(state.events) == want, f"line {serial}, pass {pass_no + 1}"
            assert len(state.events) == len(want)
            checked.setdefault(serial, set()).add(pass_no + 1)
    # What an `end` leaves behind lives on in the destination's join pass: its drops took
    # away exactly what the join did not carry over.
    for state, into, join in ended:
        dest = lines[serial_of[into]]
        join_batch = next(
            raw for raw in dest.values() if any(f["kind"] == "joined" and f["id"] == join for f in raw["facts"])
        )
        alive = {e["id"] for e in heard[str(serial_of[into])][str(join_batch["pass_no"] + 1)]}
        left = {e.id for e in state.events + state.recorded}
        assert left <= alive, f"{join}: {sorted(left - alive)} left after the end but not alive in {into}"
    assert (len(ended) > 0) == (variant in ("estuary", "estuary-light"))
    # nothing in heard.json went unchecked
    assert {int(s): {int(p) for p in ps} for s, ps in heard.items()} == checked


def test_estuary_join_crosses_and_ends_what_the_spec_says():
    lines = load_lines("estuary")
    shore5 = core_view(lines[1][5])
    crossed = {f.id: f for f in shore5.facts if f.kind == "crossed"}
    assert set(crossed) == {"c.4.0@2", "s1.2/6.1@1"}
    assert crossed["s1.2/6.1@1"].twin == "s1.2" and crossed["c.4.0@2"].twin is None
    assert {f.from_branch for f in crossed.values()} == {"deep"}
    deep_end = core_view(lines[2][5])
    assert deep_end.kind == "end"
    assert [(f.id, f.reason) for f in deep_end.facts if f.kind == "dropped"] == [("c.4.1@2", "join")]
