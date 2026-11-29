🛍️ Shein WhatsApp Bot & Management Platform — Project Specification
🚀 Project Overview
A multi-tenant WhatsApp automation bot and management platform tailored for Lebanese Shein agencies. It automates customer cart parsing (links/screenshots), calculates pricing based on custom agent rules, splits payments between OMT/Whish advance deposits and Cash on Delivery (COD), and tracks orders and customers.

🛠️ Tech Stack & Architecture
Backend: FastAPI (Python), SQLAlchemy (Async), Alembic

Database: PostgreSQL (Containerized)

State Management: Redis & Redis Async / ARQ

Frontend & Dashboard: Streamlit

AI Engine: Groq SDK (Qwen Vision/LLM for cart and text parsing)

Deployment: Docker Compose (docker-compose.yml)

📅 Development Roadmap & Status
Phase 1: Foundation & Core Calculation Engine (✅ COMPLETED)
[x] Docker Compose orchestration for FastAPI, PostgreSQL, Redis, and Streamlit.

[x] Database schemas (Agent, Customer, AgentRules, DeliveryZone, Order, OrderItem).

[x] Lebanese agency pricing & payment-splitting engine (calculator.py): handles sale prices, weight fees ($/kg), tier rewards (free delivery), advance deposits (OMT/Whish), and remaining COD balances.

[x] Streamlit Agent Dashboard control center (app.py).

Phase 2: WhatsApp Webhook & AI Cart Parsing (✅ COMPLETED)
[x] FastAPI WhatsApp Webhook router (webhook.py) handling Meta verification (GET) and incoming events (POST).

[x] Redis state machine integration (redis_client.py) for tracking customer conversation flows.

[x] Groq AI Vision / Text parser service (ai_service.py) to convert raw customer cart text, links, and screenshots into structured JSON items.

[x] Automated quotation generator that creates database orders and replies with itemized pricing breakdowns.

Phase 3: Agent Management, Auth & Multi-Tenant Scoping (✅ COMPLETED)
[x] Secure JWT Authentication & Agent Signup/Login endpoints (with native bcrypt password hashing and linked shein_email for cart configuration).

[x] Multi-tenant scoping (allowing agents to manage their own custom rules and view isolated order lists via /agency/orders).

[x] Streamlit dashboard integrated with authentication portals and an interactive WhatsApp Chat Simulator.

Phase 4: Payment Verification & Order Fulfillment Workflow (✅ COMPLETED)
[x] Customer OMT/Whish receipt upload handling via WhatsApp (transitioning orders to review states).

[x] Dashboard action buttons for approving advance deposits (APPROVE_DEPOSIT 
→ PAID), marking orders placed (ORDERED), and completing fulfillment (DELIVERED).

[x] Human-readable fulfillment status mapping (fulfillment_status) exposed directly in agency order API responses and dashboard tables.

Phase 5: Automated Shein Cart Placement & Account Config (✅ COMPLETED / 🚧 PARKED)
[x] Agent Shein account email integration (shein_email) captured during registration and stored in PostgreSQL/FastAPI routes.

[x] Playwright integration structured in shein_automation.py and connected to backend trigger endpoints (/automate-shein).

[ ] Pending Execution: Downloading local Chromium/Playwright container browser binaries when stable network bandwidth is available.

Phase 6: Verified Third-Party Authentication & Production Hardening (🚧 UP NEXT)
[ ] Multi-Provider OAuth 2.0 Integration:

Implement single-click social sign-in (Google, Microsoft/Outlook, Yahoo) for agent registration to eliminate fake email signups.

Automatically map verified OAuth email addresses directly to agent accounts and default shein_email fields.

Generate standard internal JWT tokens upon successful OAuth callback for seamless session persistence.

[ ] Database Migrations: Run Alembic migrations to apply pending schema updates (shein_email on agents, product_url on order items).

[ ] Production Security & Deployment:

Secure environment variables and database access credentials.

Configure SSL/HTTPS reverse proxy (Nginx / Caddy) for live WhatsApp webhook endpoints.

Perform end-to-end testing with a live Meta WhatsApp Business number.

How We'll Structure Multi-Provider OAuth Next Time:
Generic Backend OAuth Handler (app/auth.py): A clean endpoint like /auth/oauth/callback that accepts tokens from multiple providers (Google, Microsoft, Yahoo) using a unified library like httpx or authlib.

Flexible Streamlit Auth Buttons (app.py): Dedicated login options for Google, Outlook/Microsoft, and Yahoo so agents can use their primary, verified email provider regardless of browser choice.


Rebuild Docker Containers with Updated Package Versions

Action: Ensure your requirements.txt specifies compatible versions (alembic==1.13.2 and sqlalchemy[asyncio]==2.0.35), then run docker compose down followed by docker compose up -d --build.

Verification: Docker build logs complete successfully without any package or dependency conflict errors.

Run the Pending Database Migration Inside Docker

Action: Execute docker compose exec web alembic upgrade head to apply the missing product_url column to your container's PostgreSQL database.

Verification: The terminal confirms the migration was applied successfully (Running upgrade -> 4ae7fea59301).

Verify Order Ingestion via Postman

Action: Send a test JSON payload to your FastAPI webhook endpoint (POST http://localhost:8000/webhook?agent_id=2) to verify that orders insert cleanly without throwing a 500 Internal Server Error.

Verification: Postman returns a 200 OK response status and the new order appears instantly in your Streamlit dashboard table.

Test the Playwright Shein Automation Trigger

Action: Click the Automate Shein button in your Streamlit dashboard for a valid order and monitor your FastAPI container logs.

Verification: The container logs display the execution trace (e.g., 🚀 Starting Shein automation... and ✅ Successfully added), and items appear in the target Shein cart.

Fix Streamlit Session Persistence on Page Refresh

Action: Refactor your authentication flow in app.py to store login states using st.session_state flags so refreshing the browser tab does not wipe user credentials.

Verification: Refreshing the browser page keeps you logged into the agent portal without redirecting back to the login screen.