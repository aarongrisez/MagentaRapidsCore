"""Channel specs: loading and validating owner-authored channel files.

Every error is a ChannelSpecError whose message starts with the path of the
offending field, e.g. "sections.verse.end: ...".
"""

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping, Tuple, Union

import yaml

from .model import Section
from .rules import get_rule
from .time import PPQ, ChannelSpecError, Meter, parse_meter, parse_position

DEFAULT_MAX_NOTES_PER_PASS = 512
#: tempo bounds (BPM), for designs and MIDI seeds alike
MIN_TEMPO = 1
MAX_TEMPO = 1000

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_TOP_KEYS = {"slug", "title", "tempo", "meter", "length", "sections", "limits"}
_REQUIRED_TOP_KEYS = ("slug", "title", "tempo", "meter", "length")
_SECTION_KEYS = {"start", "end", "rule", "params"}
_LIMIT_KEYS = {"max_notes_per_pass"}


@dataclass(frozen=True)
class Channel:  # pylint: disable=too-many-instance-attributes
    """A validated channel: a loop with tempo, meter, length and sections."""

    slug: str
    title: str
    tempo: float
    meter: Meter
    length_bars: int
    sections: Tuple[Section, ...]
    max_notes_per_pass: int = DEFAULT_MAX_NOTES_PER_PASS

    @property
    def loop_ticks(self) -> int:
        return self.length_bars * self.meter.ticks_per_bar

    @property
    def ms_per_tick(self) -> float:
        return 60000.0 / (self.tempo * PPQ)

    def summary(self) -> dict:
        """The channel as sent to players (the `hello.channel` payload)."""
        return {
            "slug": self.slug,
            "title": self.title,
            "tempo": self.tempo,
            "meter": str(self.meter),
            "length_ticks": self.loop_ticks,
            "ppq": PPQ,
            "sections": [
                {"name": s.name, "start_tick": s.start_tick, "end_tick": s.end_tick}
                for s in self.sections
            ],
        }


def _err(path: str, message: str) -> ChannelSpecError:
    return ChannelSpecError(f"{path}: {message}")


def _number(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _err(path, f"expected a number, got {value!r}")
    return float(value)


def _int(value: Any, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _err(path, f"expected an integer, got {value!r}")
    return value


def _position(value: Any, path: str, meter: Meter, length: int, allow_end: bool) -> int:
    if not isinstance(value, str):
        raise _err(
            path,
            f"expected a quoted position like \"1:1\", got {value!r} "
            "(unquoted bar:beat values are read by YAML as numbers; quote them)",
        )
    try:
        return parse_position(value, meter, length, allow_end=allow_end)
    except ChannelSpecError as exc:
        raise _err(path, str(exc)) from None


def _section(name: Any, data: Any, meter: Meter, length: int) -> Section:
    path = f"sections.{name}"
    if not isinstance(data, Mapping):
        raise _err(path, "expected a mapping with start, end and rule")
    unknown = set(data) - _SECTION_KEYS
    if unknown:
        raise _err(path, f"unknown keys {sorted(map(str, unknown))}")
    for key in ("start", "end", "rule"):
        if key not in data:
            raise _err(f"{path}.{key}", "missing")
    start = _position(data["start"], f"{path}.start", meter, length, allow_end=False)
    end = _position(data["end"], f"{path}.end", meter, length, allow_end=True)
    rule = data["rule"]
    try:
        get_rule(str(rule))
    except ChannelSpecError as exc:
        raise _err(f"{path}.rule", str(exc)) from None
    params = data.get("params", {})
    if not isinstance(params, Mapping):
        raise _err(f"{path}.params", "expected a mapping")
    return Section(str(name), start, end, str(rule), MappingProxyType(dict(params)))


def load_channel(data: Mapping[str, Any]) -> Channel:
    """Validate a parsed channel spec and build a Channel."""
    if not isinstance(data, Mapping):
        raise _err("(root)", "a channel spec must be a mapping")
    unknown = set(data) - _TOP_KEYS
    if unknown:
        first = sorted(map(str, unknown))[0]
        raise _err(first, "unknown key")
    for key in _REQUIRED_TOP_KEYS:
        if key not in data:
            raise _err(key, "missing")

    slug = data["slug"]
    if not isinstance(slug, str) or not _SLUG.match(slug):
        raise _err("slug", f"expected lowercase letters, digits and dashes, got {slug!r}")
    title = data["title"]
    if not isinstance(title, str) or not title.strip():
        raise _err("title", "expected a non-empty string")
    tempo = _number(data["tempo"], "tempo")
    if not math.isfinite(tempo) or not MIN_TEMPO <= tempo <= MAX_TEMPO:
        raise _err(
            "tempo", f"must be between {MIN_TEMPO} and {MAX_TEMPO} BPM, got {tempo!r}"
        )
    try:
        meter = parse_meter(data["meter"])
    except ChannelSpecError as exc:
        raise _err("meter", str(exc)) from None
    length = _int(data["length"], "length")
    if length < 1:
        raise _err("length", "must be >= 1 bar")

    raw_sections = data.get("sections") or {}
    if not isinstance(raw_sections, Mapping):
        raise _err("sections", "expected a mapping of section name to section")
    for name in raw_sections:
        if not isinstance(name, str) or not name:
            raise _err(
                "sections",
                f"section names must be non-empty strings, got {name!r}; "
                "quote names YAML reads as other types (e.g. 'on', 'off', 'yes', '1', '1.10')",
            )
    sections = tuple(
        _section(name, body, meter, length) for name, body in raw_sections.items()
    )

    limits = data.get("limits") or {}
    if not isinstance(limits, Mapping):
        raise _err("limits", "expected a mapping")
    unknown = set(limits) - _LIMIT_KEYS
    if unknown:
        raise _err("limits", f"unknown keys {sorted(map(str, unknown))}")
    max_notes = _int(
        limits.get("max_notes_per_pass", DEFAULT_MAX_NOTES_PER_PASS),
        "limits.max_notes_per_pass",
    )
    if max_notes < 1:
        raise _err("limits.max_notes_per_pass", "must be >= 1")

    return Channel(slug, title.strip(), tempo, meter, length, sections, max_notes)


class _UniqueKeyLoader(yaml.SafeLoader):  # pylint: disable=too-many-ancestors
    """SafeLoader that rejects duplicate mapping keys instead of keeping the last."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise ChannelSpecError(
                    f"{node.start_mark.name}:{key_node.start_mark.line + 1}: duplicate key {key!r}"
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


class _NoAliasLoader(_UniqueKeyLoader):  # pylint: disable=too-many-ancestors
    """Also rejects aliases: a design has no use for them, and they allow recursive
    or exponentially large documents."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()
            raise ChannelSpecError(
                f"line {event.start_mark.line + 1}: YAML aliases (*name) aren't allowed"
            )
        return super().compose_node(parent, index)


def load_channel_file(path: Union[str, "os.PathLike[str]"]) -> Channel:
    """Load and validate a channel spec from a YAML file."""
    with open(path, encoding="utf-8") as handle:
        try:
            data = yaml.load(handle, Loader=_UniqueKeyLoader)  # nosec: SafeLoader subclass
        except yaml.YAMLError as exc:
            raise ChannelSpecError(f"{path}: invalid YAML: {exc}") from None
    return load_channel(data)


def load_channel_yaml(text: Union[str, bytes], name: str = "channel.yaml") -> Channel:
    """Load and validate a channel spec from YAML text (or UTF-8 bytes).

    Every error is a ChannelSpecError whose message starts with `<name>: `.
    """
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError:
            raise ChannelSpecError(f"{name}: not UTF-8 text") from None
    try:
        data = yaml.load(text, Loader=_NoAliasLoader)  # nosec: SafeLoader subclass
    except ChannelSpecError as exc:
        raise ChannelSpecError(f"{name}: {exc}") from None
    except yaml.YAMLError as exc:
        raise ChannelSpecError(f"{name}: invalid YAML: {exc}") from None
    try:
        return load_channel(data)
    except ChannelSpecError as exc:
        raise ChannelSpecError(f"{name}: {exc}") from None


def _canonical(value: Any) -> Any:
    """Make a value JSON-encodable in a process-independent order (sets are sorted)."""
    if isinstance(value, Mapping):
        return {str(k): _canonical(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    if isinstance(value, (set, frozenset)):
        items = [_canonical(v) for v in value]
        return sorted(items, key=lambda v: json.dumps(v, sort_keys=True, default=str))
    return value


def spec_hash(channel: Channel) -> str:
    """A stable hash of the channel's musical content (formatting doesn't matter)."""
    normalized = {
        "slug": channel.slug,
        "title": channel.title,
        "tempo": channel.tempo,
        "meter": str(channel.meter),
        "length_bars": channel.length_bars,
        "ppq": PPQ,
        "max_notes_per_pass": channel.max_notes_per_pass,
        "sections": [
            {
                "name": s.name,
                "start_tick": s.start_tick,
                "end_tick": s.end_tick,
                "rule": s.rule,
                "params": _canonical(s.params),
            }
            for s in channel.sections
        ],
    }
    encoded = json.dumps(normalized, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
