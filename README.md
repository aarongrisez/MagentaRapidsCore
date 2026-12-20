# Magenta Rapids Core

The core library for Magenta Rapids: the pieces a channel is made of, and conductor proofs.

- **`magenta_rapids.channels`**: events and notes, meters, tempo and meter maps, `bar:beat:tick` positions, spans on a loop, and the event-sourced channel log (facts, batches and the fold).
- **`magenta_rapids.proofs`**: Ed25519 conductor proofs.

Part of the [magenta-rapids](https://github.com/aarongrisez/magenta-rapids) monorepo. Core doesn't say what a channel is. A channel's scenes, patches, form and braid, the passes that run them and the files they are read from all belong to the Channel Studio engine ([MagentaRapidsStudio](https://github.com/aarongrisez/MagentaRapidsStudio)), which is built on these pieces.

## Install

```bash
pip install "magentarapidscore @ git+https://github.com/aarongrisez/MagentaRapidsCore@v1.0.0"
```

## Events

The unit in a loop is an **event**: an onset (`tick`) plus one or more **notes**, each placed relative to the onset. A single note is an event with one note at offset 0; a chord is several notes at offset 0; a phrase spreads its notes over several offsets.

```python
from magenta_rapids.channels import Event, Note, contains

c_major = Event(tick=0, notes=(Note(0, 480, 60, 0.8), Note(0, 480, 64, 0.8), Note(0, 480, 67, 0.8)))
melody = Event(tick=1920, notes=(Note(0, 240, 72, 0.7), Note(240, 240, 74, 0.7)))
single = Event.single(3840, 480, 60, 0.8)

c_major.is_valid()                 # integer ticks, MIDI 0-127, velocity 0-1
melody.span_ticks                  # 480: from the onset to the end of the last note
melody.key()                       # identity for dedupe and ordering: onset plus notes, not velocity
Event.from_dict(melody.to_dict())  # the wire form
```

`contains(start_tick, end_tick, tick, loop_ticks)` says whether a loop position lies in the half-open span `[start_tick, end_tick)` on the loop's circle. An end before the start wraps past the loop point, and a start equal to the end is the whole loop.

## Time

Positions are integer ticks at `PPQ` = 480 ticks per quarter note. A `Meter` is `N/D` with `D` in 1, 2, 4, 8 or 16 (`parse_meter("6/8")`), and a beat is one unit of its denominator.

A loop has a **meter map** (the meter of every bar) and a **tempo map** (the tempo at every tick). Both start at tick 0 and restart with the loop.

```python
from magenta_rapids.channels import Meter, MeterMap, TempoMap, parse_position

meters = MeterMap.from_changes([(0, Meter(4, 4)), (1920, Meter(5, 16)), (3120, Meter(7, 4))])
meters.position(2519)            # (2, 5, 119): bar, beat, tick within the beat
meters.tick_of(2, 5, 119)        # 2519; a beat the bar doesn't have raises, naming the bar's meter
meters.bar_start(4)              # 3120
meters.ticks_for(6)              # 13200: six bars, the last meter continuing
meters.bars_covering(13201)      # 7: the bars it takes to reach that tick
parse_position("2:5:119", meters, 6)   # a Meter works here too

tempos = TempoMap.from_changes([(0, 120), (1000, 90), (1017, 60)])
tempos.tempo_at(1016)            # 90.0
tempos.ms_at(2017)               # milliseconds from tick 0
tempos.ms_at(5 * 13200 + 7, 13200)     # five loops and 7 ticks in: the map restarts each loop
```

- `from_changes` takes loose `(tick, value)` pairs: the last given at a tick wins and repeats are dropped. The constructors take only a normalised map, and `single` makes a one-entry map. All raise `ChannelSpecError`.
- A meter starts on a barline of the meter before it. A change off a barline is an error that gives its position: `meter change to 3/4 at 2:5 (tick 2400) is not on a barline: bar 2 is 5/16, from tick 1920 to 2520`.
- A tempo may start at any tick, is between `MIN_TEMPO` and `MAX_TEMPO` (1 and 1000 BPM), and holds until the next one (no ramps).
- Time is integrated in exact rational arithmetic and rounded once, from the start of the loop and of the tempo in force, so it doesn't drift however many passes have gone by.
- A beat is one unit of the bar's own denominator, so a 5/16 bar has five beats of 120 ticks.
- `to_list()` gives the wire form: `[{"tick", "bar", "meter"}]` for meters, where `bar` is the 1-based bar the meter starts at, and `[{"tick", "bpm", "ms"}]` for tempos, where `ms` is the time from the loop's start to the change.

## The channel log (event sourcing)

Each event carries its provenance:
- `id` is stable for its whole life;
- `by` is the contributing user, or None for seed events;
- `born` is the `(epoch, pass_no)` it was first heard on;
- `age` is how many passes it has been announced on.

A pass records, besides its events, the **facts** that explain them:

| fact | meaning |
|---|---|
| `Seeded` | a seed event entered |
| `Contributed` | a contributor's event entered |
| `Transformed` | the event was moved or reshaped |
| `Spawned` | an extra event was made from it |
| `Collapsed` | an identical note at the same moment won (louder, then the lower id) |
| `Dropped` | it ended, with a reason: `rule`, `cap`, `invalid`, `error`, `unsectioned`, `fresh`, `fork`, `join` or `length` |
| `Crossed` | a join brought an event into this branch from branch id `from`. `event.id` equals the fact's `id`; for the extra version of `differs: both` it is a new id, and `twin` names the other version |

An event left unchanged gets no fact. Facts record outcomes (the notes after a change, what was dropped and why), never instructions, so a log stays valid when whatever made it changes. A channel's log is a sequence of `Batch`es (`genesis`, `pass`, `closing`, `skip`, `fork` or `end`). Every batch carries `branch` (the line's serial, an int, 0 for the root) and `v: 3`, the only version read. `Batch.from_dict(data, parse_fact=fact_from_dict)` takes a caller's own fact parser and keeps those checks.

A braided channel has one line of batches per branch. A fork always ends the parent's line with an `end` batch numbered *n* (its last contributions, and the `forked` fact, which Core doesn't parse). Every child, even one that keeps the parent's id and seed, is a new line with a new serial; its first batch is a `fork` batch numbered *n*, folded (like a `pass`) from the parent's state after that `end`. Nothing follows an `end`. `fold_line(base, batches)` folds one whole line and checks this shape.

`fold(state, batch)` replays one batch from its facts alone:

```python
from magenta_rapids.channels import Batch, Event, LogState, fold
from magenta_rapids.channels.facts import Contributed, Dropped

kept = Event.single(0, 480, 60, 0.8).with_(id="s1.1")
gone = Event.single(480, 480, 62, 0.8).with_(id="s1.2")
heard = Event.single(960, 480, 64, 0.8).with_(id="c.1", by="a-listener")
batch = Batch("main", epoch, pass_no, version, starts_at,
              (Contributed(heard.id, heard, heard.by, at), Dropped(gone.id, "rule")), "pass", branch=0)
[e.id for e in fold(LogState((kept, gone), ()), batch).events]   # ["s1.1", "c.1"]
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

## Development

The project uses [uv](https://docs.astral.sh/uv/) and supports Python 3.11+. Development defaults to 3.15 (see `.python-version`).

```bash
uv sync
uv run pytest
uv run pylint --fail-under=8 $(git ls-files '*.py')
```
