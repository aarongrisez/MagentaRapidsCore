"""Event sourcing for channels: facts, pass batches and the fold.

A channel's log is a sequence of batches, one per pass. Each batch holds the facts
that explain how the next pass came to be: which contributions were heard, and what
the rules did to each event. Facts record outcomes (the notes after a transform,
which rule dropped what), never instructions, so replaying a log never re-runs a
rule and stays correct when rules or this library change.

An event that a pass leaves unchanged gets no fact: absence means "carried".

`fold(state, batch)` applies one batch. Folding a channel's batches from its
genesis reproduces exactly the events `next_pass` announced, provenance included.
"""

import base64
import os
import random
from dataclasses import dataclass
from typing import Any, Callable, ClassVar, Dict, List, Literal, Mapping, Optional, Sequence, Tuple, Union

from .model import Event, Note

# `fork`, `join` and `length` are braid reasons. The spec (section 17) leaves DROP_REASONS
# alone and lets the studio engine extend it; Core takes them deliberately, so that its
# own fold of a braided log can parse every drop the log holds.
DROP_REASONS = frozenset(
    {"rule", "cap", "invalid", "error", "unsectioned", "fresh", "fork", "join", "length"}
)
BATCH_KINDS = frozenset({"genesis", "pass", "closing", "skip", "fork", "end"})
BatchKind = Literal["genesis", "pass", "closing", "skip", "fork", "end"]
BATCH_VERSION = 3


def _notes(data: Sequence[Mapping[str, Any]]) -> Tuple[Note, ...]:
    return tuple(Note.from_dict(n) for n in data)


@dataclass(frozen=True)
class Seeded:
    """The event starts living at this batch (an epoch's genesis).

    pending: a contribution heard but not yet computed (carried over a version
    switch); it re-enters as recorded, not as an announced event.
    """

    kind: ClassVar[str] = "seeded"
    id: str  # pylint: disable=invalid-name
    event: Event
    pending: bool = False

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "id": self.id,
            "event": self.event.to_dict(),
            "pending": self.pending,
        }


@dataclass(frozen=True)
class Contributed:
    """A listener played it during this pass (`at`: server ms)."""

    kind: ClassVar[str] = "contributed"
    id: str  # pylint: disable=invalid-name
    event: Event
    by: str
    at: int

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "id": self.id,
            "event": self.event.to_dict(),
            "by": self.by,
            "at": self.at,
        }


@dataclass(frozen=True)
class Transformed:
    """A rule changed its onset and/or notes."""

    kind: ClassVar[str] = "transformed"
    id: str  # pylint: disable=invalid-name
    rule: str
    section: str
    tick: int
    notes: Tuple[Note, ...]

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "id": self.id,
            "rule": self.rule,
            "section": self.section,
            "tick": self.tick,
            "notes": [n.to_dict() for n in self.notes],
        }


@dataclass(frozen=True)
class Spawned:  # pylint: disable=too-many-instance-attributes
    """A rule produced an extra event from `parent` (it inherits the parent's provenance)."""

    kind: ClassVar[str] = "spawned"
    id: str  # pylint: disable=invalid-name
    parent: str
    rule: str
    section: str
    tick: int
    notes: Tuple[Note, ...]

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "id": self.id,
            "parent": self.parent,
            "rule": self.rule,
            "section": self.section,
            "tick": self.tick,
            "notes": [n.to_dict() for n in self.notes],
        }


@dataclass(frozen=True)
class Collapsed:
    """Identical (same key()) to `into` at the same moment; the louder one was kept."""

    kind: ClassVar[str] = "collapsed"
    id: str  # pylint: disable=invalid-name
    into: str
    rule: Optional[str] = None
    section: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "id": self.id,
            "into": self.into,
            "rule": self.rule,
            "section": self.section,
        }


@dataclass(frozen=True)
class Dropped:
    """It stops living (see DROP_REASONS)."""

    kind: ClassVar[str] = "dropped"
    id: str  # pylint: disable=invalid-name
    reason: str
    rule: Optional[str] = None
    section: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "id": self.id,
            "reason": self.reason,
            "rule": self.rule,
            "section": self.section,
        }


@dataclass(frozen=True)
class Crossed:
    """An event starts living in this branch, brought in by a join.

    `event.id` is always equal to `id`: the id it lives under here. For the extra
    version of `differs: both`, the event carries the new id and `twin` names the id
    of its other version. `from_branch` is the source's branch id (a string such as
    "deep"), not its serial. The event keeps its own provenance and age.
    """

    kind: ClassVar[str] = "crossed"
    id: str  # pylint: disable=invalid-name
    event: Event
    from_branch: str
    twin: Optional[str] = None

    def __post_init__(self) -> None:
        if self.event.id != self.id:
            raise ValueError(f"crossed event id {self.event.id!r} differs from fact id {self.id!r}")
        if not isinstance(self.from_branch, str):
            raise ValueError(f"crossed `from` must be a branch id string, not {self.from_branch!r}")
        if self.twin is not None and not isinstance(self.twin, str):
            raise ValueError(f"crossed `twin` must be an id string or null, not {self.twin!r}")

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "id": self.id,
            "event": self.event.to_dict(),
            "from": self.from_branch,
            "twin": self.twin,
        }


Fact = Union[Seeded, Contributed, Transformed, Spawned, Collapsed, Dropped, Crossed]


def fact_from_dict(data: Mapping[str, Any]) -> Fact:  # pylint: disable=too-many-return-statements
    """Parse one fact; ValueError for an unknown kind or drop reason."""
    kind, fid = data.get("kind"), str(data["id"])
    if kind == "seeded":
        return Seeded(fid, Event.from_dict(data["event"]), bool(data.get("pending", False)))
    if kind == "contributed":
        return Contributed(fid, Event.from_dict(data["event"]), str(data["by"]), int(data["at"]))
    if kind == "transformed":
        return Transformed(
            fid, str(data["rule"]), str(data["section"]), int(data["tick"]), _notes(data["notes"])
        )
    if kind == "spawned":
        return Spawned(
            fid,
            str(data["parent"]),
            str(data["rule"]),
            str(data["section"]),
            int(data["tick"]),
            _notes(data["notes"]),
        )
    if kind == "collapsed":
        return Collapsed(fid, str(data["into"]), data.get("rule"), data.get("section"))
    if kind == "dropped":
        if data.get("reason") not in DROP_REASONS:
            raise ValueError(f"unknown drop reason {data.get('reason')!r}")
        return Dropped(fid, str(data["reason"]), data.get("rule"), data.get("section"))
    if kind == "crossed":
        return Crossed(fid, Event.from_dict(data["event"]), data["from"], data.get("twin"))
    raise ValueError(f"unknown fact kind {kind!r}")


@dataclass(frozen=True)
class Batch:  # pylint: disable=too-many-instance-attributes
    """What one cutoff appends to a channel's log.

    pass_no is the pass being closed (-1 for an epoch's genesis). A skip batch
    covers passes pass_no .. skip_to - 1 that were never computed (an outage).

    branch is the serial of the line the batch belongs to (an int >= 0; 0 for the root).
    A `fork` batch is a child line's first batch (branch >= 1); an `end` batch is a
    line's last. `genesis` is only the root's. `v` is always 3.
    """

    slug: str
    epoch: int
    pass_no: int
    version: int
    starts_at: int
    facts: Tuple[Fact, ...]
    kind: BatchKind
    branch: int
    skip_to: Optional[int] = None
    v: int = BATCH_VERSION

    def __post_init__(self) -> None:
        if self.v != BATCH_VERSION:
            raise ValueError(f"unsupported batch version {self.v!r}")
        if not isinstance(self.branch, int) or isinstance(self.branch, bool) or self.branch < 0:
            raise ValueError(f"branch must be an int >= 0, not {self.branch!r}")
        if self.kind == "genesis" and self.branch != 0:
            raise ValueError("a genesis batch belongs to branch 0")
        if self.kind == "fork" and self.branch < 1:
            raise ValueError("a fork batch starts a child line: its branch is 1 or more")

    def to_dict(self) -> dict:
        return {
            "v": self.v,
            "branch": self.branch,
            "slug": self.slug,
            "epoch": self.epoch,
            "pass_no": self.pass_no,
            "version": self.version,
            "starts_at": self.starts_at,
            "kind": self.kind,
            "skip_to": self.skip_to,
            "facts": [f.to_dict() for f in self.facts],
        }

    @classmethod
    def from_dict(
        cls, data: Mapping[str, Any], parse_fact: Optional[Callable[[Mapping[str, Any]], Any]] = None
    ) -> "Batch":
        """Parse a batch; ValueError for an unknown kind, a malformed skip, or any
        batch that is not v 3 with a valid branch.

        parse_fact parses each fact (default: `fact_from_dict`). A caller with facts of
        its own, such as the studio engine, passes a parser that knows them and keeps
        this method's envelope checks.
        """
        parse_fact = parse_fact or fact_from_dict
        if data.get("v") != BATCH_VERSION:
            raise ValueError(f"unsupported batch version {data.get('v')!r}")
        branch = data.get("branch")
        if not isinstance(branch, int) or isinstance(branch, bool):
            raise ValueError(f"a batch needs an integer branch, not {branch!r}")
        kind = data.get("kind")
        if kind not in BATCH_KINDS:
            raise ValueError(f"unknown batch kind {kind!r}")
        skip_to = data.get("skip_to")
        if (kind == "skip") != (skip_to is not None):
            raise ValueError("skip_to is required for a skip batch, and only for one")
        batch = cls(
            slug=str(data["slug"]),
            epoch=int(data["epoch"]),
            pass_no=int(data["pass_no"]),
            version=int(data["version"]),
            starts_at=int(data["starts_at"]),
            facts=tuple(parse_fact(f) for f in data.get("facts", [])),
            kind=kind,
            branch=branch,
            skip_to=int(skip_to) if skip_to is not None else None,
            v=BATCH_VERSION,
        )
        if batch.skip_to is not None and batch.skip_to <= batch.pass_no:
            raise ValueError("skip_to must be after pass_no")
        return batch


@dataclass(frozen=True)
class LogState:
    """The announced events of the current pass, and contributions heard but not yet computed."""

    events: Tuple[Event, ...]
    recorded: Tuple[Event, ...]


def _announce(events: Sequence[Event]) -> Tuple[Event, ...]:
    return tuple(sorted((e.with_(age=e.age + 1) for e in events), key=Event.key))


def _without(events: Sequence[Event], gone: set) -> Tuple[Event, ...]:
    return tuple(e for e in events if e.id not in gone)


def fold(state: LogState, batch: Batch) -> LogState:
    """Apply one batch (pure). ValueError for a fact about an event that isn't there,
    or for a kind of fact the batch does not take.

    `fork` folds like `pass`, from the state the parent's line ended in (see the module
    docstring). `end` folds like `closing`: it takes only `contributed` and `dropped`
    facts. A `crossed` event is added to the pass it is in, and can be transformed or
    dropped by later facts of the same batch.
    """
    if batch.kind == "skip":
        return state
    if batch.kind == "genesis":
        seeded = [f for f in batch.facts if isinstance(f, Seeded)]
        return LogState(
            _announce([f.event for f in seeded if not f.pending]),
            tuple(f.event for f in seeded if f.pending),
        )
    heard = tuple(f.event for f in batch.facts if isinstance(f, Contributed))
    if batch.kind in ("closing", "end"):
        for fact in batch.facts:
            if not isinstance(fact, (Contributed, Dropped)):
                raise ValueError(f"{fact.kind} fact in a {batch.kind} batch")
        gone = {f.id for f in batch.facts if isinstance(f, Dropped)}
        return LogState(_without(state.events, gone), _without(state.recorded + heard, gone))
    inputs: Dict[str, Event] = {}
    for event in state.events + state.recorded + heard:
        inputs[event.id] = event
    current: Dict[str, Event] = dict(inputs)
    for fact in batch.facts:
        if isinstance(fact, Contributed):
            continue
        if isinstance(fact, Transformed):
            _need(current, fact.id)
            current[fact.id] = current[fact.id].with_(tick=fact.tick, notes=fact.notes)
        elif isinstance(fact, Spawned):
            parent = _need(inputs, fact.parent)
            current[fact.id] = parent.with_(id=fact.id, tick=fact.tick, notes=fact.notes)
        elif isinstance(fact, Crossed):
            if fact.id in current:
                raise ValueError(f"crossed event {fact.id!r} already lives here")
            current[fact.id] = fact.event
        elif isinstance(fact, (Collapsed, Dropped)):
            _need(current, fact.id)
            del current[fact.id]
        else:
            raise ValueError(f"{fact.kind} fact in a {batch.kind} batch")
    return LogState(_announce(list(current.values())), ())


def fold_line(base: LogState, batches: Sequence[Batch]) -> LogState:
    """Fold one branch's whole line of batches (pure) and check its shape.

    base is the state the line starts from: ignored for the root's line, which starts
    with its `genesis`; for a child's line, the parent's state after its `end` batch.
    ValueError if the first batch is not a `genesis` (root) or `fork`, if a batch
    belongs to another branch, or if anything follows an `end`.
    """
    if not batches:
        return base
    first = batches[0]
    if first.kind not in ("genesis", "fork"):
        raise ValueError(f"a line starts with genesis or fork, not {first.kind}")
    state = LogState((), ()) if first.kind == "genesis" else base
    for index, batch in enumerate(batches):
        if batch.branch != first.branch:
            raise ValueError(f"batch of branch {batch.branch} in the line of branch {first.branch}")
        if index and batches[index - 1].kind == "end":
            raise ValueError(f"a {batch.kind} batch follows the end of branch {batch.branch}")
        state = fold(state, batch)
    return state


def _need(events: Mapping[str, Event], fid: str) -> Event:
    if fid not in events:
        raise ValueError(f"fact about unknown event {fid!r}")
    return events[fid]


def seed_ids(events: Sequence[Event], version: int) -> Tuple[Event, ...]:
    """Give a bundle's seed events their deterministic ids: s<version>.<n> in order."""
    return tuple(e.with_(id=f"s{version}.{n}") for n, e in enumerate(events))


def new_contribution_id(rng: Optional[random.Random] = None) -> str:
    """A fresh contribution id: "c." + 96 random bits in lowercase base32."""
    raw = rng.randbytes(12) if rng is not None else os.urandom(12)
    return "c." + base64.b32encode(raw).decode().rstrip("=").lower()


__all__: List[str] = [
    "BATCH_KINDS",
    "BATCH_VERSION",
    "DROP_REASONS",
    "Batch",
    "Collapsed",
    "Contributed",
    "Crossed",
    "Dropped",
    "Fact",
    "LogState",
    "Seeded",
    "Spawned",
    "Transformed",
    "fact_from_dict",
    "fold",
    "fold_line",
    "new_contribution_id",
    "seed_ids",
]
