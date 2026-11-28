"""Tests for the Magenta Rapids CLI"""

import mido
from click.testing import CliRunner

from magenta_rapids.cli import cli

EXAMPLE = "tests/example_files/magenta-rapids-a-0.mid"


def test_play_without_rtmidi_explains_extra(monkeypatch):
    def no_backend(*_args, **_kwargs):
        raise ModuleNotFoundError("No module named 'rtmidi'")

    monkeypatch.setattr(mido, "open_output", no_backend)
    result = CliRunner().invoke(cli, ["play", "-f", EXAMPLE])
    assert result.exit_code == 1
    assert "magentarapidscore[playback]" in result.output
