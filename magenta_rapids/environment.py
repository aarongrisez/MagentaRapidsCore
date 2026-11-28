"""Environment definition for Magenta Rapids. An environment follows
the delegator pattern, and is responsible for delegating to a backend
and a mutator. Backends and mutators are injected into the environment
on initialization, and the environment will call the appropriate methods
on the backend and mutator when necessary.
"""

import logging
import typing as t

logger = logging.getLogger(__name__)


class Environment:
    """A standard Magenta Rapids environment"""

    def __init__(self, backend, mutator):
        self._backend = backend
        self._mutator = mutator

    def initialize(self):
        self._backend.initialize()

    def store(self, file_object: t.BinaryIO, extension="mid"):
        return self._backend.store(file_object, extension)

    async def mutate(self, number_steps):
        """Mutate every stored file. A file that cannot be mutated is logged
        and skipped so it does not block the rest."""
        mutated = {}
        gen = self._backend.retrieve_all()
        async for (file, filename) in gen:
            try:
                mutated[filename] = self._mutator.mutate(file, number_steps)
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception("Skipping %s: could not be mutated", filename)
        for filename, file in mutated.items():
            self._backend.save(file, filename)
