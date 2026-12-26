import asyncio
import logging
from typing import Any, Coroutine, Optional, Set

_DEFAULT_LOGGER = logging.getLogger("background_tasks")
_BACKGROUND_TASKS: Set[asyncio.Task] = set()


def spawn_background_task(
    coro: Coroutine[Any, Any, Any],
    *,
    name: Optional[str] = None,
    task_logger: Optional[logging.Logger] = None,
    registry: Optional[Set[asyncio.Task]] = None,
) -> Optional[asyncio.Task]:
    """Schedule a coroutine as a supervised background task with a strong reference and exception retrieval."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        # close the unawaited coroutine so python doesn't warn on gc
        if hasattr(coro, "close"):
            coro.close()
        return None

    target_set = registry if registry is not None else _BACKGROUND_TASKS
    try:
        task = asyncio.create_task(coro, name=name) if name else asyncio.create_task(coro)
    except TypeError:
        task = asyncio.create_task(coro)
    target_set.add(task)
    log = task_logger or _DEFAULT_LOGGER

    def _on_done(done_task: asyncio.Task) -> None:
        target_set.discard(done_task)
        if done_task.cancelled():
            return
        try:
            exc = done_task.exception()
        except Exception:
            return
        if exc is not None:
            label = name or (done_task.get_name() if hasattr(done_task, "get_name") else "background_task")
            log.debug(f"Background task '{label}' exited with error: {type(exc).__name__}: {exc}")

    task.add_done_callback(_on_done)
    return task
