import asyncio
import logging
from dataclasses import dataclass

logger = logging.getLogger("coderev.queue")


@dataclass
class ReviewJobMessage:
    job_id: str
    diff: str


class ReviewQueue:
    """
    Single-consumer in-process job queue. Ollama can only usefully serve one
    request at a time locally, so strict serialization (not just low
    concurrency) is the point — this replaces Celery/Redis entirely.
    """

    def __init__(self) -> None:
        self._queue: "asyncio.Queue[ReviewJobMessage]" = asyncio.Queue()
        self._worker_task: asyncio.Task | None = None

    def start(self) -> None:
        self._worker_task = asyncio.create_task(self._consume(), name="review-queue-worker")

    async def stop(self) -> None:
        if self._worker_task:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass

    async def enqueue(self, job_id: str, diff: str) -> None:
        await self._queue.put(ReviewJobMessage(job_id=job_id, diff=diff))

    async def _consume(self) -> None:
        from workers.pipeline import run_review

        while True:
            msg = await self._queue.get()
            try:
                await run_review(msg.job_id, msg.diff)
            except Exception:
                logger.exception("review job %s failed", msg.job_id)
            finally:
                self._queue.task_done()


review_queue = ReviewQueue()
