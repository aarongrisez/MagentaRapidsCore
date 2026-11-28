"""The pass engine: compute the next pass of a channel's loop.

Fan-out: every section containing a note applies its rule, and every output is
kept. Copies land wherever their rule puts them, so on the following pass they
are governed by the sections at their new position. Notes in no section are
let go, so an empty channel stays empty.
"""

import random
from dataclasses import dataclass
from typing import Dict, Iterable, List, Tuple

from .model import Note, Section, contains
from .rules import get_rule
from .spec import Channel


@dataclass(frozen=True)
class PassResult:
    """The notes of the next pass, plus what had to be discarded."""

    notes: Tuple[Note, ...]
    overflow: int  # notes removed by the per-pass cap
    invalid: int  # rule outputs dropped for being invalid (midi/velocity/duration)


def sections_at(channel: Channel, tick: int) -> Tuple[Section, ...]:
    """Every section containing the loop position, in spec order."""
    return tuple(s for s in channel.sections if contains(s, tick, channel.loop_ticks))


def next_pass(
    channel: Channel, notes: Iterable[Note], pass_no: int, seed: int = 0
) -> PassResult:
    """Compute pass pass_no + 1 from the notes heard on pass pass_no."""
    rng = random.Random(f"{seed}:{pass_no}")
    loop = channel.loop_ticks
    kept: Dict[Tuple[int, int, int], Note] = {}
    invalid = 0

    for note in notes:
        for section in sections_at(channel, note.tick):
            for out in get_rule(section.rule)(note, section, pass_no, rng):
                if not out.is_valid():
                    invalid += 1
                    continue
                placed = Note(out.tick % loop, out.duration_ticks, out.midi, out.velocity, out.origin)
                key = (placed.tick, placed.midi, placed.duration_ticks)
                current = kept.get(key)
                if current is None or placed.velocity > current.velocity:
                    kept[key] = placed

    ordered: List[Note] = sorted(kept.values(), key=lambda x: (x.tick, x.midi, x.duration_ticks))
    cap = channel.max_notes_per_pass
    return PassResult(tuple(ordered[:cap]), max(0, len(ordered) - cap), invalid)
