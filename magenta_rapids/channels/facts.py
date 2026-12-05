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
from typing import Any, ClassVar, Dict, List, Literal, Mapping, Optional, Sequence, Tuple, Union

from .model import Event, Note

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
    """An event starts living in this branch, from branch `from_branch` (a join).

    `id` is the id it lives under here (the event's own, or a new one for the extra
    version of `differs: both`, whose `twin` names the id of its other version).
    The event keeps its provenance.
    """

    kind: ClassVar[str] = "crossed"
    id: str  # pylint: disable=invalid-name
    event: Event
    from_branch: str
    twin: Optional[str] = None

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
        twin = data.get("twin")
        return Crossed(
            fid,
            Event.from_dict(data["event"]),
            str(data["from"]),
            str(twin) if twin is not None else None,
        )
    raise ValueError(f"unknown fact kind {kind!r}")


@dataclass(frozen=True)
class Batch:  # pylint: disable=too-many-instance-attributes
    """What one cutoff appends to a channel's log.

    pass_no is the pass being closed (-1 for an epoch's genesis). A skip batch
    covers passes pass_no .. skip_to - 1 that were never computed (an outage).

    branch is the serial of the line the batch belongs to (0 for the root). A `fork`
    batch is a child line's first batch; an `end` batch is a line's last.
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
    def from_dict(cls, data: Mapping[str, Any]) -> "Batch":
        """Parse a batch; ValueError for an unknown kind, a malformed skip, or any
        batch that is not v 3 with a branch."""
        if data.get("v") != BATCH_VERSION:
            raise ValueError(f"unsupported batch version {data.get('v')!r}")
        if data.get("branch") is None:
            raise ValueError("a batch needs a branch")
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
            facts=tuple(fact_from_dict(f) for f in data.get("facts", [])),
            kind=kind,
            branch=int(data["branch"]),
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
    """Apply one batch (pure). ValueError for a fact about an event that isn't there."""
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
            current[fact.id] = fact.event.with_(id=fact.id)
        elif isinstance(fact, (Collapsed, Dropped)):
            _need(current, fact.id)
            del current[fact.id]
        else:
            raise ValueError(f"{fact.kind} fact in a {batch.kind} batch")
    return LogState(_announce(list(current.values())), ())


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
    "new_contribution_id",
    "seed_ids",
]
