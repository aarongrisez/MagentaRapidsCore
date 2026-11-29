"""Regression tests for the final-review findings"""
# pylint: disable=missing-function-docstring,unused-argument,redefined-outer-name

import pathlib
import subprocess
import sys

import pytest

from magenta_rapids.channels import ChannelSpecError, Event, Note, load_channel, load_channel_file, register_rule
from magenta_rapids.channels import rules as rules_module

from .music import next_pass

BASE = {"slug": "t", "title": "T", "tempo": 120, "meter": "4/4", "length": 16}
WHOLE = {"start": "1:1", "end": "1:1"}


@pytest.fixture(autouse=True)
def restore_registry():
    before = dict(rules_module._REGISTRY)  # pylint: disable=protected-access
    yield
    rules_module._REGISTRY.clear()  # pylint: disable=protected-access
    rules_module._REGISTRY.update(before)  # pylint: disable=protected-access


def run_rule(output):
    @register_rule("_out")
    def out(event, section, pass_no, rng):
        return output

    ch = load_channel({**BASE, "sections": {"a": {**WHOLE, "rule": "_out"}}})
    return next_pass(ch, [Event.single(0, 480, 60, 1.0)], 0)


# Important 1: wrongly typed rule outputs never crash and never leak to the wire
@pytest.mark.parametrize(
    "bad",
    [
        Event(0, (Note(0, 480, 60, None),)),
        Event(0, (Note(0, 480, "60", 0.5),)),
        Event(5.5, (Note(0, 480, 60, 0.5),)),
        Event(0, (Note(0, 1.5, 60, 0.5),)),
        Event(0, (Note(0, 480, 60.5, 0.5),)),
        Event(0, (Note(0, 480, True, 0.5),)),
        Event(0, (Note(0, 480, 60, float("inf")),)),
        Event(0, (Note(-1, 480, 60, 0.5),)),
        Event(0, ()),
        Event(0, [Note(0, 480, 60, 0.5)]),
        Event(0, ("not a note",)),
        Note(0, 480, 60, 1.0),
        {"tick": 0, "notes": [{"offset_ticks": 0, "duration_ticks": 480, "midi": 60, "velocity": 1.0}]},
    ],
)
def test_wrongly_typed_output_counted_invalid(bad):
    result = run_rule([bad])
    assert (result.events, result.invalid) == ((), 1)


def test_rule_returning_none_counts_invalid():
    result = run_rule(None)
    assert (result.events, result.invalid) == ((), 1)


# Review minor 10 (re-graded): a rule that raises must not silence the radio
def test_rule_raising_counts_error_and_keeps_other_sections():
    @register_rule("_boom")
    def boom(event, section, pass_no, rng):
        raise RuntimeError("bug in rule")

    ch = load_channel({**BASE, "sections": {"a": {**WHOLE, "rule": "_boom"}, "b": {**WHOLE, "rule": "identity"}}})
    result = next_pass(ch, [Event.single(0, 480, 60, 1.0)], 0)
    assert result.errors == 1
    assert result.events == (Event.single(0, 480, 60, 1.0),)


# Important 2: section names are unique, non-empty strings
def test_non_string_section_name_rejected(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text(
        'slug: t\ntitle: T\ntempo: 120\nmeter: 4/4\nlength: 16\n'
        'sections:\n  on: { start: "1:1", end: "2:1", rule: identity }\n'
    )
    with pytest.raises(ChannelSpecError, match="^sections: .*quote"):
        load_channel_file(path)


def test_names_colliding_after_stringify_rejected():
    sections = {1: {**WHOLE, "rule": "identity"}, "1": {**WHOLE, "rule": "drop"}}
    with pytest.raises(ChannelSpecError, match="^sections"):
        load_channel({**BASE, "sections": sections})


def test_empty_section_name_rejected():
    with pytest.raises(ChannelSpecError, match="^sections"):
        load_channel({**BASE, "sections": {"": {**WHOLE, "rule": "identity"}}})


# Review minor 3 (re-graded): tempo must be finite
@pytest.mark.parametrize("tempo", [float("nan"), float("inf")])
def test_non_finite_tempo_rejected(tempo):
    with pytest.raises(ChannelSpecError, match="^tempo"):
        load_channel({**BASE, "tempo": tempo})


# Review minor 4 (re-graded): the hash is stable across processes
def test_spec_hash_stable_across_processes_with_set_params(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text(
        'slug: t\ntitle: T\ntempo: 120\nmeter: 4/4\nlength: 16\n'
        'sections:\n  a: { start: "1:1", end: "2:1", rule: identity,'
        ' params: { keys: !!set { c, a, b, d, e, f } } }\n'
    )
    code = (
        "import sys; from magenta_rapids.channels import load_channel_file, spec_hash;"
        "print(spec_hash(load_channel_file(sys.argv[1])))"
    )
    hashes = {
        subprocess.run(
            [sys.executable, "-c", code, str(path)], capture_output=True, text=True, check=True,
            env={"PYTHONHASHSEED": str(seed)},
        ).stdout.strip()
        for seed in (1, 2, 3)
    }
    assert len(hashes) == 1, hashes


assert pathlib  # used for type of tmp_path


# Review (project 2) Important 1: extreme tempos and YAML aliases
@pytest.mark.parametrize("tempo", [0.5, 1000.5, 1e200, 1e-200])
def test_tempo_out_of_range_rejected(tempo):
    with pytest.raises(ChannelSpecError, match="^tempo: must be between 1 and 1000"):
        load_channel({**BASE, "tempo": tempo})


@pytest.mark.parametrize("tempo", [1, 1000, 97.123456789])
def test_tempo_in_range_accepted(tempo):
    assert load_channel({**BASE, "tempo": tempo}).tempo == tempo
