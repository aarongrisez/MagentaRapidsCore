# Magenta Rapids Core

The core library for Magenta Rapids. It stores MIDI in an *environment* and mutates it over time.

- **Backends** (`magenta_rapids.backends`) handle storage. `LocalFileBackend` keeps files under `<root>/unprocessed/`, named by their SHA-1 hash, and writes mutated output to `<root>/processed/`.
- **Mutators** (`magenta_rapids.mutators`) rewrite a MIDI byte stream. `SimpleMutator` shifts note timing a little on each step.
- **Environments** (`magenta_rapids.environment.Environment`) combine a backend and a mutator: `store()` takes in MIDI, and `await mutate(n)` processes everything that's stored.

Part of the [magenta-rapids](https://github.com/aarongrisez/magenta-rapids) monorepo. The architecture model lives in `docs/dsl/workspace.dsl` (Structurizr).

## Install

```bash
pip install "magentarapidscore @ git+https://github.com/aarongrisez/MagentaRapidsCore@v0.2.0"
# MIDI port playback (compiles python-rtmidi, which needs a C++ toolchain; on Linux also ALSA headers):
pip install "magentarapidscore[playback] @ git+https://github.com/aarongrisez/MagentaRapidsCore@v0.2.0"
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
