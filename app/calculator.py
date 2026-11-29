from typing import Dict, List


def calculate_order_total(
    items: List[Dict], rules: Dict, delivery_fee: float = 0.0
) -> Dict:
  subtotal = 0.0
  total_weight = 0.0
  ignore_sales = rules.get("ignore_sales", False)
  weight_fee_per_kg = rules.get("weight_fee_per_kg", 10.0)

  # 1. Calculate item subtotals and weight (quantity removed/defaulted to 1)
  for item in items:
    qty = 1  # Simplified: quantity removed as requested
    orig_price = item.get("original_price", 0.0)
    sale_price = item.get("sale_price")

    if ignore_sales or sale_price is None:
      unit_price = orig_price
    else:
      unit_price = sale_price

    subtotal += unit_price * qty
    item_weight = item.get("weight_kg", 0.3)
    total_weight += item_weight * qty

  # 2. Weight surcharge & Delivery
  weight_surcharge = total_weight * weight_fee_per_kg

  # 3. Tier rewards check
  tier_threshold = rules.get("tier_threshold")
  tier_reward_type = rules.get("tier_reward_type")
  tier_reward_value = rules.get("tier_reward_value", 0.0)
  applied_reward = None
  effective_delivery_fee = delivery_fee

  if tier_threshold and subtotal >= tier_threshold:
    if tier_reward_type == "free_delivery":
      effective_delivery_fee = 0.0
      applied_reward = "Free Delivery Tier Unlocked!"
    elif tier_reward_type == "discount_percentage":
      discount_val = subtotal * (tier_reward_value / 100.0)
      subtotal -= discount_val
      applied_reward = f"{tier_reward_value}% Tier Discount Applied!"

  # 4. Final calculation
  final_price = subtotal + weight_surcharge + effective_delivery_fee

  # 5. Payment splitting logic (Advance vs. Remaining COD)
  require_advance = rules.get("require_advance_payment", False)
  advance_percentage = rules.get("advance_payment_percentage", 0.0)
  transfer_app = rules.get("transfer_app", "OMT")

  advance_amount_due = (
      round(final_price * (advance_percentage / 100.0), 2)
      if require_advance
      else 0.0
  )
  remaining_cod_amount = round(final_price - advance_amount_due, 2)

  return {
      "subtotal": round(subtotal, 2),
      "total_weight_kg": round(total_weight, 2),
      "weight_surcharge": round(weight_surcharge, 2),
      "delivery_fee": round(effective_delivery_fee, 2),
      "final_price": round(final_price, 2),
      "requires_manual_review": require_advance,
      "advance_payment_required_amount": advance_amount_due,
      "remaining_cod_amount": remaining_cod_amount,
      "transfer_app": transfer_app if require_advance else "None (Full COD)",
      "applied_tier_reward": applied_reward,
  }