from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, EmailStr 
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.auth_utils import create_access_token, hash_password, verify_password
from app.database import get_db
from app.models import Agent, AgentRules

from jose import JWTError, jwt
from app.auth_utils import SECRET_KEY, ALGORITHM
router = APIRouter(prefix="/auth", tags=["Agent Authentication"])


class AgentSignupRequest(BaseModel):
  name: str
  email: EmailStr
  phone_number: str
  aliexpress_email: Optional[str] = None
  password: str


class AgentLoginRequest(BaseModel):
  email: EmailStr
  password: str





oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

async def get_current_agent(
    token: str = Depends(oauth2_scheme), 
    db: AsyncSession = Depends(get_db)
) -> Agent:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        subject = payload.get("sub")
        if subject is None:
            raise credentials_exception
    except JWTError as e:
        print(f"JWT Decode Error: {e}")
        raise credentials_exception

    try:
        # Check if subject is stored as an ID (digits) or an email
        if str(subject).isdigit():
            stmt = select(Agent).where(Agent.id == int(subject))
        else:
            stmt = select(Agent).where(Agent.email == subject)
            
        result = await db.execute(stmt)
        agent = result.scalars().first()
    except Exception as db_err:
        print(f"Database query error in get_current_agent: {db_err}")
        raise credentials_exception
    
    if agent is None:
        print(f"Agent not found in DB for subject: {subject}")
        raise credentials_exception
        
    return agent

@router.post("/signup")
async def signup_agent(
    payload: AgentSignupRequest, db: AsyncSession = Depends(get_db)
):
  """Registers a new Shein agency account and initializes default rules."""
  # Check if email or phone already exists
  existing = await db.execute(
      select(Agent).where(
          (Agent.email == payload.email)
          | (Agent.phone_number == payload.phone_number)
      )
  )
  if existing.scalars().first():
    raise HTTPException(
        status_code=400,
        detail="An agent with this email or phone number already exists.",
    )

  # Create new agent
  new_agent = Agent(
      name=payload.name,
      phone_number=payload.phone_number,
      aliexpress_email=payload.aliexpress_email or payload.email,
      email=payload.email,
      hashed_password=hash_password(payload.password),
  )
  db.add(new_agent)
  await db.commit()
  await db.refresh(new_agent)

  # Initialize default agent rules for this new account
  default_rules = AgentRules(
      agent_id=new_agent.id,
      ignore_sales=False,
      weight_fee_per_kg=10.0,
      require_advance_payment=True,
      advance_payment_percentage=50.0,
      transfer_app="OMT",
  )
  db.add(default_rules)
  await db.commit()

  return {
      "success": True,
      "message": "Agent registered successfully!",
      "agent_id": new_agent.id,
  }

from pydantic import BaseModel

class AgentLogin(BaseModel):
    email: str
    password: str

@router.post("/login")
async def login_agent(login_data: AgentLogin, db: AsyncSession = Depends(get_db)):
    stmt = select(Agent).where(Agent.email == login_data.email)
    result = await db.execute(stmt)
    agent = result.scalars().first()

    if not agent or not verify_password(login_data.password, agent.hashed_password):
        raise HTTPException(status_code=400, detail="Incorrect email or password")

    access_token = create_access_token(data={"sub": agent.email})
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "agent_id": agent.id,
        "agent_name": agent.name
    }