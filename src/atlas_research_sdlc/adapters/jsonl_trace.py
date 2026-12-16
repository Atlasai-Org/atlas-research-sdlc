"""TracePort as one JSONL file per run in .atlasai/traces/, shaped like OpenTelemetry spans.

Attribute names follow the OpenTelemetry GenAI conventions (gen_ai.request.model,
gen_ai.usage.input_tokens, ...) so a later exporter can send the same records to Langfuse or
LangSmith. Every record passes through secret masking before it is written (rule S3).
"""

from __future__ import annotations

import json
import secrets
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from atlas_research_sdlc.utils.content_guard import mask_secrets

_current: ContextVar[tuple[str, str] | None] = ContextVar("atlasai_span", default=None)


class JsonlTrace:
    def __init__(self, traces_dir: Path, known_secrets: Callable[[], list[str]]) -> None:
        self.dir = traces_dir
        self._secrets = known_secrets

    def _file(self, run_id: str) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        return self.dir / f"{run_id}.jsonl"

    def _trace_id(self, run_id: str) -> str:
        # One trace per run; the id is stable so resumes append to the same trace.
        import hashlib

        return hashlib.sha256(run_id.encode()).hexdigest()[:32]

    def _write(self, run_id: str, record: dict[str, Any]) -> None:
        record = mask_secrets(record, self._secrets())
        with self._file(run_id).open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")

    @contextmanager
    def span(
        self, run_id: str, name: str, attributes: dict[str, Any] | None = None
    ) -> Iterator[dict[str, Any]]:
        parent = _current.get()
        span_id = secrets.token_hex(8)
        token = _current.set((run_id, span_id))
        attrs: dict[str, Any] = dict(attributes or {})
        start = time.time_ns()
        status = "OK"
        try:
            yield attrs
        except BaseException as e:
            status = "ERROR"
            attrs["error.type"] = type(e).__name__
            attrs["error.message"] = str(e)
            raise
        finally:
            _current.reset(token)
            self._write(
                run_id,
                {
                    "trace_id": self._trace_id(run_id),
                    "span_id": span_id,
                    "parent_span_id": parent[1] if parent and parent[0] == run_id else None,
                    "name": name,
                    "start_time_unix_nano": start,
                    "end_time_unix_nano": time.time_ns(),
                    "status": status,
                    "attributes": attrs,
                },
            )

    def event(self, run_id: str, name: str, attributes: dict[str, Any] | None = None) -> None:
        parent = _current.get()
        self._write(
            run_id,
            {
                "trace_id": self._trace_id(run_id),
                "span_id": None,
                "parent_span_id": parent[1] if parent and parent[0] == run_id else None,
                "name": name,
                "time_unix_nano": time.time_ns(),
                "attributes": dict(attributes or {}),
            },
        )
