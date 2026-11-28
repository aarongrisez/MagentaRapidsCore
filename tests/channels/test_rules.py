"""Tests for the rule registry"""
# pylint: disable=missing-function-docstring,redefined-outer-name

import random

import pytest

from magenta_rapids.channels import ChannelSpecError, Event, Note, Section, get_rule, register_rule, rule_names
from magenta_rapids.channels import rules as rules_module

EVENT = Event.single(0, 480, 60, 1.0)
SEC = Section("s", 0, 0, "identity", {})


@pytest.fixture
def clean_registry():
    before = dict(rules_module._REGISTRY)  # pylint: disable=protected-access
    yield
    rules_module._REGISTRY.clear()  # pylint: disable=protected-access
    rules_module._REGISTRY.update(before)  # pylint: disable=protected-access


def test_identity_returns_same_event():
    assert get_rule("identity")(EVENT, SEC, 0, random.Random(0)) == [EVENT]


def test_drop_returns_nothing():
    assert get_rule("drop")(EVENT, SEC, 0, random.Random(0)) == []


def test_builtin_names():
    assert {"identity", "drop"} <= set(rule_names())
    assert rule_names() == sorted(rule_names())


def test_unknown_rule_lists_known():
    with pytest.raises(ChannelSpecError) as err:
        get_rule("nope")
    assert "'nope'" in str(err.value) and "identity" in str(err.value) and "drop" in str(err.value)


def test_register_custom_rule_and_duplicate_rejected(clean_registry):
    @register_rule("_test_up")
    def up(event, section, pass_no, rng):  # pylint: disable=unused-argument
        return [Event(event.tick, tuple(Note(n.offset_ticks, n.duration_ticks, n.midi + 1, n.velocity) for n in event.notes))]

    assert get_rule("_test_up")(EVENT, SEC, 0, random.Random(0))[0].notes[0].midi == 61
    with pytest.raises(ValueError):
        register_rule("_test_up")(up)
