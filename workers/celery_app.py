import os
from celery import Celery
from dotenv import load_dotenv

load_dotenv()

celery_app = Celery(
    "coderev",
    broker=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
    backend=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    worker_concurrency=3,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    # task_soft_time_limit=600,  # warn at 10 minutes
    # task_time_limit=660,       # hard kill at 11 minutes
)

celery_app.autodiscover_tasks(["workers"])  # ← add this line