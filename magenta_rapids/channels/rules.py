"""Transformation rules, registered by name and referenced from channel specs.

A rule receives an event whose onset is in a section on pass n and returns the
events it produces for pass n+1. Returned events may be placed anywhere in the
loop; the engine reduces their ticks modulo the loop length.
"""

import random
from typing import Callable, Dict, List

from .model import Event, Note, Section
from .time import ChannelSpecError

Rule = Callable[[Event, Section, int, random.Random], List[Event]]

_REGISTRY: Dict[str, Rule] = {}


def register_rule(name: str) -> Callable[[Rule], Rule]:
    """Decorator registering a rule under a unique name."""

    def decorator(rule: Rule) -> Rule:
        if name in _REGISTRY:
            raise ValueError(f"rule {name!r} is already registered")
        _REGISTRY[name] = rule
        return rule

    return decorator


def get_rule(name: str) -> Rule:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise ChannelSpecError(
            f"unknown rule {name!r}; known: {', '.join(rule_names())}"
        ) from None


def rule_names() -> List[str]:
    return sorted(_REGISTRY)


# pylint: disable=unused-argument
@register_rule("identity")
def identity(event: Event, section: Section, pass_no: int, rng: random.Random) -> List[Event]:
    """Repeat the event unchanged on the next pass."""
    return [event]


@register_rule("drop")
def drop(event: Event, section: Section, pass_no: int, rng: random.Random) -> List[Event]:
    """Let the event go: nothing on the next pass."""
    return []


@register_rule("shift")
def shift(event: Event, section: Section, pass_no: int, rng: random.Random) -> List[Event]:
    """Push the event later by a random p% of its position in the loop, and lengthen
    each of its notes by the same p%: later notes drift further.

    p is drawn uniformly from [0, max_percent] (section param, default 10) once per
    event, so a chord moves and stretches together. A note pushed past the loop's end
    wraps to the start (the engine does that for every rule).
    """
    max_percent = section.params.get("max_percent", 10)
    if (
        isinstance(max_percent, bool)
        or not isinstance(max_percent, (int, float))
        or not 0 <= max_percent <= 1000
    ):
        raise ValueError(f"shift: max_percent must be a number in [0, 1000], not {max_percent!r}")
    p = rng.uniform(0, max_percent) / 100
    notes = tuple(
        Note(n.offset_ticks, max(1, round(n.duration_ticks * (1 + p))), n.midi, n.velocity)
        for n in event.notes
    )
    return [Event(event.tick + round(event.tick * p), notes, event.origin)]
