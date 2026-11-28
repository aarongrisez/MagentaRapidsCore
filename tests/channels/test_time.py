"""Tests for meters and bar:beat:tick positions"""
# pylint: disable=missing-function-docstring

import pytest

from magenta_rapids.channels import ChannelSpecError, parse_meter, parse_position


def test_meter_4_4():
    m = parse_meter("4/4")
    assert (m.ticks_per_beat, m.ticks_per_bar) == (480, 1920)


def test_meter_6_8():
    m = parse_meter("6/8")
    assert (m.ticks_per_beat, m.ticks_per_bar) == (240, 1440)


def test_meter_3_4():
    assert parse_meter("3/4").ticks_per_bar == 1440


@pytest.mark.parametrize("bad", ["4/3", "0/4", "4", "x/4", "4/0", "4/4/4", ""])
def test_bad_meter(bad):
    with pytest.raises(ChannelSpecError):
        parse_meter(bad)


M44, M68 = parse_meter("4/4"), parse_meter("6/8")


def test_first_position_is_zero():
    assert parse_position("1:1", M44, 16) == 0


def test_bar_beat():
    assert parse_position("5:3", M44, 16) == 4 * 1920 + 2 * 480


def test_bar_beat_tick():
    assert parse_position("2:1:120", M44, 16) == 1920 + 120


def test_six_eight():
    assert parse_position("2:4", M68, 4) == 1440 + 3 * 240


def test_end_of_loop_only_as_end():
    assert parse_position("17:1", M44, 16, allow_end=True) == 16 * 1920
    with pytest.raises(ChannelSpecError):
        parse_position("17:1", M44, 16)
    with pytest.raises(ChannelSpecError):
        parse_position("17:2", M44, 16, allow_end=True)


@pytest.mark.parametrize(
    "bad", ["0:1", "1:0", "1:5", "1:1:480", "17:1", "a:b", "1", "1:1:1:1", "-1:1", ""]
)
def test_bad_positions(bad):
    with pytest.raises(ChannelSpecError):
        parse_position(bad, M44, 16)


def test_error_names_the_text():
    with pytest.raises(ChannelSpecError, match="'1:5'"):
        parse_position("1:5", M44, 16)
