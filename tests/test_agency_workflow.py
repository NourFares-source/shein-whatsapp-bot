import pytest


def test_calculator_total_and_deposit():
    from app.calculator import calculate_order_total

    items = [
        {"name": "Dress", "original_price": 30.0, "sale_price": 20.0, "weight_kg": 0.5},
    ]
    rules = {
        "ignore_sales": False,
        "weight_fee_per_kg": 10.0,
        "require_advance_payment": True,
        "advance_payment_percentage": 50.0,
        "transfer_app": "OMT",
    }
    result = calculate_order_total(items=items, rules=rules, delivery_fee=4.0)
    assert result["subtotal"] == pytest.approx(20.0)
    assert result["weight_surcharge"] == pytest.approx(5.0)
    assert result["final_price"] == pytest.approx(29.0)
    assert result["advance_payment_required_amount"] == pytest.approx(14.5)


def test_ai_conversation_asks_for_cart_screenshot_when_link_sent_alone():
    from app.ai_service import analyze_customer_conversation

    decision = analyze_customer_conversation(
        message_text="I want to order from Shein. My name is Nour, phone 70123456, in Aley, link https://us.shein.com/cart",
        chat_history=[],
        current_state="COLLECTING_DETAILS",
        current_draft={},
        agency_name="Test Agency",
        agent_conditions={"supported_platforms": ["shein", "aliexpress"]},
        default_phone="tg_123456",
        has_image_in_message=False,
    )
    assert decision["wants_to_order"] is True
    assert decision["all_details_collected"] is False
    assert "screenshot" in decision["reply_to_customer"].lower()


def test_telegram_service_skips_cleanly_without_token(monkeypatch):
    import app.telegram_service as tg_svc

    monkeypatch.setattr(tg_svc, "TELEGRAM_BOT_TOKEN", "")
    # Should not raise when token is unset
    tg_svc.send_telegram_message("123456", "Hello")