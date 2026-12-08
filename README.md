# Magenta Rapids Core

The core library for Magenta Rapids. It stores MIDI in an *environment* and mutates it over time.

- **Backends** (`magenta_rapids.backends`) handle storage. `LocalFileBackend` keeps files under `<root>/unprocessed/`, named by their SHA-1 hash, and writes mutated output to `<root>/processed/`.
- **Mutators** (`magenta_rapids.mutators`) rewrite a MIDI byte stream. `SimpleMutator` shifts note timing a little on each step.
- **Environments** (`magenta_rapids.environment.Environment`) combine a backend and a mutator: `store()` takes in MIDI, and `await mutate(n)` processes everything that's stored.

Part of the [magenta-rapids](https://github.com/aarongrisez/magenta-rapids) monorepo. The environment, backend and mutator API above is the library's original one; the radio uses `magenta_rapids.channels` and `magenta_rapids.proofs` (below). The Structurizr model in `docs/dsl/workspace.dsl` predates channels and is historical.

## Install

```bash
pip install "magentarapidscore @ git+https://github.com/aarongrisez/MagentaRapidsCore@v0.9.0"
# MIDI port playback (compiles python-rtmidi, which needs a C++ toolchain; on Linux also ALSA headers):
pip install "magentarapidscore[playback] @ git+https://github.com/aarongrisez/MagentaRapidsCore@v0.9.0"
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

`magenta_rapids.channels` models a channel's **temporal structure**: a loop of **events** with named, addressable sections. Each section has a rule that decides what events starting in it become on the next pass.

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
from magenta_rapids.channels import Event, Note, load_channel_file, next_pass

channel = load_channel_file("main.yaml")
c_major = Event(tick=0, notes=(Note(0, 480, 60, 0.8), Note(0, 480, 64, 0.8), Note(0, 480, 67, 0.8)))
melody = Event(tick=1920, notes=(Note(0, 240, 72, 0.7), Note(240, 240, 74, 0.7)))
result = next_pass(channel, [c_major, melody, Event.single(3840, 480, 60, 0.8)], pass_no=0)
result.events, result.overflow, result.invalid, result.errors
```

**Events:**
- The loop holds **events**: an onset `tick` plus one or more `Note`s.
- Each note is placed `offset_ticks` after the onset and has its own `duration_ticks`, `midi` and `velocity`. A single note is an event with one note at offset 0, a chord is several notes at offset 0, and a phrase spreads its notes over several offsets.
- An event's notes may run past the loop point. They sound at `(tick + offset_ticks) mod loop length`.

**Time:**
- Positions are `"bar:beat"` or `"bar:beat:tick"`, 1-based, at 480 ticks per quarter note. A beat is one unit of the meter's denominator, so an eighth note in 6/8.
- **Quote positions.** YAML reads an unquoted `1:1` as the number 61, so unquoted positions are rejected.
- As an `end`, `"<length+1>:1"` means the end of the loop. For example, `"9:1"`–`"17:1"` is the last half of a 16-bar loop.

**Sections:**
- A section is the half-open interval `[start, end)` on the loop's circle.
- Sections may overlap arbitrarily; a moment can belong to many sections.
- `end` before `start` wraps past the loop point, and `start == end` is the whole loop.
- Section names are the address: they're unique, non-empty strings, and duplicate keys in the YAML are an error. Quote names YAML would read as something else, such as `on`, `yes`, `1` or `1.10`.
- **An event's onset decides membership.** Only the sections containing `event.tick` apply their rules to it, and the whole event travels as one unit, even when its notes run into other sections.

**`next_pass`:**
- **Fan-out:** every section containing an event's onset applies its rule, and all outputs are kept. An output event may land anywhere (its tick is taken modulo the loop length). On the following pass it is governed by the sections at its new onset.
- **Events whose onset is in no section** are let go, so an empty channel stays empty.
- **Duplicates:** identical outputs merge, meaning the same onset and the same notes in any order, ignoring velocity. The version with the highest velocity is kept.
- **Cap:** `max_notes_per_pass` counts **notes** across events. Events are kept in order (earliest first) while their notes fit; any that don't fit are dropped whole, never truncated, and counted as `overflow`.
- **Invalid outputs** are dropped and counted as `invalid`. That covers anything that isn't an `Event`, an empty event, `notes` not given as a tuple, a negative offset, non-integer tick/offset/duration/midi, midi outside 0–127, a non-finite velocity or one outside 0–1, and zero duration.
- **A rule that raises** is counted in `errors` and logged, and the other sections still apply. `next_pass` never raises because of a rule.

### Bundles and seeds

A format 1 channel is a YAML design plus a MIDI file of **starting content** (the seed). The radio no longer runs format 1: channels are published as the Channel Studio's format 2 bundles ([MagentaRapidsStudio](https://github.com/aarongrisez/MagentaRapidsStudio)), and the Studio uses these loaders to upgrade format 1 channels and to read MIDI seeds.

```python
from magenta_rapids.channels import load_channel_yaml, load_seed

channel = load_channel_yaml(design_bytes)          # errors start with "channel.yaml: "
seed = load_seed(midi_bytes, channel)              # errors start with "seed.mid: "
seed.channel.tempo, seed.tempo_from_midi, seed.events
```

**Events.** Each MIDI note becomes its own single-note event, with origin `seed`. Events that start together, or overlap, stay distinct. Only an identical note at the same moment (same pitch, same onset, e.g. doubled across tracks) collapses into one; it keeps the longer duration and the higher velocity.

**Tempo.** A tempo at the very start of the MIDI overrides the YAML's `tempo`. A tempo change later in the file is an error, since a channel has one tempo. Tempos must be between 1 and 1000 BPM, in the design and the MIDI alike. Designs loaded from text can't use YAML aliases (`*name`).

**Conversion.** All tracks are merged, and MIDI channels and program changes are ignored for now. Positions are converted to PPQ 480 by beats.

**Errors.** Loading fails on:
- a note starting at or past the loop end;
- a note-on with no note-off, or the reverse;
- more notes than `max_notes_per_pass`;
- type-2 files;
- unreadable files.

A MIDI with no notes is fine: the channel starts silent.

### Rules

The built-in rules are `identity` (repeat), `drop` (let go) and `shift`: each pass it pushes an event later by a random p% of its position in the loop (p up to the section param `max_percent`, default 10) and lengthens its notes by the same p%, so later notes drift further and wrap past the loop point. A rule receives a whole event and returns zero or more events: it can move, transpose or reshape an event, split it, or drop it.

```python
from magenta_rapids.channels import Event, Note, register_rule

@register_rule("octave_up")
def octave_up(event, section, pass_no, rng):
    # section.params holds the section's optional `params:` mapping; rng is seeded per pass
    notes = tuple(Note(n.offset_ticks, n.duration_ticks, min(n.midi + 12, 127), n.velocity) for n in event.notes)
    return [Event(event.tick, notes, event.origin)]
```

Rules don't handle provenance. The engine keeps the input event's `id`, `by`, `born` and `origin` on its first output. Further outputs become `<id>/<pass>.1`, `<id>/<pass>.2`, and so on, where `<pass>` is the pass they are born into. The pass in the id keeps it unique when the same event splits again on a later pass.

### Facts and fold (event sourcing)

Each event carries its provenance:
- `id` is stable for its whole life;
- `by` is the contributing user, or None for seed events;
- `born` is the `(epoch, pass_no)` it was first heard on;
- `age` is how many passes it has been announced on.

`next_pass(...)` returns, besides the events, the **facts** that explain them:

| fact | meaning |
|---|---|
| `Transformed` | a rule moved or reshaped the event |
| `Spawned` | a rule produced an extra event from it |
| `Collapsed` | an identical note at the same moment won (louder, then the lower id) |
| `Dropped` | it ended, with a reason: `rule`, `cap`, `invalid`, `error`, `unsectioned`, `fresh`, `fork`, `join` or `length` |
| `Crossed` | a join brought an event into this branch from branch id `from`. `event.id` equals the fact's `id`; for the extra version of `differs: both` it is a new id, and `twin` names the other version |

An event left unchanged gets no fact. A channel's log is a sequence of `Batch`es (`genesis`, `pass`, `closing`, `skip`, `fork` or `end`). Every batch carries `branch` (the line's serial, an int, 0 for the root) and `v: 3`, the only version read. `Batch.from_dict(data, parse_fact=fact_from_dict)` takes a caller's own fact parser and keeps those checks.

A braided channel has one line of batches per branch. A fork always ends the parent's line with an `end` batch numbered *n* (its last contributions, and the `forked` fact, which Core doesn't parse). Every child, even one that keeps the parent's id and seed, is a new line with a new serial; its first batch is a `fork` batch numbered *n*, folded (like a `pass`) from the parent's state after that `end`. Nothing follows an `end`. `fold_line(base, batches)` folds one whole line and checks this shape. `Seeded` and `Contributed` facts bring events in.

`fold(state, batch)` replays one batch without running any rule, so history stays valid when rules change:

```python
from magenta_rapids.channels import Batch, LogState, fold, next_pass
from magenta_rapids.channels.facts import Contributed

result = next_pass(channel, events + heard, pass_no)
batch = Batch("main", epoch, pass_no, version, starts_at,
              tuple(Contributed(e.id, e, e.by, at) for e in heard) + result.facts, "pass", branch=0)
assert fold(LogState(tuple(events), ()), batch).events == result.events
```

`seed_ids(events, version)` gives seed events the ids `s<version>.<n>`. `new_contribution_id()` gives `c.<96 random bits>`.

## Conductor proofs

A conductor authenticates each request with a proof signed by its own Ed25519 key. Proofs are DPoP-style (RFC 9449), and the private key never leaves the conductor.

```python
from magenta_rapids.proofs import generate_key, public_key_b64, make_proof, verify_proof, peek_kid

key = generate_key()                      # PEM; keep it on the conductor
register_me = public_key_b64(key)         # 32 bytes, base64url: registered in the admin
proof = make_proof(key, kid=conductor_id, method="PUT", url=url, body=body)  # header MR-Proof

claims = verify_proof(proof, public_key=registered_key, method="PUT", path=request_path, body=body)
```

`verify_proof` checks:
- the signature;
- `typ` and `alg`;
- the method;
- the path, but not the scheme or host, since proxies rewrite those;
- freshness, within ±60 s;
- the body hash.

The caller looks the key up by `peek_kid(proof)`, and must remember each `claims.jti` for `NONCE_TTL_SECONDS` and refuse a repeat.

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
