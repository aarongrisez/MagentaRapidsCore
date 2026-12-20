# Changelog

## 1.0.0

Core is now only the pieces a channel is made of, with tempo maps and meter maps added to them. Format 1 and everything that served it is removed, and so is the library's original environment API. What a channel is, the passes that run it and the files it is read from belong to the Channel Studio engine.

**Removed**

- Format 1 channels: `Channel`, `load_channel`, `load_channel_file`, `load_channel_yaml`, `spec_hash`, `DEFAULT_MAX_NOTES_PER_PASS`, `Seed` and `load_seed`. Core no longer reads YAML or MIDI.
- Core's own passes: `next_pass`, `PassResult` and `sections_at`.
- The rule registry: `Rule`, `get_rule`, `register_rule`, `rule_names`, and the rules `identity`, `drop` and `shift`.
- `Section`. `contains` now takes the span itself: `contains(start_tick, end_tick, tick, loop_ticks)`.
- The environment API and its command line: `magenta_rapids.backends`, `environment`, `mutators`, `validators`, `decorators`, `file_utilities`, `cli`, the `magenta-rapids` command and the `playback` extra. The Structurizr model and the Sphinx setup in `docs/` went with them.
- The dependencies `click`, `mido` and `pyyaml`. Core needs only `pyjwt[crypto]`.

**What changes for consumers**

- Anything that imported a removed name must stop before moving to this release. The Studio engine checks seed MIDI files itself, no longer wraps Core's rules as nodes, and no longer upgrades format 1 channels.
- `import magenta_rapids` no longer imports the command line.
- The channel log is unchanged: `Batch`, the facts, `fold`, `fold_line`, the drop reasons and `v: 3` are as in 0.9.0, so stored logs read as before. `Event`, `Note`, `Meter`, `parse_meter`, `PPQ`, `ChannelSpecError` and `magenta_rapids.proofs` are unchanged too.

**New**

- `MeterMap`: the meter of every bar of a loop. `from_changes`, `single`, `meter_at`, `meter_of`, `bar_start`, `bar_at`, `position`, `tick_of`, `format`, `ticks_for`, `bars_covering`, `before`, `to_list`. A meter starts on a barline of the meter before it, and the last one continues for as long as the loop does. A change off a barline is an error that gives its position.
- `TempoMap`: the tempo at every tick of a loop. `from_changes`, `single`, `tempo_at`, `ms_at(tick, loop_ticks=None)`, `before`, `to_list`. A tempo may start at any tick and is between `MIN_TEMPO` and `MAX_TEMPO` (1 and 1000 BPM, now exported).
- `parse_position` takes a `MeterMap` as well as a `Meter`. Position errors name the bar's meter: `beat 6 > 5 beats per bar (bar 2 is 5/16)`.

**Timing**

- A tempo holds until the next (piecewise constant; no ramps). Tick to milliseconds integrates the map in exact rational arithmetic and rounds once, from the start of the loop and of the tempo in force. The map restarts every loop, and time doesn't drift across passes.
- No milliseconds-to-tick inverse yet.

## 0.9.0

- Every batch carries `branch` (an int, the line's serial; 0 for the root) and `v: 3`, the only version read. `Batch` validates both, and that `genesis` is branch 0's and `fork` a child's.
- New batch kinds `fork` and `end`. A fork always ends the parent's line with an `end` batch; every child is a new line starting with a `fork` batch, folded from the parent's state after that `end`. `fold` treats `fork` like `pass` and `end` like `closing` (which now refuses facts other than `contributed` and `dropped`). `fold_line` folds one line and checks its shape.
- New `crossed` fact (`event.id == id`, `from` a branch id, optional `twin`).
- Drop reasons gain `fork`, `join` and `length`, a deliberate deviation from the spec's section 17.
- `Batch.from_dict(data, parse_fact=fact_from_dict)` lets a caller with facts of its own reuse the envelope checks.
- Core folds the Core facts and `crossed`. A format 2 log also carries engine facts (`generated`, `merged`, `state`, `transition`, and so on) that the engine's own fold handles on top.
