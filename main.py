from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import List

from app.database import Base, engine
from app.redis_client import REDIS_URL
from app.webhook import router as webhook_router
from app.calculator import calculate_order_total
from app.auth import router as auth_router
from app.autoRoute import router as auto_router
import asyncio
from app.telegram_service import telegram_polling_loop
app = FastAPI(
    title="Shein WhatsApp Bot API",
    version="1.0.0",
    description="Backend automation for Lebanese Aliexpress agencies, handling pricing, calculations, and WhatsApp webhooks.",
)

app.include_router(auth_router)
app.include_router(webhook_router)
app.include_router(auto_router)


@app.on_event("startup")
async def startup_event():
  async with engine.begin() as conn:
    await conn.run_sync(Base.metadata.create_all)
  app.state.arq_pool = await create_pool(RedisSettings.from_dsn(REDIS_URL))
  asyncio.create_task(telegram_polling_loop(default_agent_id=3))
  print("Database tables, Redis, and ARQ worker pool initialized successfully!")

@app.on_event("shutdown")
async def shutdown_event():
    if hasattr(app.state, "arq_pool"):
        await app.state.arq_pool.close()


@app.get("/")
async def root():
    return {
        "status": "online",
        "message": "Shein WhatsApp Bot Backend & Webhook Gateway are live!",
    }


class CalculationTestRequest(BaseModel):
    items: List[dict]
    rules: dict
    delivery_fee: float = 3.0


@app.post("/test-calculate")
async def test_calculate(payload: CalculationTestRequest):
    try:
        result = calculate_order_total(
            items=payload.items,
            rules=payload.rules,
            delivery_fee=payload.delivery_fee,
        )
        return {"success": True, "breakdown": result}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))