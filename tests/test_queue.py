import asyncio

from workers.queue import ReviewQueue


def test_jobs_run_strictly_serially(monkeypatch):
    """
    Ollama can only usefully serve one request at a time locally — this
    proves the queue never lets two jobs' work overlap, without needing
    Celery's worker_concurrency=1 to enforce it.
    """
    active = 0
    max_concurrent_seen = 0
    order = []

    async def fake_run_review(job_id, diff):
        nonlocal active, max_concurrent_seen
        active += 1
        max_concurrent_seen = max(max_concurrent_seen, active)
        order.append(f"start:{job_id}")
        await asyncio.sleep(0.05)
        order.append(f"end:{job_id}")
        active -= 1

    monkeypatch.setattr("workers.pipeline.run_review", fake_run_review)

    async def scenario():
        queue = ReviewQueue()
        queue.start()
        await queue.enqueue("job-1", "diff-1")
        await queue.enqueue("job-2", "diff-2")

        # give the consumer time to drain both jobs
        await asyncio.sleep(0.3)
        await queue.stop()

    asyncio.run(scenario())

    assert max_concurrent_seen == 1
    assert order == ["start:job-1", "end:job-1", "start:job-2", "end:job-2"]
