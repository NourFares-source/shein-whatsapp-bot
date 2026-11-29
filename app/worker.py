import base64
import httpx
from arq.connections import RedisSettings
from sqlalchemy.future import select

from app.database import async_session_maker
from app.models import Agent, AgentRules, AgentNotification, Order, OrderItem
from app.redis_client import REDIS_URL, set_user_state, append_chat_history
from app.calculator import calculate_order_total
from app.scrapper import audit_and_scrape_cart_link
from app.ai_service import parse_aliexpress_cart_image
from app.telegram_service import send_telegram_message
from app.webhook import send_customer_message


async def notify_agent(db, agent: Agent, order_id: int | None, event_type: str, message: str):
    """Saves an in-app notification for Streamlit AND sends an instant push via Telegram."""
    notif = AgentNotification(
        agent_id=agent.id,
        order_id=order_id,
        event_type=event_type,
        message=message,
        is_read=False,
    )
    db.add(notif)
    await db.commit()

    if agent.telegram_chat_id:
        send_telegram_message(agent.telegram_chat_id, f"🔔 *Agency Alert*\n{message}")


async def _fetch_image_as_base64(media_url: str) -> str | None:
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(media_url)
            resp.raise_for_status()
            return base64.b64encode(resp.content).decode("utf-8")
    except Exception as e:
        print(f"⚠️ Failed to download image {media_url}: {e}")
        return None


async def validate_and_process_cart_job(
    ctx,
    order_id: int,
    sender_phone: str,
    incoming_body: str = "",
    media_url: str | None = None,
    media_base64: str | None = None,
):
    """Audits the customer's cart link & screenshot, calculates totals, and triggers notifications."""
    async with async_session_maker() as db:
        try:
            order_res = await db.execute(select(Order).where(Order.id == order_id))
            order = order_res.scalars().first()
            if not order:
                return

            agent_res = await db.execute(select(Agent).where(Agent.id == order.agent_id))
            agent = agent_res.scalars().first()

            rules_res = await db.execute(select(AgentRules).where(AgentRules.agent_id == order.agent_id))
            agent_rules_obj = rules_res.scalars().first()

            rules = {
                "ignore_sales": agent_rules_obj.ignore_sales if agent_rules_obj else False,
                "weight_fee_per_kg": agent_rules_obj.weight_fee_per_kg if agent_rules_obj else 10.0,
                "require_advance_payment": agent_rules_obj.require_advance_payment if agent_rules_obj else True,
                "advance_payment_percentage": agent_rules_obj.advance_payment_percentage if agent_rules_obj else 50.0,
                "transfer_app": agent_rules_obj.transfer_app if agent_rules_obj else "OMT",
                "tier_threshold": agent_rules_obj.tier_threshold if agent_rules_obj else None,
                "tier_reward_type": agent_rules_obj.tier_reward_type if agent_rules_obj else None,
                "tier_reward_value": agent_rules_obj.tier_reward_value if agent_rules_obj else 0.0,
            }
            delivery_fee_val = float(
                getattr(agent_rules_obj, "delivery_fee", 4.0)
                if agent_rules_obj and getattr(agent_rules_obj, "delivery_fee", None) is not None
                else 4.0
            )

            # 1. Audit & scrape the cart link
            audit_result = await audit_and_scrape_cart_link(
                url=order.cart_link,
                platform=order.platform or "shein",
                fallback_text=incoming_body,
            )
            order.cart_link = audit_result["resolved_url"]
            parsed_items = audit_result["items"] or []

            # 2. Extract items & prices from cart screenshot via Vision when scraping yields no priced items
            b64_img = media_base64 or (await _fetch_image_as_base64(media_url) if media_url else None)
            scraped_has_price = any(
                float(it.get("sale_price") or it.get("original_price") or 0.0) > 0 for it in parsed_items
            )
            if b64_img and (not parsed_items or not scraped_has_price):
                vision_items = parse_aliexpress_cart_image(b64_img)
                if vision_items and isinstance(vision_items, list):
                    for it in vision_items:
                        it.setdefault("product_url", order.cart_link)
                    parsed_items = vision_items
                    audit_result["is_valid"] = True
                    audit_result["issues"] = []

            # 3. Handle Cart Issues -> Move order to FIXING_CART_ISSUES & notify customer
            if not audit_result["is_valid"]:
                issue_list = "\n".join([f"• {iss}" for iss in audit_result["issues"]])
                order.status = "FIXING_CART_ISSUES"
                order.agent_notes = f"Automated Cart Check Issues:\n{issue_list}"
                await db.commit()

                fix_msg = (
                    f"⚠️ *Action Needed on Your Cart (Order #{order.id})*\n\n"
                    f"We checked your cart link and found the following issue(s):\n"
                    f"{issue_list}\n\n"
                    f"👉 Please update your cart and send us the **updated cart link** along with a **cart screenshot** right here!"
                )
                send_customer_message(sender_phone, fix_msg)
                await append_chat_history(sender_phone, "assistant", fix_msg)
                await set_user_state(sender_phone, "FIXING_CART_ISSUES")
                return

            # 4. Calculate pricing from extracted items
            if parsed_items:
                calc_result = calculate_order_total(items=parsed_items, rules=rules, delivery_fee=delivery_fee_val)
                order.subtotal = calc_result["subtotal"]
                order.total_weight_kg = calc_result["total_weight_kg"]
                order.weight_surcharge = calc_result["weight_surcharge"]
                order.delivery_fee = calc_result["delivery_fee"]
                order.final_price = calc_result["final_price"]
                order.advance_payment_amount = calc_result["advance_payment_required_amount"]
                order.remaining_cod_amount = calc_result["remaining_cod_amount"]
                order.transfer_app_used = calc_result["transfer_app"]

                for item in parsed_items:
                    db.add(OrderItem(
                        order_id=order.id,
                        name=item.get("name", "Cart Item"),
                        original_price=item.get("original_price", 0.0),
                        sale_price=item.get("sale_price", item.get("original_price", 0.0)),
                        weight_kg=item.get("weight_kg", 0.35),
                        product_url=item.get("product_url", order.cart_link),
                    ))
            else:
                order.transfer_app_used = rules["transfer_app"]

            # 5. Transition based on whether prior deposit is required
            if rules["require_advance_payment"]:
                order.status = "PENDING_DEPOSIT"
                await db.commit()
                await set_user_state(sender_phone, "PENDING_DEPOSIT")

                deposit_amount_str = (
                    f"*${order.advance_payment_amount:.2f}* ({rules['advance_payment_percentage']}% of ${order.final_price:.2f})"
                    if order.final_price > 0
                    else f"*{rules['advance_payment_percentage']}%* of your cart total"
                )
                customer_msg = (
                    f"✅ *Your Cart Looks Good! (Order #{order.id})*\n\n"
                    f"To proceed with placing your order, please transfer the prior deposit of {deposit_amount_str} via *{rules['transfer_app']}*.\n\n"
                    f"📸 Once transferred, **reply with a picture/screenshot of your transfer receipt** right here!"
                )
            else:
                order.status = "READY_TO_ORDER"
                await db.commit()
                await set_user_state(sender_phone, "READY_TO_ORDER")

                customer_msg = (
                    f"✅ *Order #{order.id} Confirmed & Ready to Order!*\n\n"
                    f"No prior deposit is required. Your agent has received your cart details and will place your order shortly! 🛍️"
                )

            send_customer_message(sender_phone, customer_msg)
            await append_chat_history(sender_phone, "assistant", customer_msg)

            # 6. Notify the Agent!
            if agent:
                await notify_agent(
                    db=db,
                    agent=agent,
                    order_id=order.id,
                    event_type="NEW_ORDER",
                    message=(
                        f"New {order.platform.upper()} Order #{order.id} from {sender_phone} "
                        f"(Status: {order.status}). Cart: {order.cart_link}"
                    ),
                )

        except Exception as e:
            await db.rollback()
            print(f"❌ ARQ Worker error for Order #{order_id}: {e}")
            raise


class WorkerSettings:
    functions = [validate_and_process_cart_job]
    redis_settings = RedisSettings.from_dsn(REDIS_URL)
    max_jobs = 3