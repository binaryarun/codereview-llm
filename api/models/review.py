from sqlalchemy import Column, String, Integer, Text, ForeignKey, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from api.database import Base
import uuid

class ReviewJob(Base):
    __tablename__ = "review_jobs"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    status       = Column(String(20), default="pending", nullable=False)
    diff_hash    = Column(String(64), index=True)
    file_path    = Column(String(500))
    submitted_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True))
    duration_ms  = Column(Integer)

    results = relationship("ReviewResult", back_populates="job",
                           cascade="all, delete-orphan")


class ReviewResult(Base):
    __tablename__ = "review_results"

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id     = Column(UUID(as_uuid=True), ForeignKey("review_jobs.id"), nullable=False, index=True)
    line_start = Column(Integer)
    line_end   = Column(Integer)
    severity   = Column(String(20))   # critical | warning | suggestion | info
    category   = Column(String(50))   # security | performance | logic | style | naming
    comment    = Column(Text, nullable=False)
    suggestion = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    job = relationship("ReviewJob", back_populates="results")