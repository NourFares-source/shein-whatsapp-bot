import base64
from datetime import datetime
import requests
import streamlit as st

BACKEND_URL = "http://localhost:8000"

st.set_page_config(page_title="Lebanese Shopping Agency Portal", page_icon="🛍️", layout="wide")

# 1. Restore session state from URL query params on browser refresh
if "token" not in st.session_state:
    st.session_state.token = st.query_params.get("token", None)
if "agent_id" not in st.session_state:
    raw_id = st.query_params.get("agent_id", None)
    st.session_state.agent_id = int(raw_id) if raw_id else None
if "agent_name" not in st.session_state:
    st.session_state.agent_name = st.query_params.get("agent_name", None)
if "sim_chat_log" not in st.session_state:
    st.session_state.sim_chat_log = []
if "rules_loaded_for_agent" not in st.session_state:
    st.session_state.rules_loaded_for_agent = None


def _format_order_date(raw_dt: str | None) -> str:
    if not raw_dt:
        return ""
    try:
        dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(raw_dt)[:16]


def _sync_rules_into_widget_state(agent_id: int | None, headers: dict):
    """Fetches saved rules from the backend and populates explicit widget keys once per session/agent."""
    if not agent_id or st.session_state.rules_loaded_for_agent == agent_id:
        return

    saved_rules = {
        "supported_platforms": "shein,aliexpress",
        "ignore_sales": False,
        "weight_fee_per_kg": 10.0,
        "delivery_fee": 4.0,
        "require_advance_payment": True,
        "advance_payment_percentage": 50.0,
        "transfer_app": "OMT",
        "telegram_chat_id": "",
    }
    try:
        rules_get = requests.get(f"{BACKEND_URL}/webhook/agency/rules", headers=headers, timeout=5)
        if rules_get.status_code == 200:
            saved_rules.update(rules_get.json())
    except Exception:
        pass

    default_platforms = [
        p.strip()
        for p in (saved_rules.get("supported_platforms") or "shein,aliexpress").split(",")
        if p.strip()
    ]
    platform_options = ["shein", "aliexpress", "alibaba", "temu", "amazon"]
    for p in default_platforms:
        if p not in platform_options:
            platform_options.append(p)

    adv_val = float(saved_rules.get("advance_payment_percentage", 50.0))
    transfer_options = ["OMT", "Whish Money"]
    saved_app = saved_rules.get("transfer_app")
    if saved_app not in transfer_options:
        saved_app = "OMT"

    st.session_state["rule_platform_options"] = platform_options
    st.session_state["rule_platforms"] = default_platforms
    st.session_state["rule_ignore_sales"] = bool(saved_rules.get("ignore_sales", False))
    st.session_state["rule_weight_fee"] = float(saved_rules.get("weight_fee_per_kg", 10.0))
    st.session_state["rule_delivery_fee"] = float(saved_rules.get("delivery_fee", 4.0))
    st.session_state["rule_require_deposit"] = bool(saved_rules.get("require_advance_payment", True))
    st.session_state["rule_advance_pct"] = adv_val if adv_val > 0 else 50.0
    st.session_state["rule_transfer_app"] = saved_app
    st.session_state["rule_tg_chat_id"] = str(saved_rules.get("telegram_chat_id") or "")
    st.session_state.rules_loaded_for_agent = agent_id


with st.sidebar:
    st.header("🔐 Agent Portal")
    if not st.session_state.token:
        auth_mode = st.radio("Mode", ["Login", "Sign Up"])
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")

        if auth_mode == "Sign Up":
            name = st.text_input("Agency Name")
            phone = st.text_input("Phone Number (Optional)")
            aliexpress_email = st.text_input("Store Account Email (Optional)")
            if st.button("Register Agency"):
                payload = {
                    "name": name,
                    "email": email,
                    "password": password,
                    "phone_number": phone,
                    "aliexpress_email": aliexpress_email,
                }
                res = requests.post(f"{BACKEND_URL}/auth/signup", json=payload)
                if res.status_code == 200:
                    st.success("Registered successfully! Please log in.")
                else:
                    st.error(res.text)
        else:
            if st.button("Log In"):
                res = requests.post(
                    f"{BACKEND_URL}/auth/login",
                    json={"email": email, "password": password},
                )
                if res.status_code == 200:
                    data = res.json()
                    st.session_state.token = data["access_token"]
                    st.session_state.agent_id = data["agent_id"]
                    st.session_state.agent_name = data.get("agent_name", email.split("@")[0])
                    st.session_state.rules_loaded_for_agent = None

                    st.query_params["token"] = st.session_state.token
                    st.query_params["agent_id"] = str(st.session_state.agent_id)
                    st.query_params["agent_name"] = st.session_state.agent_name

                    st.success("Logged in!")
                    st.rerun()
                else:
                    st.error("Invalid credentials")
    else:
        st.success(f"Logged in as: **{st.session_state.agent_name}**")
        if st.button("Log Out"):
            st.session_state.token = None
            st.session_state.agent_id = None
            st.session_state.agent_name = None
            st.session_state.sim_chat_log = []
            st.session_state.rules_loaded_for_agent = None
            st.query_params.clear()
            st.rerun()

        headers = {"Authorization": f"Bearer {st.session_state.token}"}
        _sync_rules_into_widget_state(st.session_state.agent_id, headers)

        st.markdown("---")
        st.markdown("### ⚙️ Agency Conditions & Platforms")
        selected_platforms = st.multiselect(
            "Supported Platforms",
            options=st.session_state.get("rule_platform_options", ["shein", "aliexpress", "alibaba", "temu", "amazon"]),
            key="rule_platforms",
        )
        ignore_sales = st.checkbox(
            "Ignore Sale Prices (Use Original)",
            key="rule_ignore_sales",
        )
        weight_fee = st.number_input(
            "Weight Fee ($ per kg)",
            key="rule_weight_fee",
        )
        delivery_fee = st.number_input(
            "Delivery Cost ($)",
            min_value=0.0,
            step=0.5,
            key="rule_delivery_fee",
        )
        require_deposit = st.checkbox(
            "Require Prior Deposit",
            key="rule_require_deposit",
        )
        advance_pct = st.number_input(
            "Prior Deposit (%)",
            disabled=not require_deposit,
            key="rule_advance_pct",
        )
        transfer_app = st.selectbox(
            "Transfer App",
            ["OMT", "Whish Money"],
            key="rule_transfer_app",
        )
        telegram_chat_id = st.text_input(
            "Telegram Chat ID (for Phone Alerts)",
            placeholder="e.g. 5734634142",
            key="rule_tg_chat_id",
        )

        if st.button("💾 Save Agency Rules"):
            rules_payload = {
                "supported_platforms": ",".join(selected_platforms),
                "ignore_sales": ignore_sales,
                "weight_fee_per_kg": weight_fee,
                "delivery_fee": delivery_fee,
                "require_advance_payment": require_deposit,
                "advance_payment_percentage": advance_pct if require_deposit else 0.0,
                "transfer_app": transfer_app,
                "telegram_chat_id": telegram_chat_id.strip(),
            }
            r_res = requests.post(f"{BACKEND_URL}/webhook/agency/rules", json=rules_payload, headers=headers)
            if r_res.status_code == 200:
                st.session_state.rules_loaded_for_agent = None
                st.success("Agency rules updated!")
                st.rerun()
            else:
                st.error(f"Could not save rules: {r_res.text}")

# --- MAIN PAGE ---
st.markdown("<h1>🛍️ Lebanese Shopping Agency Management Platform</h1>", unsafe_allow_html=True)

if not st.session_state.token:
    st.warning("Please log in via the sidebar to access your agency dashboard and simulator.")
else:
    headers = {"Authorization": f"Bearer {st.session_state.token}"}

    # --- LIVE AGENT NOTIFICATION BANNER ---
    try:
        notif_res = requests.get(f"{BACKEND_URL}/webhook/agency/notifications", headers=headers, timeout=5)
        if notif_res.status_code == 200:
            notifications = notif_res.json()
            unread = [n for n in notifications if not n["is_read"]]
            if unread:
                with st.expander(f"🔔 You have {len(unread)} new notification(s)!", expanded=True):
                    for n in unread:
                        st.info(f"**[{n['event_type']}]** {n['message']}")
                    if st.button("✔️ Mark All Notifications as Read"):
                        requests.post(f"{BACKEND_URL}/webhook/agency/notifications/mark-read", headers=headers)
                        st.rerun()
    except Exception:
        pass

    tab1, tab2 = st.tabs(["💬 Smart Customer Chat Simulator", "📊 Orders & Fulfillment Control"])

    # ==========================================================================
    # TAB 1: MULTI-TURN CUSTOMER CHAT SIMULATOR
    # ==========================================================================
    with tab1:
        st.subheader("Customer Chat Simulator (Multi-Turn AI State Machine)")
        col_left, col_right = st.columns([1, 1])

        with col_left:
            customer_phone = st.text_input("Customer Telegram ID / Test ID", value="tg_96170999888")
            customer_message = st.text_area(
                "Customer Message",
                value="Hi! I want to order some clothes from Shein.",
                height=110,
            )
            uploaded_image = st.file_uploader(
                "📸 Attach Cart Screenshot or Deposit Transfer Receipt (Optional)",
                type=["png", "jpg", "jpeg", "webp"],
            )

            btn_col1, btn_col2 = st.columns(2)
            with btn_col1:
                send_clicked = st.button("📨 Send Message", use_container_width=True)
            with btn_col2:
                if st.button("🧹 Clear Local Chat View", use_container_width=True):
                    st.session_state.sim_chat_log = []
                    st.rerun()

            if send_clicked:
                payload = {
                    "From": customer_phone,
                    "Body": customer_message,
                }
                if uploaded_image is not None:
                    b64_str = base64.b64encode(uploaded_image.getvalue()).decode("utf-8")
                    payload["NumMedia"] = 1
                    payload["MediaBase64"] = b64_str

                st.session_state.sim_chat_log.append(
                    {"sender": f"Customer ({customer_phone})", "text": customer_message or "[Attachment Sent]"}
                )

                res = requests.post(
                    f"{BACKEND_URL}/webhook/{st.session_state.agent_id}",
                    params={"agent_id": st.session_state.agent_id},
                    json=payload,
                )
                if res.status_code == 200:
                    resp_json = res.json()
                    bot_reply = resp_json.get("reply", str(resp_json))
                    st.session_state.sim_chat_log.append({"sender": "Agency AI Bot", "text": bot_reply})
                    st.success(f"Status: {resp_json.get('status')}")
                    with st.expander("🔍 Raw Webhook JSON Debug"):
                        st.json(resp_json)
                else:
                    st.error(res.text)

        with col_right:
            st.markdown("#### 📱 Live Conversation Preview")
            if st.button("🔄 Refresh Chat & Check Background Replies"):
                st.rerun()

            try:
                sim_res = requests.get(f"{BACKEND_URL}/webhook/simulator/messages/{customer_phone}", timeout=5)
                if sim_res.status_code == 200:
                    st.session_state.sim_chat_log = sim_res.json()
            except Exception:
                pass

            if not st.session_state.sim_chat_log:
                st.info("Send a message on the left to test the smart AI state machine!")
            else:
                for entry in st.session_state.sim_chat_log:
                    if entry["sender"].startswith("Customer"):
                        st.chat_message("user").write(f"**{entry['sender']}:**\n\n{entry['text']}")
                    else:
                        st.chat_message("assistant").write(f"**{entry['sender']}:**\n\n{entry['text']}")

    # ==========================================================================
    # TAB 2: ORDERS & AGENT FULFILLMENT WORKFLOW
    # ==========================================================================
    with tab2:
        st.subheader("Incoming Orders & Fulfillment Workflow")
        if st.button("🔄 Refresh Orders & Notifications"):
            st.rerun()

        try:
            res = requests.get(f"{BACKEND_URL}/webhook/agency/orders", headers=headers)
            if res.status_code == 200:
                orders = res.json()
                if orders:
                    st.success(f"Loaded {len(orders)} order(s) successfully!")

                    display_rows = [
                        {
                            "ID": o["id"],
                            "Date": _format_order_date(o.get("created_at")),
                            "Platform": (o.get("platform") or "").upper(),
                            "Status": o["fulfillment_status"],
                            "Customer": o["customer_name"],
                            "Contact / TG ID": o["customer_phone"],
                            "Location": o.get("customer_location", ""),
                            "Subtotal ($)": o["subtotal"],
                            "Total ($)": o["final_price"],
                            "Deposit ($)": o["advance_payment_amount"],
                            "Cart Link": o.get("cart_link", ""),
                        }
                        for o in orders
                    ]
                    st.dataframe(display_rows, use_container_width=True)

                    st.markdown("---")
                    st.markdown("### 🛠️ Order Inspection & State Actions")
                    order_map = {o["id"]: o for o in orders}
                    selected_order_id = st.selectbox(
                        "Select Order ID to Manage",
                        list(order_map.keys()),
                        format_func=lambda oid: f"Order #{oid} — {order_map[oid]['customer_name']} ({order_map[oid]['fulfillment_status']})",
                    )
                    current_order = order_map[selected_order_id]

                    info_col, media_col = st.columns([2, 1])
                    with info_col:
                        st.markdown(f"**Customer:** {current_order['customer_name']} (`{current_order['customer_phone']}`)")
                        st.markdown(f"**Date Placed:** {_format_order_date(current_order.get('created_at')) or 'N/A'}")
                        st.markdown(f"**Location:** {current_order.get('customer_location') or 'N/A'}")
                        st.markdown(f"**Platform:** {(current_order.get('platform') or 'shein').upper()}")
                        st.markdown(f"**Current State:** {current_order['fulfillment_status']}")
                        if current_order.get("agent_notes"):
                            st.warning(f"**Current Issue Notes:**\n{current_order['agent_notes']}")

                        if current_order.get("cart_link"):
                            st.link_button("🔗 Open Customer Cart Link to Add Items", current_order["cart_link"])
                            st.code(current_order["cart_link"], language=None)

                    with media_col:
                        st.markdown("**💳 Deposit Receipt Proof:**")
                        if current_order.get("receipt_media"):
                            st.image(current_order["receipt_media"], caption="Uploaded Transfer Receipt", use_container_width=True)
                        else:
                            st.caption("No transfer receipt uploaded yet.")

                    with st.expander("⚠️ Report Cart Issue to Customer (Out of Stock / Invalid Link / Region Block)"):
                        issue_note = st.text_area(
                            "Describe the issue(s) so the bot can notify the customer to fix their cart:",
                            placeholder="e.g., Item #2 (Black Dress) is out of stock in size M, and the cosmetic item cannot ship to Lebanon.",
                            key=f"issue_txt_{selected_order_id}",
                        )
                        if st.button("📤 Send Issue Notes to Customer", key=f"send_issue_{selected_order_id}"):
                            flag_res = requests.post(
                                f"{BACKEND_URL}/webhook/agency/orders/{selected_order_id}/flag-issue",
                                json={"notes": issue_note},
                                headers=headers,
                            )
                            if flag_res.status_code == 200:
                                st.success("Issue sent to customer! Order moved to 'Fixing Cart Issues'.")
                                st.rerun()
                            else:
                                st.error(flag_res.text)

                    st.markdown("#### 🔄 Update Order Lifecycle State")
                    c1, c2, c3 = st.columns(3)
                    with c1:
                        if st.button("🟢 Verify Deposit → Ready to Order", use_container_width=True, key=f"dep_{selected_order_id}"):
                            r = requests.post(f"{BACKEND_URL}/webhook/agency/orders/{selected_order_id}/approve-deposit", headers=headers)
                            if r.status_code == 200:
                                st.success("Deposit confirmed! Order is now READY TO ORDER.")
                                st.rerun()
                            else:
                                st.error(r.text)
                    with c2:
                        if st.button("🛒 Mark as Ordered", use_container_width=True, key=f"ord_{selected_order_id}"):
                            r = requests.post(f"{BACKEND_URL}/webhook/agency/orders/{selected_order_id}/mark-ordered", headers=headers)
                            if r.status_code == 200:
                                st.success("Order marked as ORDERED!")
                                st.rerun()
                            else:
                                st.error(r.text)
                    with c3:
                        if st.button("🎉 Mark Delivered", use_container_width=True, key=f"del_{selected_order_id}"):
                            r = requests.post(f"{BACKEND_URL}/webhook/agency/orders/{selected_order_id}/mark-delivered", headers=headers)
                            if r.status_code == 200:
                                st.success("Order marked as DELIVERED!")
                                st.rerun()
                            else:
                                st.error(r.text)
                else:
                    st.info("No orders found yet for your agency.")
            else:
                st.error(f"Failed to load orders: {res.text}")
        except Exception as e:
            st.error(f"Connection error: {e}")