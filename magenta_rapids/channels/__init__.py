"""Channels: looping temporal structure with addressable, overlapping sections."""

from .time import PPQ, ChannelSpecError, Meter, parse_meter, parse_position

__all__ = [
    "PPQ",
    "ChannelSpecError",
    "Meter",
    "parse_meter",
    "parse_position",
]
