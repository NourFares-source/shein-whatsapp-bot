import json
import os
import re
from groq import Groq

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
GROQ_VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")


def _get_groq_client() -> Groq | None:
    if not GROQ_API_KEY:
        return None
    return Groq(api_key=GROQ_API_KEY)


def _extract_json_block(raw_text: str) -> dict | None:
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                return None
    return None


def analyze_customer_conversation(
    message_text: str,
    chat_history: list[dict] | None = None,
    current_state: str = "START",
    current_draft: dict | None = None,
    agency_name: str = "Lebanese Shopping Agency",
    agent_conditions: dict | None = None,
    default_phone: str = "",
    has_image_in_message: bool = False,
) -> dict:
    """
    Analyzes customer messages using Groq and enforces collecting:
    fullname, phone, location, cart_link, and a cart screenshot showing items & total price.
    """
    draft = dict(current_draft or {})
    conditions = agent_conditions or {}

    supported_platforms = conditions.get("supported_platforms") or ["shein", "aliexpress"]
    if isinstance(supported_platforms, str):
        supported_platforms = [p.strip().lower() for p in supported_platforms.split(",") if p.strip()]

    weight_fee = conditions.get("weight_fee_per_kg", 10.0)
    delivery_fee = conditions.get("delivery_fee", 4.0)
    require_deposit = conditions.get("require_advance_payment", True)
    advance_pct = conditions.get("advance_payment_percentage", 50.0)
    transfer_app = conditions.get("transfer_app", "OMT")

    if require_deposit:
        deposit_rule_text = f"{advance_pct}% prior deposit required via {transfer_app} (remaining paid on delivery)."
    else:
        deposit_rule_text = "No prior deposit required; full payment on delivery."

    screenshot_status_note = (
        "Customer ATTACHED an image in this current message."
        if has_image_in_message
        else f"Customer has_cart_screenshot in draft: {bool(draft.get('has_cart_screenshot'))}"
    )

    system_prompt = f"""
You are the smart, friendly Telegram assistant for "{agency_name}", a Lebanese international shopping agency.
You understand English, Arabic, and Lebanese Arabizi naturally, and reply in the same language/style the customer uses.

### AGENCY CONFIGURATION & CONDITIONS:
- Supported Platforms: {", ".join(supported_platforms)}
- Weight Fee: ${weight_fee}/kg
- Local Delivery Fee: ${delivery_fee}
- Payment Terms: {deposit_rule_text}

### CURRENT CONVERSATION STATE: {current_state}
### ALREADY COLLECTED DRAFT DETAILS: {json.dumps(draft)}
### CUSTOMER SENDER ID / PHONE: {default_phone}
### CURRENT MESSAGE ATTACHMENT STATUS: {screenshot_status_note}

### STRICT WORKFLOW RULES:
1. **Chatty / General Questions (`wants_to_order`: false):**
  - If the customer is just saying hi, asking general questions ("how does this work?", "do you deliver to Tripoli?", "what are your fees?"), or chatting casually WITHOUT confirming they want to place an order right now, set `"wants_to_order": false` and answer warmly and concisely. Ask if they'd like to place an order and which store (e.g. Shein, AliExpress) they want to shop from.
2. **Confirming Order Intent & Platform (`wants_to_order`: true):**
  - Set `"wants_to_order": true` ONLY when the customer clearly states they want to order items.
  - Extract `"platform"` (lowercase string like `"shein"`, `"aliexpress"`, `"alibaba"`, `"temu"`, etc. — or `null` if they haven't mentioned which store yet).
  - If `"platform"` is `null`, ask which platform/store they want to order from.
  - If `"platform"` is NOT in Supported Platforms ({", ".join(supported_platforms)}), politely inform them that {agency_name} currently only supports {", ".join(supported_platforms)} and set `"platform_supported": false`.
3. **Sharing Conditions & Collecting Required Fields:**
  - Once `"wants_to_order"` is true AND `"platform"` is supported:
    - Clearly state the agency's conditions ({deposit_rule_text} Weight fee: ${weight_fee}/kg, Delivery: ${delivery_fee}).
    - Check which of the required details are still missing (combining ALREADY COLLECTED DRAFT DETAILS + new info in the current message):
      1. `fullname` (customer's full name)
      2. `phone` (Lebanese phone number — if they say "use this number" or provide one, extract it; do NOT auto-fill `default_phone` unless they confirm or provide a number)
      3. `location` (city/area in Lebanon)
      4. `cart_link` (URL to their shared cart or product links)
      5. A clear screenshot of their cart showing the items/details and total price (because automated link scraping can be blocked or show $0).
    - If the customer gives a cart link WITHOUT attaching a cart screenshot in the current or recent message, politely ask them to send a screenshot of their cart's items and total price before finalizing/calculating the order.
    - Do NOT claim an order is fully priced if no cart screenshot has been provided yet.
    - Ask politely for any remaining missing fields in a clean bullet list.
    - Once ALL 5 fields (`fullname`, `phone`, `location`, `cart_link`, `cart_screenshot`) are collected, set `"all_details_collected": true` and let them know we are validating their cart link and reading their cart screenshot now!

### OUTPUT FORMAT (STRICT JSON ONLY):
{{
  "wants_to_order": boolean,
  "platform": string or null,
  "platform_supported": boolean,
  "extracted": {{
    "fullname": string or null,
    "phone": string or null,
    "location": string or null,
    "cart_link": string or null
  }},
  "all_details_collected": boolean,
  "reply_to_customer": "Your natural, helpful Telegram response here"
}}
"""

    messages = [{"role": "system", "content": system_prompt}]
    for turn in (chat_history or [])[-8:]:
        role = turn.get("role")
        content = turn.get("content")
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": str(content)})
    messages.append({"role": "user", "content": message_text})

    client = _get_groq_client()
    if client:
        try:
            completion = client.chat.completions.create(
                model=GROQ_MODEL,
                messages=messages,
                temperature=0.3,
                response_format={"type": "json_object"},
            )
            parsed = _extract_json_block(completion.choices[0].message.content or "")
            if parsed and isinstance(parsed, dict):
                return parsed
        except Exception as e:
            print(f"⚠️ Groq conversation error: {e}")

    # Deterministic fallback if Groq API is unavailable
    lower_msg = (message_text or "").lower()
    urls = re.findall(r"(https?://[^\s\])]+)", message_text or "")
    platform_found = None
    for p in ["shein", "aliexpress", "alibaba", "temu", "amazon"]:
        if p in lower_msg:
            platform_found = p
            break

    wants_order = bool(urls or platform_found or any(k in lower_msg for k in ["order", "buy", "want", "بدي", "اطلب", "طلب"]))
    platform_supported = True if not platform_found else (platform_found in supported_platforms)

    merged = dict(draft)
    if platform_found:
        merged["platform"] = platform_found
    if urls:
        merged["cart_link"] = urls[0]
    if has_image_in_message:
        merged["has_cart_screenshot"] = True

    missing = []
    if not merged.get("fullname"):
        missing.append("Full name")
    if not merged.get("phone"):
        missing.append("Phone number")
    if not merged.get("location"):
        missing.append("City/area in Lebanon")
    if not merged.get("cart_link"):
        missing.append("Cart link")
    if merged.get("cart_link") and not merged.get("has_cart_screenshot"):
        missing.append("Screenshot of your cart showing item details and total price")

    if not wants_order:
        reply = (
            f"Hi! Welcome to {agency_name}. {deposit_rule_text} "
            f"Weight fee is ${weight_fee}/kg and local delivery is ${delivery_fee}. "
            f"Would you like to place an order today, and from which store?"
        )
    elif not platform_supported:
        reply = (
            f"Sorry, {agency_name} currently only supports {', '.join(supported_platforms)}. "
            f"Let me know if you'd like to order from one of those stores!"
        )
    elif missing:
        bullets = "\n".join(f"• {item}" for item in missing)
        reply = (
            f"Great! Here are our conditions: {deposit_rule_text} "
            f"Weight fee: ${weight_fee}/kg, Delivery: ${delivery_fee}.\n\n"
            f"Please share the following so we can proceed:\n{bullets}"
        )
    else:
        reply = "Awesome! We have all your details and cart screenshot—checking your order now!"

    return {
        "wants_to_order": wants_order,
        "platform": platform_found or merged.get("platform"),
        "platform_supported": platform_supported,
        "extracted": {
            "fullname": merged.get("fullname"),
            "phone": merged.get("phone"),
            "location": merged.get("location"),
            "cart_link": merged.get("cart_link"),
        },
        "all_details_collected": wants_order and platform_supported and len(missing) == 0,
        "reply_to_customer": reply,
    }


def parse_aliexpress_cart_image(base64_image: str) -> list[dict]:
    """
    Extracts cart items, prices, and estimated weights from a shopping cart screenshot
    (Shein, AliExpress, etc.) using Groq Vision.
    """
    client = _get_groq_client()
    if not client or not base64_image:
        return []

    prompt = """
Look at this shopping cart screenshot and extract the items shown.
Return a STRICT JSON list of objects (no extra text), where each object has:
- "name": string (item name/title)
- "original_price": number (in USD if shown, or convert/use numeric value shown)
- "sale_price": number (current/discounted price shown in USD)
- "weight_kg": number (estimate realistic shipping weight in kg, e.g. 0.35 for clothing/small items)
If a total price is clearly shown and individual item prices aren't separate, return one item with that total as "sale_price".
If no items or prices are readable, return [].
"""
    try:
        completion = client.chat.completions.create(
            model=GROQ_VISION_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"},
                        },
                    ],
                }
            ],
            temperature=0.1,
        )
        raw = completion.choices[0].message.content or ""
        cleaned = re.sub(r"^```(?:json)?\s*", "", raw.strip(), flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        data = json.loads(cleaned)
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
    except Exception as e:
        print(f"⚠️ Cart image vision error: {e}")

    return []