"""Transformation rules, registered by name and referenced from channel specs.

A rule receives an event whose onset is in a section on pass n and returns the
events it produces for pass n+1. Returned events may be placed anywhere in the
loop; the engine reduces their ticks modulo the loop length.
"""

import random
from typing import Callable, Dict, List

from .model import Event, Section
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
