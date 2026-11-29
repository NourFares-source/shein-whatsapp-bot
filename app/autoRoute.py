from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from app.models import Order, OrderItem, Agent # Adjust imports to match your project structure

from app.database import get_db  # Assuming you have a dependency to get the async DB session
router = APIRouter(prefix="/webhook/agency", tags=["Agency Automation"])

@router.post("/orders/{order_id}/automate-shein")
async def trigger_shein_automation(order_id: int, db: AsyncSession = Depends(get_db)):
    # 1. Fetch the order along with its customer, agent, and order items (with product_urls)
    result = await db.execute(
        select(Order)
        .options(selectinload(Order.agent), selectinload(Order.items))
        .where(Order.id == order_id)
    )
    order = result.scalar_one_or_none()
    
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    
    agent = order.agent
    if not agent or not agent.shein_email:
        raise HTTPException(status_code=400, detail="Agent Shein email is not configured.")
    
    # Extract product URLs from the order items
    product_urls = [item.product_url for item in order.items if item.product_url]
    
    if not product_urls:
        raise HTTPException(status_code=400, detail="No product URLs found for this order.")
    
    # 2. Run the Playwright automation asynchronously
    try:
        await automate_shein_cart(agent.shein_email, product_urls)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Automation failed: {str(e)}")
        
    return {"status": "success", "message": f"Successfully automated Shein cart for {agent.shein_email}!"}