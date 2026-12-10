from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import create_pool
from app.router import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = create_pool()
    yield
    app.state.pool.close()


app = FastAPI(title="Call status webhooks", lifespan=lifespan)
app.include_router(router)
