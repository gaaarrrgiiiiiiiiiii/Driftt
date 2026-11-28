"""Exercise the built SPA against the release backend and PostgreSQL."""
import os
import re
from urllib.parse import urljoin

from playwright.sync_api import expect, sync_playwright


def main():
    base_url = os.environ.get("DRIFTT_SMOKE_URL", "http://localhost:3000/")
    expect.set_options(timeout=15_000)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        context = browser.new_context(base_url=base_url, timezone_id="Asia/Kolkata")
        context.set_default_timeout(15_000)
        ready = context.request.get("/api/health/ready")
        assert ready.ok and ready.json()["database"] == "ok"
        page = context.new_page()
        demo_attempts = 0

        def cold_start_once(route):
            nonlocal demo_attempts
            demo_attempts += 1
            if demo_attempts == 1:
                route.fulfill(status=503, content_type="text/html", body="Starting Driftt")
            else:
                route.continue_()

        page.route("**/api/auth/demo-login", cold_start_once)
        page.goto(urljoin(base_url, "login"))
        expect(page.get_by_role("heading", name="Driftt")).to_be_visible()
        page.get_by_role("button", name="One-Click Demo Login").click()
        expect(page.get_by_text("Waiting for the sign-in server.", exact=False)).to_be_visible()
        expect(page.get_by_role("heading", name=re.compile(r"^\d+ meaningful changes?$"))).to_be_visible()
        assert demo_attempts == 2

        page.goto(urljoin(base_url, "watchlist"))
        expect(page.get_by_role("heading", name="Portfolio performance")).to_be_visible()
        expect(page.get_by_role("img", name="Daily unrealized profit and loss chart")).to_be_visible()
        totals = page.get_by_role("group", name="Portfolio totals")
        holding = page.get_by_role("combobox", name="Holding")
        holding_details = page.get_by_role("group", name="Selected holding")
        expect(holding.get_by_role("option")).to_have_count(6)
        expect(totals).to_contain_text("₹1,00,000.00")
        holding.select_option("IRCTC.NS")
        expect(holding_details).to_contain_text("₹12,000.00")
        holding.select_option("RELIANCE.NS")
        expect(holding_details).to_contain_text("₹14,000.00")
        expect(totals).to_contain_text("₹1,00,000.00")
        page.reload()
        expect(page.get_by_text("Illustrative demo with sample prices and investments.", exact=True)).to_be_visible()

        page.goto(urljoin(base_url, "replay"))
        expect(page.get_by_role("heading", name="Market Timeline Replay")).to_be_visible()
        browser.close()


if __name__ == "__main__":
    main()
