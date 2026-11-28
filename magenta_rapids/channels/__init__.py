"""Channels: looping temporal structure with addressable, overlapping sections."""

from .engine import PassResult, next_pass, sections_at
from .model import Event, Note, Section, contains
from .rules import Rule, get_rule, register_rule, rule_names
from .spec import (
    DEFAULT_MAX_NOTES_PER_PASS,
    Channel,
    load_channel,
    load_channel_file,
    spec_hash,
)
from .time import PPQ, ChannelSpecError, Meter, parse_meter, parse_position

__all__ = [
    "PassResult",
    "next_pass",
    "sections_at",
    "DEFAULT_MAX_NOTES_PER_PASS",
    "Channel",
    "load_channel",
    "load_channel_file",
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
    "parse_meter",
    "parse_position",
]
