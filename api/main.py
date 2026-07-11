# api/main.py
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.database import Base, engine
from api.routes.review import router as review_router
from workers.queue import review_queue

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    review_queue.start()
    yield
    await review_queue.stop()


app = FastAPI(lifespan=lifespan)

app.include_router(review_router)