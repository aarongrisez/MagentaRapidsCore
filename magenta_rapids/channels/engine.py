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
from typing import Dict, Iterable, List, Tuple

from .model import Event, Section, contains
from .rules import get_rule
from .spec import Channel

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PassResult:
    """The events of the next pass, plus what had to be discarded."""

    events: Tuple[Event, ...]
    overflow: int  # events dropped because their notes didn't fit under the cap
    invalid: int  # rule outputs that weren't valid Events, or weren't a list
    errors: int = 0  # rule calls that raised


def sections_at(channel: Channel, tick: int) -> Tuple[Section, ...]:
    """Every section containing the loop position, in spec order."""
    return tuple(s for s in channel.sections if contains(s, tick, channel.loop_ticks))


def _loudness(event: Event) -> float:
    return max(n.velocity for n in event.notes)


def next_pass(
    channel: Channel, events: Iterable[Event], pass_no: int, seed: int = 0
) -> PassResult:
    """Compute pass pass_no + 1 from the events heard on pass pass_no."""
    rng = random.Random(f"{seed}:{pass_no}")
    loop = channel.loop_ticks
    kept: Dict[tuple, Event] = {}
    invalid = errors = 0

    for event in events:
        for section in sections_at(channel, event.tick):
            try:
                outputs = get_rule(section.rule)(event, section, pass_no, rng)
            except Exception:  # pylint: disable=broad-exception-caught
                errors += 1
                logger.exception("rule %r failed in section %r", section.rule, section.name)
                continue
            if not isinstance(outputs, (list, tuple)):
                invalid += 1
                continue
            for out in outputs:
                if not isinstance(out, Event) or not out.is_valid():
                    invalid += 1
                    continue
                placed = Event(out.tick % loop, out.notes, out.origin)
                key = placed.key()
                current = kept.get(key)
                if current is None or _loudness(placed) > _loudness(current):
                    kept[key] = placed

    budget = channel.max_notes_per_pass
    result: List[Event] = []
    overflow = 0
    for event in sorted(kept.values(), key=Event.key):
        if len(event.notes) <= budget:
            result.append(event)
            budget -= len(event.notes)
        else:
            overflow += 1
    return PassResult(tuple(result), overflow, invalid, errors)
