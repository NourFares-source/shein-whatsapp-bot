import asyncio
from playwright.async_api import async_playwright

async def automate_aliexpress_cart(agent_email: str, product_urls: list[str] = None):
    """
    Launches a visible browser window, navigates to AliExpress product URLs,
    dismisses popups, and automatically clicks 'Add to Cart'.
    """
    urls_to_open = product_urls if product_urls else []

    async with async_playwright() as p:
        # headless=False lets you watch the automation happen live
        browser = await p.chromium.launch(headless=False, args=["--start-maximized"])
        context = await browser.new_context(no_viewport=True)
        page = await context.new_page()

        try:
            print(f"🚀 Opening AliExpress headed browser for agent account: {agent_email}")
            
            if not urls_to_open:
                return {"status": "error", "message": "No URLs found to automate."}

            for url in urls_to_open:
                print(f"🛒 Navigating to AliExpress link: {url}")
                await page.goto(url, timeout=60000)
                await asyncio.sleep(4)  # Wait for page elements to render

                # 1. Dismiss common AliExpress pop-ups (Country/Currency modal or Cookie banners)
                try:
                    close_popup_btn = page.locator(".close-icon, .btn-close, [data-role='close'], .pop-close-btn").first
                    if await close_popup_btn.is_visible(timeout=3000):
                        await close_popup_btn.click()
                        print("🔕 Dismissed pop-up modal.")
                except Exception:
                    pass

                # 2. Attempt to automatically click 'Add to Cart'
                print("🛒 Attempting to click 'Add to Cart' automatically...")
                added_successfully = False
                
                # Try multiple common AliExpress Add to Cart button selectors
                cart_selectors = [
                    "button[class*='add-to-cart']",
                    "button[class*='buy-now']",
                    "[data-role='add-to-cart']",
                    ".ui-button-role-normal"
                ]

                for selector in cart_selectors:
                    try:
                        btn = page.locator(selector).first
                        if await btn.is_visible(timeout=4000):
                            await btn.click()
                            print(f"✅ Successfully clicked Add to Cart using selector: {selector}")
                            added_successfully = True
                            break
                    except Exception:
                        continue

                if not added_successfully:
                    print("⚠️ Could not auto-click button (likely requires selecting a size/color variant). Please select options manually.")

                # Give a short review window before moving to the next item or closing
                print("⏳ Keeping browser open for 10 seconds for visual verification...")
                await asyncio.sleep(10)

            print("🎉 AliExpress automation session completed successfully!")
            return {"status": "success", "message": "AliExpress cart automation completed!"}
            
        except Exception as e:
            print(f"❌ Automation error: {e}")
            return {"status": "error", "message": str(e)}
        finally:
            await browser.close()