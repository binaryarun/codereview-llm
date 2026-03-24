from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from uuid import UUID

from api.database import get_db
from api.models import ReviewJob
from api.schemas import ReviewRequest, ReviewJobOut, ReviewResultOut
from workers.tasks import review_task

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok"}


@router.post("/review", response_model=ReviewJobOut, status_code=202)
def submit_review(payload: ReviewRequest, db: Session = Depends(get_db)):
    job = ReviewJob(
        status="pending",
        file_path=payload.file_path,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    review_task.delay(str(job.id), payload.diff)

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