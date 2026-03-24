# api/main.py
from fastapi import FastAPI

from api.routes.review import router as review_router

app = FastAPI()

app.include_router(review_router)