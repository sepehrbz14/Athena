"""Test helpers that preserve unrelated inherited process environment."""
from __future__ import annotations

import os
from collections.abc import Mapping


class ScopedEnvironment:
    """Temporarily set selected variables without clearing the full environment."""

    def __init__(self, updates: Mapping[str, str]):
        self.updates = dict(updates)
        self.original = {
            key: (key in os.environ, os.environ.get(key))
            for key in self.updates
        }

    def start(self):
        os.environ.update(self.updates)
        return self

    def stop(self):
        self.__exit__(None, None, None)

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc_value, traceback):
        for key, (was_present, value) in self.original.items():
            if was_present:
                os.environ[key] = value
            else:
                os.environ.pop(key, None)
        return False
