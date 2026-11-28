"""The pass engine: compute the next pass of a channel's loop.

Fan-out: every section containing a note applies its rule, and every output is
kept. Copies land wherever their rule puts them, so on the following pass they
are governed by the sections at their new position. Notes in no section are
let go, so an empty channel stays empty.

next_pass never raises because of a rule: a rule that raises is counted in
`errors`, and outputs that aren't valid Notes are counted in `invalid`. An
always-on conductor calls this every loop; one bad rule must not silence it.
"""

import logging
import random
from dataclasses import dataclass
from typing import Dict, Iterable, List, Tuple

from .model import Note, Section, contains
from .rules import get_rule
from .spec import Channel

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PassResult:
    """The notes of the next pass, plus what had to be discarded."""

    notes: Tuple[Note, ...]
    overflow: int  # notes removed by the per-pass cap
    invalid: int  # rule outputs that weren't valid Notes (type, range) or weren't a list
    errors: int = 0  # rule calls that raised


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
    invalid = errors = 0

    for note in notes:
        for section in sections_at(channel, note.tick):
            try:
                outputs = get_rule(section.rule)(note, section, pass_no, rng)
            except Exception:  # pylint: disable=broad-exception-caught
                errors += 1
                logger.exception("rule %r failed in section %r", section.rule, section.name)
                continue
            if not isinstance(outputs, (list, tuple)):
                invalid += 1
                continue
            for out in outputs:
                if not isinstance(out, Note) or not out.is_valid():
                    invalid += 1
                    continue
                placed = Note(
                    out.tick % loop, out.duration_ticks, out.midi, float(out.velocity), str(out.origin)
                )
                key = (placed.tick, placed.midi, placed.duration_ticks)
                current = kept.get(key)
                if current is None or placed.velocity > current.velocity:
                    kept[key] = placed

    ordered: List[Note] = sorted(kept.values(), key=lambda x: (x.tick, x.midi, x.duration_ticks))
    cap = channel.max_notes_per_pass
    return PassResult(tuple(ordered[:cap]), max(0, len(ordered) - cap), invalid, errors)
