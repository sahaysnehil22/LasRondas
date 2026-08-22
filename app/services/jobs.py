import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Protocol
from uuid import uuid4

import structlog

logger = structlog.get_logger(__name__)

JobHandler = Callable[[dict[str, Any]], Awaitable[None]]


class BackgroundJobQueue(Protocol):
    def register_handler(self, task_name: str, handler: JobHandler) -> None: ...
    async def enqueue(self, task_name: str, payload: dict[str, Any], delay_seconds: float = 0.0) -> str: ...


class InMemoryBackgroundJobQueue(BackgroundJobQueue):
    """Lightweight in-process background job runner adapter.

    Enables asynchronous background tasks (reporting retries, future feedback tasks)
    without introducing heavy external message queues like Celery or Redis.
    """

    def __init__(self) -> None:
        self._handlers: dict[str, JobHandler] = {}

    def register_handler(self, task_name: str, handler: JobHandler) -> None:
        self._handlers[task_name] = handler

    async def enqueue(self, task_name: str, payload: dict[str, Any], delay_seconds: float = 0.0) -> str:
        job_id = f"job-{uuid4()}"
        handler = self._handlers.get(task_name)
        if not handler:
            logger.warning("background_job_no_handler", task_name=task_name, job_id=job_id)
            return job_id

        async def _runner() -> None:
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)
            try:
                await handler(payload)
                logger.info("background_job_completed", task_name=task_name, job_id=job_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("background_job_failed", task_name=task_name, job_id=job_id, error=str(exc))

        asyncio.create_task(_runner())
        return job_id
