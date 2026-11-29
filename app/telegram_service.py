import asyncio
import base64
import os
import httpx

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
API_BASE = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"


def send_telegram_message(chat_id: str | int, text: str):
    """Sends an outbound message to a Telegram user or agent."""
    if not TELEGRAM_BOT_TOKEN or not chat_id:
        return
    clean_chat_id = str(chat_id).replace("tg_", "").strip()
    if not clean_chat_id:
        return
    try:
        httpx.post(
            f"{API_BASE}/sendMessage",
            json={"chat_id": clean_chat_id, "text": text, "parse_mode": "Markdown"},
            timeout=10.0,
        )
    except Exception:
        try:
            httpx.post(
                f"{API_BASE}/sendMessage",
                json={"chat_id": clean_chat_id, "text": text},
                timeout=10.0,
            )
        except Exception as inner_e:
            print(f"⚠️ Telegram send error to {clean_chat_id}: {inner_e}")


async def _download_telegram_photo_base64(client: httpx.AsyncClient, file_id: str) -> str | None:
    try:
        file_info = (await client.get(f"{API_BASE}/getFile", params={"file_id": file_id})).json()
        file_path = file_info.get("result", {}).get("file_path")
        if not file_path:
            return None
        img_resp = await client.get(f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}")
        img_resp.raise_for_status()
        return base64.b64encode(img_resp.content).decode("utf-8")
    except Exception as e:
        print(f"⚠️ Failed to download Telegram photo: {e}")
        return None


async def telegram_polling_loop(default_agent_id: int = 3):
    """
    Continuously polls Telegram for customer messages & receipt screenshots
    and routes them directly into the FastAPI webhook endpoint.
    """
    if not TELEGRAM_BOT_TOKEN:
        print("ℹ️ TELEGRAM_BOT_TOKEN not set; skipping Telegram polling.")
        return

    print("🤖 Telegram Bot Polling Loop started!")
    offset = 0

    async with httpx.AsyncClient(timeout=35.0) as client:
        try:
            await client.post(f"{API_BASE}/deleteWebhook")
        except Exception:
            pass

        while True:
            try:
                resp = await client.get(
                    f"{API_BASE}/getUpdates",
                    params={"offset": offset, "timeout": 25},
                )
                data = resp.json()
                if not data.get("ok"):
                    await asyncio.sleep(3)
                    continue

                for update in data.get("result", []):
                    offset = update["update_id"] + 1
                    msg = update.get("message")
                    if not msg:
                        continue

                    chat_id = str(msg["chat"]["id"])
                    text = msg.get("text") or msg.get("caption") or ""
                    photos = msg.get("photo", [])

                    if text.strip() == "/start":
                        send_telegram_message(
                            chat_id,
                            "👋 Welcome! Tell me what you'd like to order (for example: *I want to order from Shein*) or paste your cart link to get started.",
                        )
                        continue

                    payload = {
                        "From": f"tg_{chat_id}",
                        "Body": text,
                        "NumMedia": 0,
                    }

                    if photos:
                        largest_photo_id = photos[-1]["file_id"]
                        b64_img = await _download_telegram_photo_base64(client, largest_photo_id)
                        if b64_img:
                            payload["NumMedia"] = 1
                            payload["MediaBase64"] = b64_img

                    await client.post(
                        f"http://127.0.0.1:8000/webhook/{default_agent_id}",
                        json=payload,
                    )

            except Exception as e:
                print(f"⚠️ Telegram polling error: {e}")
                await asyncio.sleep(5)