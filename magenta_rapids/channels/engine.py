"""The pass engine: compute the next pass of a channel's loop.

The loop holds events (one or more notes). An event's onset decides which
sections' rules apply to it, and the whole event travels as one unit.

Fan-out: every section containing an event's onset applies its rule, and every
output is kept. Copies land wherever their rule puts them, so on the following
pass they are governed by the sections at their new onset. Events whose onset
is in no section are let go, so an empty channel stays empty.

next_pass never raises because of a rule: a rule that raises is counted in
`errors`, and outputs that aren't valid Events are counted in `invalid`. An
always-on conductor calls this every loop; one bad rule must not silence it.
"""

import logging
import random
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from .facts import Collapsed, Dropped, Fact, Spawned, Transformed
from .model import Event, Section, contains
from .rules import get_rule
from .spec import Channel

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PassResult:
    """The events of the next pass, what had to be discarded, and the facts explaining it.

    Folding `facts` (after the pass's `contributed` facts) over the inputs gives
    exactly `events`: see magenta_rapids.channels.facts.
    """

    events: Tuple[Event, ...]
    overflow: int  # events dropped because their notes didn't fit under the cap
    invalid: int  # rule outputs that weren't valid Events, or weren't a list
    errors: int = 0  # rule calls that raised
    facts: Tuple[Fact, ...] = ()


def sections_at(channel: Channel, tick: int) -> Tuple[Section, ...]:
    """Every section containing the loop position, in spec order."""
    return tuple(s for s in channel.sections if contains(s, tick, channel.loop_ticks))


def _loudness(event: Event) -> float:
    return max(n.velocity for n in event.notes)


def _louder(a: Event, b: Event) -> bool:
    """Does a win over b in a collapse: louder, then the lower id."""
    la, lb = _loudness(a), _loudness(b)
    return la > lb or (la == lb and a.id < b.id)


def _outputs(  # pylint: disable=too-many-locals,too-many-branches
    channel: Channel, event: Event, pass_no: int, rng: random.Random
) -> Tuple[List[Tuple[Event, str, str]], List[Fact], int, int]:
    """Run every section's rule on one event: its placed outputs (with the rule and
    section that made them, provenance assigned), its facts, and invalid/error counts."""
    loop = channel.loop_ticks
    sections = sections_at(channel, event.tick)
    if not sections:
        return [], [Dropped(event.id, "unsectioned")], 0, 0
    produced: List[Tuple[Event, str, str]] = []
    invalid = errors = 0
    empty: Optional[Section] = None
    raised: Optional[Section] = None
    bad: Optional[Section] = None
    for section in sections:
        try:
            outputs = get_rule(section.rule)(event, section, pass_no, rng)
        except Exception:  # pylint: disable=broad-exception-caught
            errors += 1
            raised = raised or section
            logger.exception("rule %r failed in section %r", section.rule, section.name)
            continue
        if not isinstance(outputs, (list, tuple)):
            invalid += 1
            bad = bad or section
            continue
        valid = 0
        for out in outputs:
            if not isinstance(out, Event) or not out.is_valid():
                invalid += 1
                bad = bad or section
                continue
            valid += 1
            produced.append((out, section.rule, section.name))
        if valid == 0 and not outputs:
            empty = empty or section
    if not produced:
        if raised is not None:
            return [], [Dropped(event.id, "error", raised.rule, raised.name)], invalid, errors
        if bad is not None:
            return [], [Dropped(event.id, "invalid", bad.rule, bad.name)], invalid, errors
        where = empty or sections[0]
        return [], [Dropped(event.id, "rule", where.rule, where.name)], invalid, errors

    placed: List[Tuple[Event, str, str]] = []
    facts: List[Fact] = []
    for k, (out, rule, section_name) in enumerate(produced):
        tick = out.tick % loop
        if k == 0:
            child = event.with_(tick=tick, notes=out.notes)
            if (tick, out.notes) != (event.tick, event.notes):
                facts.append(Transformed(event.id, rule, section_name, tick, out.notes))
        else:
            # the pass in the id keeps it unique: the parent may split again later
            child = event.with_(id=f"{event.id}/{pass_no + 1}.{k}", tick=tick, notes=out.notes)
            facts.append(Spawned(child.id, event.id, rule, section_name, tick, out.notes))
        placed.append((child, rule, section_name))
    return placed, facts, invalid, errors


def next_pass(  # pylint: disable=too-many-locals
    channel: Channel, events: Iterable[Event], pass_no: int, seed: int = 0
) -> PassResult:
    """Compute pass pass_no + 1 from the events heard on pass pass_no.

    Rules decide each event's next form; the engine owns provenance: an event's
    first output keeps its id (and by/born/age/origin), further outputs become
    `<id>/<pass>.<k>` (pass: the one being computed), and every announced event's
    age goes up by one.
    """
    rng = random.Random(f"{seed}:{pass_no}")
    kept: Dict[tuple, Tuple[Event, str, str]] = {}
    facts: List[Fact] = []
    invalid = errors = 0

    for event in events:
        placed, event_facts, bad, failed = _outputs(channel, event, pass_no, rng)
        facts.extend(event_facts)
        invalid += bad
        errors += failed
        for child, rule, section_name in placed:
            key = child.key()
            current = kept.get(key)
            if current is None:
                kept[key] = (child, rule, section_name)
            elif _louder(child, current[0]):
                facts.append(Collapsed(current[0].id, child.id, current[1], current[2]))
                kept[key] = (child, rule, section_name)
            else:
                facts.append(Collapsed(child.id, current[0].id, rule, section_name))

    budget = channel.max_notes_per_pass
    result: List[Event] = []
    overflow = 0
    for key in sorted(kept):
        event = kept[key][0]
        if len(event.notes) <= budget:
            result.append(event.with_(age=event.age + 1))
            budget -= len(event.notes)
        else:
            overflow += 1
            facts.append(Dropped(event.id, "cap"))
    return PassResult(tuple(result), overflow, invalid, errors, tuple(facts))
