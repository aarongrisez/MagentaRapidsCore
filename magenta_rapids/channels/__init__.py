"""Channels: looping temporal structure with addressable, overlapping sections."""

from .model import Note, Section, contains
from .time import PPQ, ChannelSpecError, Meter, parse_meter, parse_position

__all__ = [
    "Note",
    "Section",
    "contains",
    "PPQ",
    "ChannelSpecError",
    "Meter",
    "parse_meter",
    "parse_position",
]
