"""Tests for channel spec loading, validation, hashing and summary"""
# pylint: disable=missing-function-docstring

import pathlib
import re

import pytest

from magenta_rapids.channels import (
    ChannelSpecError,
    load_channel,
    load_channel_file,
    load_channel_yaml,
    spec_hash,
)

FIX = pathlib.Path(__file__).parent / "fixtures"

BASE = {
    "slug": "main",
    "title": "Main",
    "tempo": 96,
    "meter": "4/4",
    "length": 16,
    "sections": {"all": {"start": "1:1", "end": "1:1", "rule": "identity"}},
}

DUP_YAML = """\
slug: main
title: Main
tempo: 96
meter: 4/4
length: 16
sections:
  verse: { start: "1:1", end: "9:1", rule: identity }
  verse: { start: "9:1", end: "17:1", rule: drop }
"""


def test_loads_design_example():
    ch = load_channel_file(FIX / "main.yaml")
    assert (ch.slug, ch.title, ch.tempo, ch.loop_ticks, ch.max_notes_per_pass) == (
        "main", "Main", 96.0, 16 * 1920, 512,
    )
    by_name = {s.name: s for s in ch.sections}
    assert [s.name for s in ch.sections] == ["verse", "bar5_hit", "turnaround"]
    assert (by_name["turnaround"].start_tick, by_name["turnaround"].end_tick) == (14 * 1920, 2 * 1920)
    assert by_name["turnaround"].rule == "drop"
    assert (by_name["bar5_hit"].start_tick, by_name["bar5_hit"].end_tick) == (4 * 1920, 4 * 1920 + 480)


def test_summary_shape():
    s = load_channel_file(FIX / "main.yaml").summary()
    assert set(s) == {"slug", "title", "tempo", "meter", "length_ticks", "ppq", "sections"}
    assert (s["meter"], s["ppq"], s["length_ticks"]) == ("4/4", 480, 16 * 1920)
    assert s["sections"][0] == {"name": "verse", "start_tick": 0, "end_tick": 8 * 1920}


def test_ms_per_tick():
    assert load_channel({**BASE, "tempo": 120}).ms_per_tick == pytest.approx(60000 / (120 * 480))


def test_end_as_bar_after_loop():
    ch = load_channel({**BASE, "sections": {"a": {"start": "9:1", "end": "17:1", "rule": "identity"}}})
    assert (ch.sections[0].start_tick, ch.sections[0].end_tick) == (8 * 1920, 16 * 1920)


def test_params_kept():
    ch = load_channel(
        {**BASE, "sections": {"a": {"start": "1:1", "end": "2:1", "rule": "identity", "params": {"k": 2}}}}
    )
    assert dict(ch.sections[0].params) == {"k": 2}


def test_duplicate_section_name_rejected(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text(DUP_YAML)
    with pytest.raises(ChannelSpecError, match="duplicate key 'verse'"):
        load_channel_file(path)


def test_hash_ignores_formatting_but_not_content(tmp_path):
    original = (FIX / "main.yaml").read_text()
    reformatted = "# a comment\n" + original.replace("tempo: 96", "tempo:    96   # bpm")
    changed = original.replace("tempo: 96", "tempo: 97")
    paths = []
    for i, text in enumerate((original, reformatted, changed)):
        path = tmp_path / f"{i}.yaml"
        path.write_text(text)
        paths.append(path)
    h0, h1, h2 = (spec_hash(load_channel_file(p)) for p in paths)
    assert h0 == h1 != h2


@pytest.mark.parametrize(
    "patch,path",
    [
        ({"tempo": 0}, "tempo"),
        ({"tempo": "fast"}, "tempo"),
        ({"slug": "Main"}, "slug"),
        ({"title": ""}, "title"),
        ({"length": 0}, "length"),
        ({"meter": "4/3"}, "meter"),
        ({"sections": {"a": {"start": "1:1", "end": "2:1", "rule": "nope"}}}, "sections.a.rule"),
        ({"sections": {"a": {"start": "1:1", "end": "2:1", "rule": "identity", "extra": 1}}}, "sections.a"),
        ({"sections": {"a": {"start": "1:9", "end": "2:1", "rule": "identity"}}}, "sections.a.start"),
        ({"sections": {"a": {"start": "1:1", "end": "18:1", "rule": "identity"}}}, "sections.a.end"),
        ({"sections": {"a": {"start": "1:1", "rule": "identity"}}}, "sections.a.end"),
        ({"sections": ["a"]}, "sections"),
        ({"limits": {"max_notes_per_pass": 0}}, "limits.max_notes_per_pass"),
        ({"limits": {"other": 1}}, "limits"),
        ({"bogus": 1}, "bogus"),
    ],
)
def test_validation_errors_name_the_path(patch, path):
    with pytest.raises(ChannelSpecError, match=f"^{re.escape(path)}"):
        load_channel({**BASE, **patch})


def test_missing_top_level_key():
    data = dict(BASE)
    del data["tempo"]
    with pytest.raises(ChannelSpecError, match="^tempo"):
        load_channel(data)


def test_unquoted_position_rejected_with_hint(tmp_path):
    # YAML 1.1 reads unquoted 1:1 as the base-60 integer 61
    path = tmp_path / "c.yaml"
    path.write_text(DUP_YAML.split("sections:")[0] + "sections:\n  a: { start: 1:1, end: \"2:1\", rule: identity }\n")
    with pytest.raises(ChannelSpecError, match=r"^sections\.a\.start: .*quote"):
        load_channel_file(path)


def test_bool_tempo_rejected():
    with pytest.raises(ChannelSpecError, match="^tempo"):
        load_channel({**BASE, "tempo": True})


def test_empty_sections_allowed():
    assert load_channel({**BASE, "sections": {}}).sections == ()


def test_non_mapping_file(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("- just\n- a list\n")
    with pytest.raises(ChannelSpecError):
        load_channel_file(path)


GOOD_YAML = """\
slug: main
title: Main
tempo: 96
meter: 4/4
length: 16
sections:
  all: { start: "1:1", end: "1:1", rule: identity }
"""


def test_load_channel_yaml_from_text_and_bytes():
    assert load_channel_yaml(GOOD_YAML).slug == "main"
    assert load_channel_yaml(GOOD_YAML.encode()) == load_channel_yaml(GOOD_YAML)


def test_load_channel_yaml_errors_are_prefixed():
    bad = GOOD_YAML.replace('end: "1:1"', 'end: "99:1"')
    with pytest.raises(ChannelSpecError, match=r"^channel\.yaml: sections\.all\.end"):
        load_channel_yaml(bad)
    with pytest.raises(ChannelSpecError, match=r"^design\.yaml: "):
        load_channel_yaml(bad, name="design.yaml")


def test_load_channel_yaml_rejects_non_utf8():
    with pytest.raises(ChannelSpecError, match=r"^channel\.yaml: not UTF-8 text"):
        load_channel_yaml(b"slug: \xff\xfe")


def test_load_channel_yaml_invalid_yaml_and_duplicate_key():
    with pytest.raises(ChannelSpecError, match=r"^channel\.yaml: invalid YAML"):
        load_channel_yaml("slug: [unclosed")
    with pytest.raises(ChannelSpecError, match=r"^channel\.yaml: .*duplicate key"):
        load_channel_yaml(DUP_YAML)


def test_load_channel_yaml_rejects_aliases():
    recursive = GOOD_YAML.replace(
        "rule: identity }", "rule: identity, params: &p {self: *p} }"
    )
    with pytest.raises(ChannelSpecError, match=r"^channel\.yaml: .*aliases"):
        load_channel_yaml(recursive)
    shared = GOOD_YAML + "limits: &l {max_notes_per_pass: 4}\nextra: *l\n"
    with pytest.raises(ChannelSpecError, match=r"^channel\.yaml: .*aliases"):
        load_channel_yaml(shared)


def test_load_channel_yaml_non_mapping():
    with pytest.raises(ChannelSpecError, match=r"^channel\.yaml: "):
        load_channel_yaml("- a\n- list\n")
