"""Channels: looping temporal structure with addressable, overlapping sections."""

from .engine import PassResult, next_pass, sections_at
from .facts import Batch, Fact, LogState, fact_from_dict, fold, new_contribution_id, seed_ids
from .model import Born, Event, Note, Section, contains
from .rules import Rule, get_rule, register_rule, rule_names
from .seed import Seed, load_seed
from .spec import (
    DEFAULT_MAX_NOTES_PER_PASS,
    Channel,
    load_channel,
    load_channel_file,
    load_channel_yaml,
    spec_hash,
)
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
    "PassResult",
    "next_pass",
    "sections_at",
    "DEFAULT_MAX_NOTES_PER_PASS",
    "Channel",
    "load_channel",
    "load_channel_file",
    "load_channel_yaml",
    "Seed",
    "load_seed",
    "spec_hash",
    "Rule",
    "get_rule",
    "register_rule",
    "rule_names",
    "Event",
    "Note",
    "Section",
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
