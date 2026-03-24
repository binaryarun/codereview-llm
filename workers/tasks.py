import time
from datetime import datetime, timezone

from celery.exceptions import SoftTimeLimitExceeded
from workers.celery_app import celery_app
from workers.chunker import chunk_diff
from workers.ollama_client import call_ollama, unload_model
from workers.parser import parse_response
from api.database import SessionLocal
from api.models import ReviewJob, ReviewResult


@celery_app.task(bind=True, max_retries=3, default_retry_delay=5)
def review_task(self, job_id: str, diff: str):
    db = SessionLocal()
    try:
        job = db.get(ReviewJob, job_id)
        if not job:
            return

        job.status = "processing"
        db.commit()

        started_at = time.time()
        chunks = chunk_diff(diff)

        for i, chunk in enumerate(chunks, start=1):
            # Update progress so developer knows which chunk is running
            job.status = f"processing ({i}/{len(chunks)})"
            db.commit()

            # Call Ollama for this chunk
            raw = call_ollama(chunk.content)
            print("*******************************************************")
            print(f"RAW RESPONSE: {raw}") 
            findings = parse_response(raw)
            print(f"FINDINGS: {findings}")

            # Unload model after each chunk — forces fresh state for next chunk
            unload_model()
            time.sleep(5)  # give Ollama time to fully unload

            # Save findings immediately after each chunk completes
            for finding in findings:
                result = ReviewResult(
                    job_id     = job_id,
                    line_start = finding.line_start,
                    line_end   = finding.line_end,
                    severity   = finding.severity,
                    category   = finding.category,
                    comment    = finding.comment,
                    suggestion = finding.suggestion,
                )
                db.add(result)
            db.commit()

        # All chunks done
        job.status = "complete"
        job.completed_at = datetime.now(timezone.utc)
        job.duration_ms = int((time.time() - started_at) * 1000)
        db.commit()

    except SoftTimeLimitExceeded:
        job = db.get(ReviewJob, job_id)
        if job:
            job.status = "failed"
            job.completed_at = datetime.now(timezone.utc)
            db.commit()

    except Exception as exc:
        job = db.get(ReviewJob, job_id)
        if job:
            job.status = "failed"
            db.commit()
        raise self.retry(exc=exc)

    finally:
        db.close()