"""Errors the core raises. Adapters translate their own failures into these."""


class AtlasError(Exception):
    """Base class for every error ATLAS reports to the user."""


class ConfigError(AtlasError):
    """atlasai.yaml, a playbook or an agent file is missing or invalid."""


class PolicyViolation(AtlasError):
    """An agent tried to do something its policy does not allow."""


class BudgetExceeded(AtlasError):
    """The run's token cap is spent (rule S2)."""


class StaleApproval(AtlasError):
    """An artifact changed after it was approved or shown at the gate (rule S4)."""


class SchemaMismatch(AtlasError):
    """A run was started by an incompatible ATLAS version (rule S7)."""


class RunLocked(AtlasError):
    """Another process holds this run (rule S8)."""


class RunNotFound(AtlasError):
    """No run with that ID exists in this project."""


class ConcurrentWrite(AtlasError):
    """Another process changed the git branch while this one was committing to it."""


class SearchUnavailable(AtlasError):
    """Web search or fetch was asked for but no search provider is configured."""


class ModelCallFailed(AtlasError):
    """A model request failed for a reason a new attempt might fix. The harness retries it."""


class ModelUnavailable(AtlasError):
    """The provider is rate-limiting, overloaded or unreachable (429, 5xx, timeout).

    Not retried at once: an immediate retry hits the same limit. It stops the stage; the run keeps
    its last checkpoint, so `atlasai resume` continues it once the provider recovers.
    """


class RunExists(AtlasError):
    """A run with that ID is already recorded."""
