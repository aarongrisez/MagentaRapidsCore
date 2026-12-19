# Magenta Rapids Core

The core library for Magenta Rapids. It stores MIDI in an *environment* and mutates it over time.

- **Backends** (`magenta_rapids.backends`) handle storage. `LocalFileBackend` keeps files under `<root>/unprocessed/`, named by their SHA-1 hash, and writes mutated output to `<root>/processed/`.
- **Mutators** (`magenta_rapids.mutators`) rewrite a MIDI byte stream. `SimpleMutator` shifts note timing a little on each step.
- **Environments** (`magenta_rapids.environment.Environment`) combine a backend and a mutator: `store()` takes in MIDI, and `await mutate(n)` processes everything that's stored.

Part of the [magenta-rapids](https://github.com/aarongrisez/magenta-rapids) monorepo. The environment, backend and mutator API above is the library's original one; the radio uses `magenta_rapids.channels` and `magenta_rapids.proofs` (below). The Structurizr model in `docs/dsl/workspace.dsl` predates channels and is historical.

## Install

```bash
pip install "magentarapidscore @ git+https://github.com/aarongrisez/MagentaRapidsCore@v1.0.0"
# MIDI port playback (compiles python-rtmidi, which needs a C++ toolchain; on Linux also ALSA headers):
pip install "magentarapidscore[playback] @ git+https://github.com/aarongrisez/MagentaRapidsCore@v1.0.0"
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
- A loop may change meter and tempo as it goes (see [Tempo and meter maps](#tempo-and-meter-maps)). Each bar is then measured in its own meter: `length` counts bars of whatever size each has, and a position's beat and tick are checked against the meter of its bar.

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
seed.channel                                       # the design, timed by the file
seed.events, seed.tempo_from_midi, seed.meter_from_midi, seed.end_tick
```

**Events.** Each MIDI note becomes its own single-note event, with origin `seed`. Events that start together, or overlap, stay distinct. Only an identical note at the same moment (same pitch, same onset, e.g. doubled across tracks) collapses into one; it keeps the longer duration and the higher velocity.

**Tempo and meter.** The file's tempos and time signatures become the channel's [tempo map and meter map](#tempo-and-meter-maps), and override the YAML's `tempo` and `meter`:
- Of several at one tick, the last in the file wins, as in any MIDI player. A repeat of the value in force changes nothing.
- A tempo may change at any tick. Tempos must be between 1 and 1000 BPM, in the design and at every change in the MIDI alike. They are kept as BPM to six decimals.
- A time signature must land on a barline of the one before it. Denominators are 1, 2, 4, 8 or 16.
- Where the file's first tempo (or time signature) comes after tick 0, the YAML's holds until then. A file with no tempo (or no time signature) leaves the YAML's alone.
- The loop keeps the YAML's `length` in bars, now of the file's sizes, and each section keeps its `bar:beat:tick`. The YAML's positions are still checked against the YAML's one `meter` first, so they must exist in both.
- Changes at or past the loop's end are dropped: the loop never reaches them.

**Key signatures** are kept as `seed.channel.key_signatures`, `((tick, key), ...)` in file order with mido's key names (`"C#m"`, `"Ab"`). They mean nothing to the engine.

**Length.** `seed.end_tick` is where the file ends (its `end_of_track`), which may be later than its last note. `seed.channel.meter_map.bars_covering(tick)` gives the bars needed to hold that many ticks.

**Conversion.** All tracks are merged. MIDI channels, controllers, program changes and pitch bend are ignored for now. Positions are converted to PPQ 480 by beats. Designs loaded from text can't use YAML aliases (`*name`).

**Errors.** Loading fails on:
- a note starting at or past the loop end;
- a time signature off a barline, or with an unsupported denominator;
- a tempo outside 1–1000 BPM;
- a section whose position doesn't exist in its bar's meter in the file;
- a note-on with no note-off, or the reverse;
- more notes than `max_notes_per_pass`;
- type-2 files;
- unreadable files.

A MIDI with no notes is fine: the channel starts silent.

### Tempo and meter maps

A loop has a **meter map** (the meter of every bar) and a **tempo map** (the tempo at every tick). Both start at tick 0 and restart with the loop. A channel with one tempo and one meter has one-entry maps and behaves exactly as it did before maps existed.

```python
from magenta_rapids.channels import Meter, MeterMap, TempoMap, parse_position

meters = MeterMap.from_changes([(0, Meter(4, 4)), (1920, Meter(5, 16)), (3120, Meter(7, 4))])
meters.position(2519)            # (2, 5, 119): bar, beat, tick within the beat
meters.tick_of(2, 5, 119)        # 2519; a beat the bar doesn't have raises, naming the bar's meter
meters.bar_start(4)              # 3120
meters.ticks_for(6)              # 13200: six bars, the last meter continuing
parse_position("2:5:119", meters, 6)   # a Meter works here too

tempos = TempoMap.from_changes([(0, 120), (1000, 90), (1017, 60)])
tempos.tempo_at(1016)            # 90.0
tempos.ms_at(2017)               # milliseconds from tick 0
tempos.ms_at(5 * 13200 + 7, 13200)     # five loops and 7 ticks in: the map restarts each loop
```

- `from_changes` takes loose `(tick, value)` pairs: the last given at a tick wins and repeats are dropped. The constructors take only a normalised map. Both raise `ChannelSpecError`; a meter change off a barline is reported with its position.
- A tempo holds until the next one (no ramps). Time is integrated in exact rational arithmetic and rounded once, from the start of the loop and of the tempo in force, so it doesn't drift however many passes have gone by.
- A beat is one unit of the bar's own denominator, so a 5/16 bar has five beats of 120 ticks.

On a `Channel`:
- `tempo` and `meter` are the values at tick 0. `tempo_changes` and `meter_changes` hold the later changes, and `tempo_map` and `meter_map` the whole maps.
- `loop_ticks` is the sum of the bars. `loop_ms` is one pass. `ms_at(tick)` is the time of a tick that counts on through the passes.
- `ms_per_tick` is the rate of a one-tempo channel. On a channel whose tempo changes it raises `ValueError`, since no such rate exists.
- `with_maps(tempo_map=, meter_map=)` gives the channel under other maps, with every section at the same `bar:beat:tick`.

Nothing in the engine or the built-in rules is measured in bars or beats: sections and events are ticks on the loop, and `shift` moves an event by a share of its tick. A rule that does measure by the bar should use the bar its event is in (`channel.meter_map.bar_at(event.tick)`).

**What players get.** `Channel.summary()` is unchanged for a channel with one tempo and one meter. Otherwise it adds:

```python
{
    "tempo": 120.00024, "meter": "4/4",        # as before: the values at tick 0
    "length_ticks": 57360, "ppq": 480,         # as before; the loop is the sum of its bars
    "tempo_map": [{"tick": 0, "bpm": 120.00024, "ms": 0.0}, {"tick": 27103, "bpm": 106.991541, "ms": 28232.235...}],
    "length_ms": 63284.068...,                 # one pass; sent with tempo_map
    "meter_map": [{"tick": 0, "bar": 1, "meter": "4/4"}, {"tick": 1920, "bar": 2, "meter": "5/16"}],
    "key_signatures": [{"tick": 0, "key": "C#m"}],
}
```

- `tempo_map` and `length_ms` are sent when the tempo changes, `meter_map` when the meter changes, `key_signatures` when the seed has any.
- `ms` is the time from the loop's start to that change. A tick's time is `passes * length_ms + ms + (tick - change.tick) * 60000 / (bpm * ppq)` for the last change at or before it.
- `bar` is the 1-based bar at which the meter starts.
- A player that reads only `tempo` and `meter` keeps working for one-tempo channels, and mistimes a channel that has maps.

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
