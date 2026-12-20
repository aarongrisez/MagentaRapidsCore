# Changelog

## 1.0.0

Tempo maps and meter maps. A channel's loop may change tempo at any tick and meter at any barline. This changes what channel timing means, so it is a major version: a consumer that assumes one tempo and one meter is wrong for a channel that has maps. A channel with one tempo and one meter behaves exactly as in 0.9.0: the same loop, hash, `summary()`, passes and facts, byte for byte (`tests/channels/test_single_tempo_regression.py`).

**What changes for consumers**

- `load_seed` no longer refuses a MIDI whose tempo changes. It reads every `set_tempo` and `time_signature` into the returned channel's tempo map and meter map. Of several at one tick the last in the file wins; repeats are dropped. Two different tempos at tick 0 used to be an error and are now last-wins.
- **The MIDI's time signatures now override the YAML's `meter`**, as its first tempo always overrode `tempo`. Until now time signatures were ignored. A bundle whose MIDI states a meter other than its YAML's gets the MIDI's: its loop length in ticks changes and its sections move to the same `bar:beat:tick` in the new bars. A MIDI with no time signature is read as before.
- A time signature off a barline of the meter before it, or with a denominator other than 1, 2, 4, 8 or 16, is an error. A tempo outside 1–1000 BPM is an error wherever it is in the file. Errors give the position.
- `Channel.loop_ticks` is the sum of the bars, each in its own meter. `length_bars * meter.ticks_per_bar` is only right for one meter. If the meter map ends before the loop, its last meter continues.
- `Channel.tempo` and `Channel.meter` are the values at tick 0. `Channel.ms_per_tick` works for one tempo and raises `ValueError` when the tempo changes; use `Channel.ms_at(tick)` and `Channel.loop_ms`.
- `Channel.summary()` adds `tempo_map` and `length_ms` (when the tempo changes), `meter_map` (when the meter changes) and `key_signatures` (when the seed has any). `tempo` and `meter` stay, as the values at tick 0. A one-tempo, one-meter channel sends exactly the keys it did. The README documents the shape.
- `spec_hash` covers the maps and key signatures of a channel that has them, and is unchanged for one that doesn't.
- `Channel` validates when it is made: its maps must hold (in order, on barlines, in bounds, inside the loop).
- Position errors now name the bar's meter: `beat 6 > 5 beats per bar (bar 2 is 5/16)`.

**New**

- `MeterMap` and `TempoMap` (`magenta_rapids.channels`): `from_changes`, `single`, `before`, `to_list`; `MeterMap.meter_at`, `meter_of`, `bar_start`, `bar_at`, `position`, `tick_of`, `format`, `ticks_for`, `bars_covering`; `TempoMap.tempo_at`, `ms_at(tick, loop_ticks=None)`.
- `parse_position` takes a `MeterMap` as well as a `Meter`.
- `Channel.tempo_changes`, `meter_changes`, `key_signatures`, `tempo_map`, `meter_map`, `loop_ms`, `ms_at`, `with_maps`.
- `Seed.meter_from_midi` and `Seed.end_tick` (where the file ends, which may be after its last note).
- `MIN_TEMPO` and `MAX_TEMPO` are exported.

**Timing**

- A tempo holds until the next (piecewise constant; no ramps). Tick to milliseconds integrates the map in exact rational arithmetic and rounds once, from the start of the loop and of the tempo in force. The map restarts every loop, and time doesn't drift across passes.
- MIDI tempos are kept as BPM to six decimals, as before. Against the file's own microseconds per beat that is under a microsecond over a minute.

**Rules, events, passes**

- Unchanged. Nothing in the engine or the built-in rules is measured in bars or beats: sections and events are ticks on the loop, and `shift` moves an event by a share of its tick. A rule that does measure by the bar is defined against the bar its event is in (`channel.meter_map.bar_at(event.tick)`).
- Key signatures are positioned metadata with no meaning to the engine. Controllers, program changes and pitch bend are still ignored.

**Not done**

- No YAML form for the maps: a design gives one `tempo` and one `meter`, and maps come from the MIDI (or `Channel.with_maps`). A design's section positions are checked against its one `meter` before the MIDI's meters, so they must exist in both.
- No milliseconds-to-tick inverse.

## 0.9.0

- Every batch carries `branch` (an int, the line's serial; 0 for the root) and `v: 3`, the only version read. `Batch` validates both, and that `genesis` is branch 0's and `fork` a child's.
- New batch kinds `fork` and `end`. A fork always ends the parent's line with an `end` batch; every child is a new line starting with a `fork` batch, folded from the parent's state after that `end`. `fold` treats `fork` like `pass` and `end` like `closing` (which now refuses facts other than `contributed` and `dropped`). `fold_line` folds one line and checks its shape.
- New `crossed` fact (`event.id == id`, `from` a branch id, optional `twin`).
- Drop reasons gain `fork`, `join` and `length`, a deliberate deviation from the spec's section 17.
- `Batch.from_dict(data, parse_fact=fact_from_dict)` lets a caller with facts of its own reuse the envelope checks.
- Core folds the Core facts and `crossed`. A format 2 log also carries engine facts (`generated`, `merged`, `state`, `transition`, and so on) that the engine's own fold handles on top.
