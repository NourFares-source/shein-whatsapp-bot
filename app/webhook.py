import json
import os
import re
from fastapi import APIRouter, Request, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
import redis as sync_redis

from app.telegram_service import send_telegram_message
from app.database import get_db
from app.models import Agent, AgentRules, AgentNotification, Customer, Order
from app.auth import get_current_agent
from app.redis_client import (
    get_user_state,
    set_user_state,
    get_chat_history,
    append_chat_history,
    get_order_draft,
    update_order_draft,
    clear_order_draft,
)
from app.ai_service import analyze_customer_conversation

print("🔥 WEBHOOK MODULE LOADED FROM DISK! 🔥")

SYNC_REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
sync_redis_client = sync_redis.from_url(SYNC_REDIS_URL, decode_responses=True)

router = APIRouter(prefix="/webhook", tags=["Telegram Webhook"])

STATUS_LABELS = {
    "PROCESSING": "⏳ Processing / Validating Cart",
    "FIXING_CART_ISSUES": "⚠️ Fixing Cart Issues",
    "PENDING_DEPOSIT": "💳 Pending Prior Deposit",
    "PENDING_REVIEW": "🔍 Verifying Transfer Receipt",
    "READY_TO_ORDER": "🟢 Ready to Order",
    "ORDERED": "🛒 Ordered by Agent",
    "DELIVERED": "🎉 Delivered",
}


def _record_outbound_simulator_msg(to_chat_id: str, message_text: str):
    """Stores outbound bot messages in Redis so the Streamlit Chat Simulator can display them."""
    try:
        clean_id = str(to_chat_id).strip()
        key = f"sim_outbound:{clean_id}"
        raw = sync_redis_client.get(key)
        msgs = json.loads(raw) if raw else []
        msgs.append({"sender": "Agency AI Bot", "text": message_text})
        sync_redis_client.set(key, json.dumps(msgs[-30:]), ex=86400)
    except Exception as e:
        print(f"⚠️ Redis simulator log error: {e}")


def send_customer_message(to_identifier: str, message_text: str):
    """Logs message for the simulator and delivers it to the customer's Telegram chat."""
    if not to_identifier:
        return
    clean_id = str(to_identifier).strip()
    _record_outbound_simulator_msg(clean_id, message_text)

    if clean_id.startswith("tg_"):
        tg_chat_id = clean_id.replace("tg_", "", 1).strip()
        send_telegram_message(tg_chat_id, message_text)
    elif clean_id.isdigit():
        send_telegram_message(clean_id, message_text)
    else:
        print(f"📲 [Simulated Telegram Outbound to {clean_id}]:\n{message_text}\n")


async def _create_agent_notification(
    db: AsyncSession,
    agent: Agent,
    order_id: int | None,
    event_type: str,
    message: str,
):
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


@router.post("")
@router.post("/{agent_id}")
async def receive_customer_message(
    agent_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    sender_id_raw = ""
    incoming_body = ""
    num_media = 0
    media_url = None
    media_base64 = None

    try:
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            json_data = await request.json()
            sender_id_raw = str(json_data.get("From", json_data.get("phone", json_data.get("chat_id", ""))))
            incoming_body = json_data.get("Body", json_data.get("message", ""))
            num_media = int(json_data.get("NumMedia", 0))
            media_url = json_data.get("MediaUrl0")
            media_base64 = json_data.get("MediaBase64")
        else:
            form_data = await request.form()
            sender_id_raw = str(form_data.get("From", ""))
            incoming_body = str(form_data.get("Body", ""))
            num_media = int(form_data.get("NumMedia", 0))
            media_url = form_data.get("MediaUrl0")
    except Exception:
        pass

    sender_id = sender_id_raw.strip()
    if not sender_id:
        return {"status": "EVENT_RECEIVED"}

    try:
        agent_res = await db.execute(select(Agent).where(Agent.id == agent_id))
        agent = agent_res.scalars().first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")

        rules_res = await db.execute(select(AgentRules).where(AgentRules.agent_id == agent_id))
        rules_obj = rules_res.scalars().first()
        supported_list = [
            p.strip().lower()
            for p in (
                rules_obj.supported_platforms
                if rules_obj and rules_obj.supported_platforms
                else "shein,aliexpress"
            ).split(",")
            if p.strip()
        ]
        delivery_fee_val = float(getattr(rules_obj, "delivery_fee", 4.0) if rules_obj else 4.0)
        agent_conditions = {
            "supported_platforms": supported_list,
            "require_advance_payment": rules_obj.require_advance_payment if rules_obj else True,
            "advance_payment_percentage": rules_obj.advance_payment_percentage if rules_obj else 50.0,
            "transfer_app": rules_obj.transfer_app if rules_obj else "OMT",
            "weight_fee_per_kg": rules_obj.weight_fee_per_kg if rules_obj else 10.0,
            "delivery_fee": delivery_fee_val,
        }

        cust_res = await db.execute(select(Customer).where(Customer.phone_number == sender_id))
        customer = cust_res.scalars().first()

        latest_order = None
        if customer:
            ord_res = await db.execute(
                select(Order)
                .where(Order.customer_id == customer.id, Order.agent_id == agent_id)
                .order_by(Order.created_at.desc())
            )
            latest_order = ord_res.scalars().first()

        user_state = await get_user_state(sender_id)
        has_image = num_media > 0 or media_url is not None or media_base64 is not None
        urls_in_msg = re.findall(r"(https?://[^\s\])]+)", incoming_body)

        if incoming_body:
            await append_chat_history(sender_id, "user", incoming_body)
            try:
                key = f"sim_outbound:{sender_id}"
                raw = sync_redis_client.get(key)
                msgs = json.loads(raw) if raw else []
                msgs.append({"sender": f"Customer ({sender_id})", "text": incoming_body})
                sync_redis_client.set(key, json.dumps(msgs[-30:]), ex=86400)
            except Exception:
                pass

        # ------------------------------------------------------------------
        # STATE 1: Customer is fixing cart issues (FIXING_CART_ISSUES)
        # ------------------------------------------------------------------
        if latest_order and latest_order.status == "FIXING_CART_ISSUES" and (urls_in_msg or has_image):
            if urls_in_msg:
                latest_order.cart_link = urls_in_msg[0]
            latest_order.status = "PROCESSING"
            latest_order.agent_notes = None
            await db.commit()

            ack_msg = (
                f"🔄 *Updated Cart Received for Order #{latest_order.id}!*\n"
                f"We are re-checking your updated cart link now. Give us a few seconds..."
            )
            send_customer_message(sender_id, ack_msg)
            await append_chat_history(sender_id, "assistant", ack_msg)
            await set_user_state(sender_id, "PROCESSING")

            await request.app.state.arq_pool.enqueue_job(
                "validate_and_process_cart_job",
                order_id=latest_order.id,
                sender_phone=sender_id,
                incoming_body=incoming_body,
                media_url=media_url,
                media_base64=media_base64,
            )
            return {"status": "REVALIDATING_CART", "order_id": latest_order.id, "reply": ack_msg}

        # ------------------------------------------------------------------
        # STATE 2: Customer is sending deposit transfer receipt (PENDING_DEPOSIT)
        # ------------------------------------------------------------------
        is_transfer_confirmation = has_image or any(
            w in incoming_body.lower()
            for w in ["receipt", "transfer", "transferred", "paid", "sent", "omt", "whish"]
        )
        if latest_order and latest_order.status == "PENDING_DEPOSIT" and is_transfer_confirmation and not urls_in_msg:
            if media_base64:
                latest_order.receipt_media = f"data:image/jpeg;base64,{media_base64}"
            elif media_url:
                latest_order.receipt_media = media_url

            latest_order.status = "PENDING_REVIEW"
            await db.commit()
            await set_user_state(sender_id, "PENDING_REVIEW")

            reply_msg = (
                f"✅ *Deposit Receipt Received (Order #{latest_order.id})!*\n\n"
                f"Your order status is now: *{STATUS_LABELS['PENDING_REVIEW']}*.\n"
                f"Your agent will verify the transfer and start placing your order shortly! 🛍️"
            )
            send_customer_message(sender_id, reply_msg)
            await append_chat_history(sender_id, "assistant", reply_msg)

            await _create_agent_notification(
                db=db,
                agent=agent,
                order_id=latest_order.id,
                event_type="DEPOSIT_SUBMITTED",
                message=f"Prior deposit receipt submitted for Order #{latest_order.id} by {customer.fullname} ({customer.phone_number}). Please verify & mark Ready to Order.",
            )
            return {"status": "DEPOSIT_SUBMITTED", "order_id": latest_order.id, "reply": reply_msg}

        # ------------------------------------------------------------------
        # STATE 3: Smart AI Conversational Intake (Intent + Platform + 4 Fields + Cart Screenshot)
        # ------------------------------------------------------------------
        history = await get_chat_history(sender_id)
        draft = await get_order_draft(sender_id)

        ai_decision = analyze_customer_conversation(
            message_text=incoming_body or "[Customer sent an attachment]",
            chat_history=history,
            current_state=user_state,
            current_draft=draft,
            agency_name=agent.name,
            agent_conditions=agent_conditions,
            default_phone=sender_id,
            has_image_in_message=has_image,
        )

        extracted = ai_decision.get("extracted") or {}
        if ai_decision.get("platform"):
            extracted["platform"] = ai_decision["platform"].lower().strip()
        if urls_in_msg and not extracted.get("cart_link"):
            extracted["cart_link"] = urls_in_msg[0]
        if has_image:
            extracted["has_cart_screenshot"] = True

        updated_draft = await update_order_draft(sender_id, extracted)

        required_keys = ["fullname", "phone", "location", "cart_link"]
        has_all_fields = all(updated_draft.get(k) for k in required_keys)
        has_cart_screenshot = bool(updated_draft.get("has_cart_screenshot")) or has_image
        platform_val = (updated_draft.get("platform") or "shein").lower()

        if ai_decision.get("wants_to_order") and ai_decision.get("platform_supported", True) and has_all_fields:
            if not has_cart_screenshot:
                await set_user_state(sender_id, "COLLECTING_DETAILS")
                reply_text = ai_decision.get(
                    "reply_to_customer",
                    "📸 Please also attach a screenshot of your cart showing the item details and total price so we can calculate your exact total accurately.",
                )
                send_customer_message(sender_id, reply_text)
                await append_chat_history(sender_id, "assistant", reply_text)
                return {
                    "status": "WAITING_FOR_CART_SCREENSHOT",
                    "state": "COLLECTING_DETAILS",
                    "draft": updated_draft,
                    "reply": reply_text,
                }

            customer_contact_id = sender_id

            existing_cust_res = await db.execute(
                select(Customer).where(Customer.phone_number == customer_contact_id)
            )
            db_customer = existing_cust_res.scalars().first()
            if not db_customer:
                db_customer = Customer(
                    fullname=updated_draft["fullname"].strip(),
                    phone_number=customer_contact_id,
                    location=updated_draft["location"].strip(),
                )
                db.add(db_customer)
                await db.commit()
                await db.refresh(db_customer)
            else:
                db_customer.fullname = updated_draft["fullname"].strip()
                db_customer.location = updated_draft["location"].strip()
                await db.commit()

            new_order = Order(
                agent_id=agent_id,
                customer_id=db_customer.id,
                platform=platform_val,
                cart_link=updated_draft["cart_link"].strip(),
                subtotal=0.0,
                total_weight_kg=0.0,
                weight_surcharge=0.0,
                delivery_fee=agent_conditions["delivery_fee"],
                final_price=0.0,
                advance_payment_amount=0.0,
                remaining_cod_amount=0.0,
                transfer_app_used=agent_conditions["transfer_app"],
                status="PROCESSING",
            )
            db.add(new_order)
            await db.commit()
            await db.refresh(new_order)

            await update_order_draft(sender_id, {"has_cart_screenshot": False})
            await clear_order_draft(sender_id)
            await set_user_state(sender_id, "PROCESSING")

            confirm_msg = (
                f"🎉 *Thank you, {db_customer.fullname}! Your Order #{new_order.id} has been logged.*\n\n"
                f"⏳ We are now checking your *{platform_val.upper()}* cart link and cart screenshot to calculate your pricing and verify your items. "
                f"We'll message you right back with the next step!"
            )
            send_customer_message(sender_id, confirm_msg)
            await append_chat_history(sender_id, "assistant", confirm_msg)

            await request.app.state.arq_pool.enqueue_job(
                "validate_and_process_cart_job",
                order_id=new_order.id,
                sender_phone=sender_id,
                incoming_body=incoming_body,
                media_url=media_url,
                media_base64=media_base64,
            )

            return {"status": "ORDER_CREATED_AND_AUDITING", "order_id": new_order.id, "reply": confirm_msg}

        if ai_decision.get("wants_to_order"):
            await set_user_state(sender_id, "COLLECTING_DETAILS")

        reply_text = ai_decision.get("reply_to_customer", "How can I help you with your order today?")
        send_customer_message(sender_id, reply_text)
        await append_chat_history(sender_id, "assistant", reply_text)

        return {
            "status": "CONVERSATIONAL_REPLY",
            "state": await get_user_state(sender_id),
            "draft": updated_draft,
            "reply": reply_text,
        }

    except Exception as e:
        print(f"❌ Webhook error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ==============================================================================
# AGENT DASHBOARD ENDPOINTS (Orders, Notifications, Issue Notes, State Transitions)
# ==============================================================================

@router.get("/agency/notifications")
async def get_agent_notifications(
    current_agent: Agent = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(AgentNotification)
        .where(AgentNotification.agent_id == current_agent.id)
        .order_by(AgentNotification.created_at.desc())
        .limit(20)
    )
    notifs = res.scalars().all()
    return [
        {
            "id": n.id,
            "order_id": n.order_id,
            "event_type": n.event_type,
            "message": n.message,
            "is_read": n.is_read,
            "created_at": n.created_at.isoformat() if n.created_at else None,
        }
        for n in notifs
    ]


@router.post("/agency/notifications/mark-read")
async def mark_notifications_read(
    current_agent: Agent = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(AgentNotification).where(
            AgentNotification.agent_id == current_agent.id,
            AgentNotification.is_read == False,
        )
    )
    for n in res.scalars().all():
        n.is_read = True
    await db.commit()
    return {"status": "ok"}


@router.get("/agency/orders")
async def get_agency_orders(
    current_agent: Agent = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Order)
        .options(selectinload(Order.customer), selectinload(Order.items))
        .where(Order.agent_id == current_agent.id)
        .order_by(Order.created_at.desc())
    )
    orders = res.scalars().all()
    return [
        {
            "id": o.id,
            "fulfillment_status": STATUS_LABELS.get(o.status, o.status),
            "status": o.status,
            "platform": o.platform,
            "customer_name": o.customer.fullname if o.customer else "Unknown",
            "customer_phone": o.customer.phone_number if o.customer else "",
            "customer_location": o.customer.location if o.customer else "",
            "cart_link": o.cart_link,
            "agent_notes": o.agent_notes,
            "receipt_media": o.receipt_media,
            "subtotal": o.subtotal,
            "total_weight_kg": o.total_weight_kg,
            "final_price": o.final_price,
            "advance_payment_amount": o.advance_payment_amount,
            "remaining_cod_amount": o.remaining_cod_amount,
            "transfer_app_used": o.transfer_app_used,
            "created_at": o.created_at.isoformat() if o.created_at else None,
            "items": [
                {"name": it.name, "sale_price": it.sale_price, "product_url": it.product_url}
                for it in o.items
            ],
        }
        for o in orders
    ]


@router.post("/agency/orders/{order_id}/flag-issue")
async def flag_cart_issue(
    order_id: int,
    request: Request,
    current_agent: Agent = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db),
):
    data = await request.json()
    notes = (data.get("notes") or "").strip()
    if not notes:
        raise HTTPException(status_code=400, detail="Please enter issue notes for the customer.")

    res = await db.execute(
        select(Order)
        .options(selectinload(Order.customer))
        .where(Order.id == order_id, Order.agent_id == current_agent.id)
    )
    order = res.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    order.agent_notes = notes
    order.status = "FIXING_CART_ISSUES"
    await db.commit()

    if order.customer:
        msg = (
            f"⚠️ *Issue with Your Cart (Order #{order.id})*\n\n"
            f"Your agent checked your cart link and noted the following:\n"
            f"📝 _{notes}_\n\n"
            f"Please update your cart to fix this and reply with the **new cart link** (and screenshot) right here!"
        )
        send_customer_message(order.customer.phone_number, msg)
        await set_user_state(order.customer.phone_number, "FIXING_CART_ISSUES")

    return {"status": "FIXING_CART_ISSUES", "message": "Issue notes sent to customer."}


@router.post("/agency/orders/{order_id}/approve-deposit")
async def approve_deposit(
    order_id: int,
    current_agent: Agent = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Order)
        .options(selectinload(Order.customer))
        .where(Order.id == order_id, Order.agent_id == current_agent.id)
    )
    order = res.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    order.status = "READY_TO_ORDER"
    await db.commit()

    if order.customer:
        msg = (
            f"✅ *Deposit Verified for Order #{order.id}!*\n"
            f"📌 *Status:* {STATUS_LABELS['READY_TO_ORDER']}\n"
            f"Your agent is now adding your items to their cart to place your order! 🛍️"
        )
        send_customer_message(order.customer.phone_number, msg)
        await set_user_state(order.customer.phone_number, "READY_TO_ORDER")

    return {"status": "READY_TO_ORDER", "message": "Deposit verified. Order is now Ready to Order!"}


@router.post("/agency/orders/{order_id}/mark-ordered")
async def mark_ordered(
    order_id: int,
    current_agent: Agent = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Order)
        .options(selectinload(Order.customer))
        .where(Order.id == order_id, Order.agent_id == current_agent.id)
    )
    order = res.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    order.status = "ORDERED"
    await db.commit()

    if order.customer:
        msg = (
            f"🛒 *Order #{order.id} Has Been Placed!*\n"
            f"📌 *Status:* {STATUS_LABELS['ORDERED']}\n"
            f"We'll update you as soon as your package arrives in Lebanon! 📦"
        )
        send_customer_message(order.customer.phone_number, msg)
        await set_user_state(order.customer.phone_number, "ORDERED")

    return {"status": "ORDERED", "message": "Order marked as Ordered!"}


@router.post("/agency/orders/{order_id}/mark-delivered")
async def mark_delivered(
    order_id: int,
    current_agent: Agent = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Order)
        .options(selectinload(Order.customer))
        .where(Order.id == order_id, Order.agent_id == current_agent.id)
    )
    order = res.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    order.status = "DELIVERED"
    await db.commit()

    if order.customer:
        send_customer_message(
            order.customer.phone_number,
            f"🎉 *Order #{order.id} Delivered!*\nThank you for shopping with us!",
        )
        await set_user_state(order.customer.phone_number, "START")

    return {"status": "DELIVERED", "message": "Order marked as Delivered!"}


# Update GET /agency/rules and POST /agency/rules:
@router.get("/agency/rules")
async def get_agency_rules(
    current_agent: Agent = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(AgentRules).where(AgentRules.agent_id == current_agent.id))
    rules = res.scalars().first()
    if not rules:
        return {
            "supported_platforms": "shein,aliexpress",
            "ignore_sales": False,
            "weight_fee_per_kg": 10.0,
            "delivery_fee": 4.0,
            "require_advance_payment": True,
            "advance_payment_percentage": 50.0,
            "transfer_app": "OMT",
            "telegram_chat_id": current_agent.telegram_chat_id or "",
        }
    return {
        "supported_platforms": rules.supported_platforms or "shein,aliexpress",
        "ignore_sales": bool(rules.ignore_sales),
        "weight_fee_per_kg": float(rules.weight_fee_per_kg),
        "delivery_fee": float(getattr(rules, "delivery_fee", 4.0) if getattr(rules, "delivery_fee", None) is not None else 4.0),
        "require_advance_payment": bool(rules.require_advance_payment),
        "advance_payment_percentage": float(rules.advance_payment_percentage),
        "transfer_app": rules.transfer_app or "OMT",
        "telegram_chat_id": current_agent.telegram_chat_id or "",
    }


@router.post("/agency/rules")
async def save_agency_rules(
    request: Request,
    current_agent: Agent = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db),
):
    data = await request.json()
    res = await db.execute(select(AgentRules).where(AgentRules.agent_id == current_agent.id))
    rules = res.scalars().first()
    if not rules:
        rules = AgentRules(agent_id=current_agent.id)
        db.add(rules)

    rules.supported_platforms = data.get("supported_platforms", "shein,aliexpress")
    rules.ignore_sales = bool(data.get("ignore_sales", False))
    rules.weight_fee_per_kg = float(data.get("weight_fee_per_kg", 10.0))
    if "delivery_fee" in data and hasattr(rules, "delivery_fee"):
        rules.delivery_fee = float(data.get("delivery_fee", 4.0))
    rules.require_advance_payment = bool(data.get("require_advance_payment", True))
    rules.advance_payment_percentage = float(data.get("advance_payment_percentage", 50.0))
    rules.transfer_app = data.get("transfer_app", "OMT")
    if "telegram_chat_id" in data:
        current_agent.telegram_chat_id = (data.get("telegram_chat_id") or "").strip() or None
    await db.commit()

    return {"status": "ok", "message": "Agency rules saved!"}


@router.get("/simulator/messages/{phone_number}")
async def get_simulator_messages(phone_number: str):
    clean_phone = phone_number.strip()
    raw = sync_redis_client.get(f"sim_outbound:{clean_phone}")
    return json.loads(raw) if raw else []