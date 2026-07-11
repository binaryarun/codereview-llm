import asyncio
import hashlib
import logging
import time
import uuid
from datetime import datetime, timezone

from workers.chunker import chunk_diff
from workers.ollama_client import call_ollama, MODEL_NAME
from workers.parser import parse_response
from api.database import SessionLocal
from api.models import ReviewJob, ReviewResult

logger = logging.getLogger("coderev.pipeline")


def hash_diff(diff: str) -> str:
    """Fold in MODEL_NAME so switching models auto-invalidates cached results."""
    return hashlib.sha256(f"{diff}|{MODEL_NAME}".encode("utf-8")).hexdigest()


async def run_review(job_id: str, diff: str) -> None:
    job_uuid = uuid.UUID(job_id)
    db = SessionLocal()
    try:
        job = db.get(ReviewJob, job_uuid)
        if not job:
            return

        job.status = "processing"
        db.commit()

        started_at = time.time()
        chunks = chunk_diff(diff)

        for i, chunk in enumerate(chunks, start=1):
            job.status = f"processing ({i}/{len(chunks)})"
            db.commit()

            raw = await asyncio.to_thread(call_ollama, chunk.content)
            logger.debug("chunk %d/%d raw response: %s", i, len(chunks), raw)
            findings = parse_response(raw)
            logger.debug("chunk %d/%d parsed %d findings", i, len(chunks), len(findings))

            for finding in findings:
                result = ReviewResult(
                    job_id     = job_uuid,
                    line_start = finding.line_start,
                    line_end   = finding.line_end,
                    severity   = finding.severity,
                    category   = finding.category,
                    comment    = finding.comment,
                    suggestion = finding.suggestion,
                )
                db.add(result)
            db.commit()

        job.status = "complete"
        job.diff_hash = hash_diff(diff)
        job.completed_at = datetime.now(timezone.utc)
        job.duration_ms = int((time.time() - started_at) * 1000)
        db.commit()

    except Exception:
        job = db.get(ReviewJob, job_uuid)
        if job:
            job.status = "failed"
            db.commit()
        raise

    finally:
        db.close()
