from pydantic import BaseModel
from typing import Optional
from uuid import UUID
import datetime


class ReviewRequest(BaseModel):
    diff: str
    file_path: Optional[str] = None


class ReviewResultOut(BaseModel):
    line_start: Optional[int]
    line_end: Optional[int]
    severity: str
    category: str
    comment: str
    suggestion: Optional[str]

    class Config:
        from_attributes = True


class ReviewJobOut(BaseModel):
    job_id: UUID
    status: str
    cached: bool = False
    submitted_at: Optional[datetime.datetime]
    completed_at: Optional[datetime.datetime]
    duration_ms: Optional[int]
    results: list[ReviewResultOut] = []

    class Config:
        from_attributes = True