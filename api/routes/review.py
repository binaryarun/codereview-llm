from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from uuid import UUID

from api.database import get_db
from api.models import ReviewJob, ReviewResult
from api.schemas import ReviewRequest, ReviewJobOut, ReviewResultOut
from workers.pipeline import hash_diff
from workers.queue import review_queue

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok"}


@router.post("/review", response_model=ReviewJobOut, status_code=202)
async def submit_review(payload: ReviewRequest, db: Session = Depends(get_db)):
    diff_hash = hash_diff(payload.diff)

    cached_job = (
        db.query(ReviewJob)
        .filter(ReviewJob.diff_hash == diff_hash, ReviewJob.status == "complete")
        .order_by(ReviewJob.completed_at.desc())
        .first()
    )

    job = ReviewJob(
        status="pending",
        file_path=payload.file_path,
        diff_hash=diff_hash,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    if cached_job:
        for r in cached_job.results:
            db.add(ReviewResult(
                job_id     = job.id,
                line_start = r.line_start,
                line_end   = r.line_end,
                severity   = r.severity,
                category   = r.category,
                comment    = r.comment,
                suggestion = r.suggestion,
            ))
        job.status = "complete"
        job.completed_at = datetime.now(timezone.utc)
        job.duration_ms = 0
        db.commit()
        db.refresh(job)

        return ReviewJobOut(
            job_id=job.id,
            status=job.status,
            cached=True,
            submitted_at=job.submitted_at,
            completed_at=job.completed_at,
            duration_ms=job.duration_ms,
            results=[
                ReviewResultOut(
                    line_start=r.line_start,
                    line_end=r.line_end,
                    severity=r.severity,
                    category=r.category,
                    comment=r.comment,
                    suggestion=r.suggestion,
                )
                for r in job.results
            ],
        )

    await review_queue.enqueue(str(job.id), payload.diff)

    return ReviewJobOut(
        job_id=job.id,
        status=job.status,
        submitted_at=job.submitted_at,
        completed_at=job.completed_at,
        duration_ms=job.duration_ms,
        results=[],
    )


@router.get("/review/{job_id}", response_model=ReviewJobOut)
def get_review(job_id: UUID, db: Session = Depends(get_db)):
    job = db.get(ReviewJob, job_id)

    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    return ReviewJobOut(
        job_id=job.id,
        status=job.status,
        submitted_at=job.submitted_at,
        completed_at=job.completed_at,
        duration_ms=job.duration_ms,
        results=[
            ReviewResultOut(
                line_start=r.line_start,
                line_end=r.line_end,
                severity=r.severity,
                category=r.category,
                comment=r.comment,
                suggestion=r.suggestion,
            )
            for r in job.results
        ],
    )