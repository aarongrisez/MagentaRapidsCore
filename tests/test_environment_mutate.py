"""End-to-end test for storing and mutating MIDI in an Environment"""

import asyncio
import os

from magenta_rapids.backends import LocalFileBackend
from magenta_rapids.environment import Environment
from magenta_rapids.mutators import SimpleMutator

EXAMPLE = "tests/example_files/magenta-rapids-a-0.mid"


def test_store_then_mutate_writes_changed_processed_file(tmp_path):
    env = Environment(LocalFileBackend(str(tmp_path)), SimpleMutator())
    env.initialize()
    with open(EXAMPLE, "rb") as file_obj:
        stored = env.store(file_obj)
    assert os.path.dirname(stored) == str(tmp_path / "unprocessed")

    asyncio.run(env.mutate(1))

    processed = tmp_path / "processed" / os.path.basename(stored)
    assert processed.exists()
    with open(stored, "rb") as original:
        assert processed.read_bytes() != original.read()
