# Changelog

## 0.9.0

- Every batch carries `branch` (an int, the line's serial; 0 for the root) and `v: 3`, the only version read. `Batch` validates both, and that `genesis` is branch 0's and `fork` a child's.
- New batch kinds `fork` and `end`. A fork always ends the parent's line with an `end` batch; every child is a new line starting with a `fork` batch, folded from the parent's state after that `end`. `fold` treats `fork` like `pass` and `end` like `closing` (which now refuses facts other than `contributed` and `dropped`). `fold_line` folds one line and checks its shape.
- New `crossed` fact (`event.id == id`, `from` a branch id, optional `twin`).
- Drop reasons gain `fork`, `join` and `length`, a deliberate deviation from the spec's section 17.
- `Batch.from_dict(data, parse_fact=fact_from_dict)` lets a caller with facts of its own reuse the envelope checks.
- Core folds the Core facts and `crossed`. A format 2 log also carries engine facts (`generated`, `merged`, `state`, `transition`, and so on) that the engine's own fold handles on top.
