# Braid fixtures in Core

Copies of the `expected/` directory of all four variants of the "Estuary" golden fixture
(`estuary`, `estuary-light`, `estuary-below/stay`, `estuary-below/shore`), from the studio
engine's `tests/fixtures/braids/`. `tests/channels/test_braid_estuary.py` pins each copy's
sha256, and the realtime package keeps byte-identical copies. Change all copies together, or
none. Never regenerate them from an engine; the fixture is written by hand from the spec.
