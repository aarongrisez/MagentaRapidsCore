"""Channels: looping temporal structure with addressable, overlapping sections."""

from .model import Note, Section, contains
from .rules import Rule, get_rule, register_rule, rule_names
from .time import PPQ, ChannelSpecError, Meter, parse_meter, parse_position

__all__ = [
    "Rule",
    "get_rule",
    "register_rule",
    "rule_names",
    "Note",
    "Section",
    "contains",
    "PPQ",
    "ChannelSpecError",
    "Meter",
    "parse_meter",
    "parse_position",
]
