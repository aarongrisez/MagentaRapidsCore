# Magenta Rapids Core

The core library for Magenta Rapids. It stores MIDI in an *environment* and mutates it over time.

- **Backends** (`magenta_rapids.backends`) handle storage. `LocalFileBackend` keeps files under `<root>/unprocessed/`, named by their SHA-1 hash, and writes mutated output to `<root>/processed/`.
- **Mutators** (`magenta_rapids.mutators`) rewrite a MIDI byte stream. `SimpleMutator` shifts note timing a little on each step.
- **Environments** (`magenta_rapids.environment.Environment`) combine a backend and a mutator: `store()` takes in MIDI, and `await mutate(n)` processes everything that's stored.

Part of the [magenta-rapids](https://github.com/aarongrisez/magenta-rapids) monorepo. The architecture model lives in `docs/dsl/workspace.dsl` (Structurizr).

## Install

```bash
pip install "magentarapidscore @ git+https://github.com/aarongrisez/MagentaRapidsCore@v0.3.0"
# MIDI port playback (compiles python-rtmidi, which needs a C++ toolchain; on Linux also ALSA headers):
pip install "magentarapidscore[playback] @ git+https://github.com/aarongrisez/MagentaRapidsCore@v0.3.0"
```

## Library usage

```python
import asyncio
from magenta_rapids.backends import LocalFileBackend
from magenta_rapids.environment import Environment
from magenta_rapids.mutators import SimpleMutator

env = Environment(LocalFileBackend("/data/env"), SimpleMutator())
env.initialize()
with open("song.mid", "rb") as f:
    path = env.store(f)          # raises ValueError if this exact file is already stored
asyncio.run(env.mutate(1))       # writes /data/env/processed/<sha1>.mid
```

## Channels

`magenta_rapids.channels` models a channel's **temporal structure**: a loop with named, addressable sections. Each section has a rule that decides what notes heard in it become on the next pass.

### Channel files

```yaml
slug: main
title: Main
tempo: 96             # BPM
meter: 4/4
length: 16            # bars
sections:
  verse:      { start: "1:1",  end: "9:1",  rule: identity }
  bar5_hit:   { start: "5:1",  end: "5:2",  rule: identity }
  turnaround: { start: "15:1", end: "3:1",  rule: drop }     # wraps past the loop point
limits:
  max_notes_per_pass: 512   # default
```

```python
from magenta_rapids.channels import load_channel_file, next_pass, Note

channel = load_channel_file("main.yaml")
result = next_pass(channel, [Note(tick=0, duration_ticks=480, midi=60, velocity=0.8)], pass_no=0)
result.notes, result.overflow, result.invalid
```

**Time:**
- Positions are `"bar:beat"` or `"bar:beat:tick"`, 1-based, at 480 ticks per quarter note. A beat is one unit of the meter's denominator, so an eighth note in 6/8.
- **Quote positions.** YAML reads an unquoted `1:1` as the number 61, so unquoted positions are rejected.
- As an `end`, `"<length+1>:1"` means the end of the loop. For example, `"9:1"`–`"17:1"` is the last half of a 16-bar loop.

**Sections:**
- A section is the half-open interval `[start, end)` on the loop's circle.
- Sections may overlap arbitrarily; a moment can belong to many sections.
- `end` before `start` wraps past the loop point, and `start == end` is the whole loop.
- Section names are the address: they're unique, non-empty strings, and duplicate keys in the YAML are an error. Quote names YAML would read as something else, such as `on`, `yes`, `1` or `1.10`.

**`next_pass`:**
- **Fan-out:** every section containing a note applies its rule, and all outputs are kept. An output may land anywhere (its tick is taken modulo the loop length). On the following pass it is governed by the sections at its new position.
- **Notes in no section** are let go, so an empty channel stays empty.
- **Duplicates:** identical outputs (same tick, midi and duration) merge, keeping the highest velocity.
- **Cap:** at most `max_notes_per_pass` notes are kept (the earliest), and the rest are reported as `overflow`.
- **Invalid outputs** are dropped and counted as `invalid`. That covers anything that isn't a `Note`, non-integer tick/duration/midi, midi outside 0–127, a non-finite velocity or one outside 0–1, and zero duration.
- **A rule that raises** is counted in `errors` and logged, and the other sections still apply. `next_pass` never raises because of a rule.

### Rules

The built-in rules are `identity` (repeat) and `drop` (let go). Add your own:

```python
from magenta_rapids.channels import Note, register_rule

@register_rule("octave_up")
def octave_up(note, section, pass_no, rng):
    # section.params holds the section's optional `params:` mapping; rng is seeded per pass
    return [Note(note.tick, note.duration_ticks, note.midi + 12, note.velocity, note.origin)]
```

## CLI

```bash
magenta-rapids init   -e /path/to/empty/dir
magenta-rapids store  -e /path/to/env -f song.mid
magenta-rapids mutate -e /path/to/env -n 3
magenta-rapids play   -f /path/to/env/processed/<sha1>.mid   # needs the [playback] extra
```

## Development

The project uses [uv](https://docs.astral.sh/uv/) and supports Python 3.11+. Development defaults to 3.15 (see `.python-version`).

```bash
uv sync
uv run pytest
uv run pylint --fail-under=8 $(git ls-files '*.py' ':!:docs/*')
```
