import datetime
from sqlalchemy import Column, Integer, String, Float, Boolean, ForeignKey, DateTime, Text
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class Agent(Base):
    __tablename__ = "agents"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    phone_number = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    aliexpress_email = Column(String, nullable=True)
    telegram_chat_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    rules = relationship("AgentRules", back_populates="agent", uselist=False)
    orders = relationship("Order", back_populates="agent")
    notifications = relationship("AgentNotification", back_populates="agent", cascade="all, delete-orphan")


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, index=True)
    fullname = Column(String, nullable=False)
    phone_number = Column(String, unique=True, index=True, nullable=False)
    location = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    orders = relationship("Order", back_populates="customer")


class AgentRules(Base):
    __tablename__ = "agent_rules"

    id = Column(Integer, primary_key=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    supported_platforms = Column(String, default="shein,aliexpress")
    ignore_sales = Column(Boolean, default=False)
    weight_fee_per_kg = Column(Float, default=10.0)
    require_advance_payment = Column(Boolean, default=True)
    advance_payment_percentage = Column(Float, default=50.0)
    transfer_app = Column(String, default="OMT")
    tier_threshold = Column(Float, nullable=True)
    tier_reward_type = Column(String, nullable=True)
    tier_reward_value = Column(Float, default=0.0)

    agent = relationship("Agent", back_populates="rules")


class DeliveryZone(Base):
    __tablename__ = "delivery_zones"

    id = Column(Integer, primary_key=True, index=True)
    zone_name = Column(String, unique=True, index=True, nullable=False)
    fee = Column(Float, nullable=False)


class Order(Base):
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True)

    platform = Column(String, default="shein")
    cart_link = Column(Text, nullable=True)
    agent_notes = Column(Text, nullable=True)
    receipt_media = Column(Text, nullable=True)

    subtotal = Column(Float, default=0.0, nullable=False)
    total_weight_kg = Column(Float, default=0.0, nullable=False)
    weight_surcharge = Column(Float, default=0.0, nullable=False)
    delivery_fee = Column(Float, default=0.0, nullable=False)
    final_price = Column(Float, default=0.0, nullable=False)

    advance_payment_amount = Column(Float, default=0.0, nullable=False)
    remaining_cod_amount = Column(Float, default=0.0, nullable=False)
    transfer_app_used = Column(String, default="OMT", nullable=False)

    # Lifecycle: PROCESSING -> FIXING_CART_ISSUES -> PENDING_DEPOSIT -> PENDING_REVIEW -> READY_TO_ORDER -> ORDERED
    status = Column(String, default="PROCESSING")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    agent = relationship("Agent", back_populates="orders")
    customer = relationship("Customer", back_populates="orders")
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "order_items"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)

    name = Column(String, nullable=False)
    original_price = Column(Float, nullable=False)
    sale_price = Column(Float, nullable=True)
    weight_kg = Column(Float, default=0.3)
    product_url = Column(String, nullable=True)

    order = relationship("Order", back_populates="items")


class AgentNotification(Base):
    __tablename__ = "agent_notifications"

    id = Column(Integer, primary_key=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=True)
    event_type = Column(String, nullable=False)  # NEW_ORDER, CART_UPDATED, DEPOSIT_SUBMITTED, CART_ISSUE
    message = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    agent = relationship("Agent", back_populates="notifications")