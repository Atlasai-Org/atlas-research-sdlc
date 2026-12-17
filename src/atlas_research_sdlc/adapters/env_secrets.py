"""SecretStorePort backed by environment variables (a keychain adapter can come later)."""

from __future__ import annotations

import os
from collections.abc import Iterable


class EnvSecrets:
    def __init__(self, names: Iterable[str], environ: dict[str, str] | None = None) -> None:
        self._names = list(names)
        self._env = environ if environ is not None else os.environ

    def get(self, name: str) -> str | None:
        return self._env.get(name) or None

    def known_values(self) -> list[str]:
        vals = [self._env.get(n, "") for n in self._names]
        # Also mask anything that looks like a key in the environment, by name.
        for k, v in self._env.items():
            if any(w in k.upper() for w in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")):
                vals.append(v)
        return [v for v in vals if v]
