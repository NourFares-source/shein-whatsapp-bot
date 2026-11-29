import json
import os
import redis.asyncio as aioredis

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
redis_client = aioredis.from_url(REDIS_URL, decode_responses=True)


async def get_user_state(phone_number: str) -> str:
    state = await redis_client.get(f"state:{phone_number}")
    return state if state else "START"


async def set_user_state(phone_number: str, state: str, expire_seconds: int = 86400):
    await redis_client.set(f"state:{phone_number}", state, ex=expire_seconds)


async def get_chat_history(phone_number: str) -> list[dict]:
    raw = await redis_client.get(f"history:{phone_number}")
    return json.loads(raw) if raw else []


async def append_chat_history(phone_number: str, role: str, content: str, max_messages: int = 8):
    history = await get_chat_history(phone_number)
    history.append({"role": role, "content": content})
    history = history[-max_messages:]
    await redis_client.set(f"history:{phone_number}", json.dumps(history), ex=86400)


async def get_order_draft(phone_number: str) -> dict:
    raw = await redis_client.get(f"draft:{phone_number}")
    return json.loads(raw) if raw else {}


async def update_order_draft(phone_number: str, updates: dict) -> dict:
    draft = await get_order_draft(phone_number)
    for k, v in updates.items():
        if v not in (None, "", "null"):
            draft[k] = v
    await redis_client.set(f"draft:{phone_number}", json.dumps(draft), ex=86400)
    return draft


async def clear_order_draft(phone_number: str):
    await redis_client.delete(f"draft:{phone_number}")