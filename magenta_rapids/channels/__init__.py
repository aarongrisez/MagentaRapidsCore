"""The pieces a channel is made of: events, time on a loop, and the event-sourced log.

What a channel is (its scenes, patches, form and braid) is the Channel Studio engine's.
"""

from .facts import Batch, Fact, LogState, fact_from_dict, fold, new_contribution_id, seed_ids
from .model import Born, Event, Note, contains
from .time import (
    MAX_TEMPO,
    MIN_TEMPO,
    PPQ,
    ChannelSpecError,
    Meter,
    MeterMap,
    TempoMap,
    parse_meter,
    parse_position,
)

__all__ = [
    "Batch",
    "Fact",
    "LogState",
    "fact_from_dict",
    "fold",
    "new_contribution_id",
    "seed_ids",
    "Born",
    "Event",
    "Note",
    "contains",
    "PPQ",
    "ChannelSpecError",
    "Meter",
    "MeterMap",
    "TempoMap",
    "MIN_TEMPO",
    "MAX_TEMPO",
    "parse_meter",
    "parse_position",
]
