"""What runs inside an engine process of the server (see app/runs.py). Light to import: each process loads only the engine."""

import multiprocessing
import os
import threading

from .runner import execute
from .store import Store

_store: Store | None = None
_stop = None


def prepare(path: str, stop) -> None:
    global _store, _stop
    _store, _stop = Store(path), stop
    threading.Thread(target=_leave_with_the_server, daemon=True).start()


def _leave_with_the_server() -> None:
    """If the server is killed, a run left alone would go on writing over what the next server marks as interrupted."""
    multiprocessing.parent_process().join()
    os._exit(1)


def run(project: str, run_id: str) -> str:
    return execute(_store, project, run_id, _stop.is_set)
