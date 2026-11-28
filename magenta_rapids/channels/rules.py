"""Transformation rules, registered by name and referenced from channel specs.

A rule receives a note that occurred in a section on pass n and returns the
notes it produces for pass n+1. Returned notes may be placed anywhere in the
loop; the engine reduces their ticks modulo the loop length.
"""

import random
from typing import Callable, Dict, List

from .model import Note, Section
from .time import ChannelSpecError

Rule = Callable[[Note, Section, int, random.Random], List[Note]]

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
def identity(note: Note, section: Section, pass_no: int, rng: random.Random) -> List[Note]:
    """Repeat the note unchanged on the next pass."""
    return [note]


@register_rule("drop")
def drop(note: Note, section: Section, pass_no: int, rng: random.Random) -> List[Note]:
    """Let the note go: nothing on the next pass."""
    return []
