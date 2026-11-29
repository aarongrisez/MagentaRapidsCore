"""next_pass seen as music only: provenance (age) and facts stripped.

The engine tests that predate event sourcing check what the loop sounds like;
test_engine_facts.py checks provenance and facts.
"""

from dataclasses import replace

from magenta_rapids.channels import next_pass as _next_pass


def next_pass(*args, **kwargs):
    """next_pass, with every event's provenance (id, age) reset and no facts."""
    result = _next_pass(*args, **kwargs)
    return replace(result, events=tuple(e.with_(id="", age=0) for e in result.events), facts=())
