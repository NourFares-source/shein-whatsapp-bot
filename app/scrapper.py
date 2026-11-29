import asyncio
import re
from playwright.async_api import async_playwright
from app.ai_service import parse_aliexpress_cart_image


async def audit_and_scrape_cart_link(url: str, platform: str = "shein", fallback_text: str = "") -> dict:
    """
    Follows mobile/desktop share links, checks for invalid/private links, out-of-stock items,
    and region/shipping restrictions, and extracts valid items + prices.

    Returns:
    {
        "is_valid": bool,
        "issues": list[str],
        "items": list[dict],
        "resolved_url": str
    }
    """
    issues = []
    items = []
    resolved_url = url

    # Immediately catch private browser cart URLs that cannot be viewed externally
    if "shoppingcart/index.html" in url.lower():
        return {
            "is_valid": False,
            "issues": [
                "Private cart link detected (`shoppingcart/index.html`). Please use the **Share Cart** button inside the mobile app to generate a public share link."
            ],
            "items": [],
            "resolved_url": url,
        }

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        # Mobile User-Agent ensures api-shein / s.aliexpress mobile share links resolve to public cart previews
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
            ),
            viewport={"width": 390, "height": 844},
        )
        page = await context.new_page()

        try:
            response = await page.goto(url, timeout=40000, wait_until="domcontentloaded")
            await asyncio.sleep(4)
            resolved_url = page.url

            if response and response.status >= 400:
                issues.append(f"Cart link returned HTTP error {response.status} (invalid or expired link).")
                return {"is_valid": False, "issues": issues, "items": [], "resolved_url": resolved_url}

            # Scroll to load lazy items
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await asyncio.sleep(1.5)

            page_text = (await page.inner_text("body")).lower()

            # 1. Check for login wall / expired share link
            if any(phrase in resolved_url.lower() for phrase in ["login", "signin", "passport"]):
                issues.append("The link redirected to a login screen. Please share a public cart link from the app.")
                return {"is_valid": False, "issues": issues, "items": [], "resolved_url": resolved_url}

            if any(phrase in page_text for phrase in ["share link has expired", "bag is empty", "cart is empty", "page not found", "404"]):
                issues.append("Your shared cart appears to be empty or the share link has expired.")
                return {"is_valid": False, "issues": issues, "items": [], "resolved_url": resolved_url}

            # 2. Scan product cards (works across Shein shared bags & AliExpress shared lists/items)
            card_selectors = (
                "[class*='cart-product'], [class*='bag-item'], [class*='goods-item'], "
                "[class*='item-card'], [class*='product-container'], .comet-checkbox-group > div"
            )
            cart_rows = await page.query_selector_all(card_selectors)

            for idx, row in enumerate(cart_rows, start=1):
                row_text = (await row.inner_text()).strip()
                row_lower = row_text.lower()

                title_el = await row.query_selector("a[title], [class*='title'], [class*='name'], h3, h4")
                title = (await title_el.inner_text()).strip() if title_el else f"Item #{idx}"
                short_title = title[:55]

                # Check stock issues on this specific item
                if any(flag in row_lower for flag in ["sold out", "out of stock", "0 left", "unavailable"]):
                    issues.append(f"Out of stock: **{short_title}**")

                # Check shipping / region restriction on this specific item
                if any(flag in row_lower for flag in ["cannot be shipped", "does not ship", "unsupported area", "not available in your region"]):
                    issues.append(f"Unsupported shipping region: **{short_title}**")

                # Extract price
                price_val = 0.0
                price_el = await row.query_selector("[class*='price'], .product-price-value")
                if price_el:
                    price_text = await price_el.inner_text()
                    match = re.search(r'[\d,.]+', price_text.replace(',', ''))
                    if match:
                        price_val = float(match.group())

                link_el = await row.query_selector("a[href]")
                item_url = await link_el.get_attribute("href") if link_el else resolved_url
                if item_url and item_url.startswith("//"):
                    item_url = "https:" + item_url
                elif item_url and item_url.startswith("/"):
                    base_domain = "https://m.shein.com" if "shein" in platform.lower() else "https://www.aliexpress.com"
                    item_url = base_domain + item_url

                if price_val > 0 and title:
                    items.append({
                        "name": title[:100],
                        "original_price": round(price_val * 1.2, 2),
                        "sale_price": round(price_val, 2),
                        "weight_kg": 0.35,
                        "product_url": item_url,
                    })

            # Single product page fallback if no multi-item cart rows matched
            if not items and not issues:
                if any(flag in page_text for flag in ["sold out", "out of stock"]):
                    issues.append("This product is currently out of stock.")
                if any(flag in page_text for flag in ["cannot be shipped to", "does not ship to"]):
                    issues.append("This product cannot be shipped to Lebanon.")

                single_title_el = await page.query_selector("h1, [data-pl='product-title'], [class*='product-intro__head-name']")
                single_price_el = await page.query_selector(".product-price-value, [class*='price--current'], [class*='from']")
                if single_title_el and single_price_el:
                    title = (await single_title_el.inner_text()).strip()
                    price_text = await single_price_el.inner_text()
                    match = re.search(r'[\d,.]+', price_text.replace(',', ''))
                    if match:
                        price_val = float(match.group())
                        items.append({
                            "name": title[:100],
                            "original_price": round(price_val * 1.2, 2),
                            "sale_price": round(price_val, 2),
                            "weight_kg": 0.35,
                            "product_url": resolved_url,
                        })

        except Exception as e:
            print(f"⚠️ Cart audit error for {url}: {e}")
            issues.append("Could not open the cart link (connection timed out or invalid URL).")
        finally:
            await browser.close()

    # Fallback: If anti-bot blocked DOM extraction but customer included text/prices alongside link
    if not items and not issues and fallback_text:
        ai_items = parse_aliexpress_cart_text(fallback_text)
        if ai_items and isinstance(ai_items, list):
            for it in ai_items:
                it.setdefault("product_url", resolved_url)
            items.extend(ai_items)

    return {
        "is_valid": len(issues) == 0,
        "issues": issues,
        "items": items,
        "resolved_url": resolved_url,
    }