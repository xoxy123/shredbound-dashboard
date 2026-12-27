"""Offline Sales and Goals UI checks. Run npm run build and python3 -B -m unittest helper.test_sales_ui.

Exercise the generated Pages assets in an isolated Chrome context. All requests,
including Stripe, are served from disk or synthetic fixtures. No production login.
"""

from datetime import datetime, timezone
import json
from pathlib import Path
import unittest
from urllib.parse import unquote, urlsplit

from playwright.sync_api import expect, sync_playwright


SITE = Path(__file__).resolve().parents[1] / "dist/pages"
PAGES = "https://xoxy123.github.io/shredbound-dashboard/"
NOW = datetime(2026, 6, 17, 14, 0, tzinfo=timezone.utc)
TEST_ADMIN = "test-only-admin"
FARM = "https://shredbound-dashboard.gabriel-erikss137086.chatgpt.site/farm/"


def payment(day, amount, status="paid"):
    # Amounts are in öre. All fixtures settle in SEK.
    return {"created": f"2026-{day}T09:15:00Z", "status": status, "amount": amount * 100,
            "settled": amount * 100, "currency": "SEK", "settleCurrency": "SEK"}


class SalesUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(channel="chrome", headless=True, chromium_sandbox=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context(service_workers="block", timezone_id="UTC", locale="sv-SE")
        self.addCleanup(self.context.close)
        self.context.route("**/*", self.route)
        self.errors = []
        self.calls = []
        # June starts on Monday. Today, this week and this month have each
        # earned twice the same period's previous total. A failed sale adds 0.
        self.payments = [payment("06-17", 300), payment("06-16", 150), payment("06-15", 150),
                         payment("06-08", 300), payment("06-01", 300), payment("05-12", 600),
                         payment("06-17", 5000, "failed")]
        self.page = self.context.new_page()
        self.page.clock.set_fixed_time(NOW)
        self.page.set_default_timeout(6000)
        self.page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        self.find = self.page.locator
        self.page.goto(PAGES + "#sales", wait_until="networkidle")
        expect(self.find("nav a[href='#sales']")).to_have_attribute("aria-current", "page")

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def route(self, route):
        req = route.request
        url = urlsplit(req.url)
        if req.method == "GET":
            if req.url.startswith(PAGES):
                file = SITE / (url.path.removeprefix("/shredbound-dashboard/") or "index.html")
                if file.parent == SITE and file.suffix in {".js", ".css", ".html", ".svg"} and file.is_file():
                    return route.fulfill(path=file)
            if req.url.startswith(FARM+"?company=shredbound"):
                self.assertNotIn("referer", req.headers)
                self.calls.append(("frame", "load"))
                return route.fulfill(content_type="text/html", body="""<textarea></textarea><output></output>
                    <script>addEventListener('message',e=>{
                      if(e.data.type==='farm-metrics')document.querySelector('output').textContent=JSON.stringify(e.data.data)
                    })</script>""")
            if url.path == "/api/records":
                return route.fulfill(json={"records": []})
            if url.hostname == "fonts.googleapis.com":
                return route.fulfill(content_type="text/css", body="")
        if req.method == "POST" and url.path.startswith("/functions/v1/"):
            name = url.path.split("/")[-1]
            action = req.post_data_json["action"]
            self.calls.append((name, action))
            admin = action.startswith("admin.")
            if req.headers.get("x-admin-secret") != (TEST_ADMIN if admin else None):
                return route.fulfill(status=401, json={"error": "unauthorized"})
            if (name,action)==("funnel","public.social"):
                return route.fulfill(json={"instagram":{"followers":340,"takenAt":"2026-06-17T13:00:00Z",
                                      "daily":[{"day":"2026-06-10","followers":300}]}})
            if name == "stripe-stats" and action in {"public.stats", "admin.stats", "admin.refresh"}:
                paid = [p for p in self.payments if p["status"] == "paid"]
                response = {"connected": True, "totals": {"sales": len(paid)}, "updatedAt": NOW.isoformat()}
                if admin:
                    response["payments"] = self.payments
                    response["totals"]["gross"] = {"SEK": sum(p["amount"] for p in paid)}
                return route.fulfill(json=response)
            if (name, action) in {("access", "admin.stats"), ("site-visits", "public.stats"),
                                  ("store-stats", "public.stats"), ("store-stats", "admin.stats"),
                                  ("store-orders", "admin.mailstatus")}:
                return route.fulfill(json={"connected": True, "sent": 0, "held": False})
        self.errors.append(f"Unexpected request blocked: {req.method} {url.path}")
        return route.abort()

    def test_farm(self):
        self.unlock()
        self.find("nav a[href='#farm']").click()
        frame = self.find("iframe.farm-frame")
        expect(frame).to_be_visible()
        expect(frame).to_have_attribute("referrerpolicy", "no-referrer")
        expect(self.find("#main a[target=_blank]")).to_have_count(0)
        href = frame.get_attribute("src")
        self.assertTrue(href.startswith(FARM+"?company=shredbound"))
        self.assertNotIn(TEST_ADMIN,href)
        chat = self.page.frame_locator("iframe.farm-frame")
        if urlsplit(href).fragment:
            data = json.loads(unquote(urlsplit(href).fragment.removeprefix("metrics=")))
        else:
            expect(chat.locator("output")).to_contain_text("340")
            data = json.loads(chat.locator("output").text_content())
        self.assertEqual(data["company"],"shredbound")
        self.assertNotIn("payments",data)
        self.assertEqual(data["sales"]["revenue"],600)
        self.assertEqual(data["sales"]["previousRevenue"],300)
        self.assertEqual(data["social"][0]["previous"],300)

        # Updated dashboard totals go only to the live frame. Preserve the draft.
        chat.locator("textarea").fill("utkast")
        self.payments.append(payment("06-17",25))
        self.find("#refresh").click()
        expect(chat.locator("output")).to_contain_text('"revenue":625')
        self.assertNotIn(TEST_ADMIN,chat.locator("output").text_content())
        expect(chat.locator("textarea")).to_have_value("utkast")
        self.assertEqual(self.calls.count(("frame","load")), 1)
        self.page.set_viewport_size({"width":390,"height":844})
        self.assertLessEqual(frame.bounding_box()["width"],390)
        self.find("nav a[href='#sales']").click()
        expect(frame).to_have_count(0)

    def unlock(self):
        self.find("#admin-secret").fill(TEST_ADMIN)
        self.find("#admin-form button[type=submit]").click()
        expect(self.find("[data-admin-forget]")).to_be_visible()
        expect(self.find("#main .loading")).to_have_count(0)
        expect(self.find(".sales-trend")).to_be_visible()
        expect(self.find(".sales-targets")).to_be_visible()
        self.assertIn(("stripe-stats", "admin.stats"), self.calls)

    def goal(self, mode, amount):
        form = self.find("#sales-goal-form")
        form.locator("select[name=mode]").select_option(mode)
        form.locator("input[name=amount]").fill(str(amount))
        form.get_by_role("button", name="Spara mål").click()

    def check_goal(self, mode, amount, pct):
        expect(self.find("#sales-goal-form select[name=mode]")).to_have_value(mode)
        expect(self.find("#sales-goal-form input[name=amount]")).to_have_value(str(amount))
        label = "Veckomål" if mode == "week" else "Månadsmål"
        progress = self.find(".target-progress").filter(has_text=label)
        expect(progress.locator(".target-percent")).to_have_text(f"{pct} %")

    def test_locked_sales_and_goals(self):
        self.assertIn(("stripe-stats", "public.stats"), self.calls)
        for tab in ("sales", "goals"):
            self.find(f"nav a[href='#{tab}']").click()
            expect(self.find("#admin-secret")).to_be_visible()
            expect(self.find(".sales-trend, .sales-targets, [data-sales-range], #sales-goal-form")).to_have_count(0)
        self.assertFalse(any(action.startswith("admin.") for _, action in self.calls))

    def test_comparison_and_ranges(self):
        self.unlock()
        trend = self.find(".sales-trend")
        for period, amount, prior, count in (("day", "300", "150", "±0 %"),
                                            ("week", "600", "300", "+200 %"),
                                            ("month", "1 200", "600", "+400 %")):
            chip = self.find(f"[data-sales-range={period}]")
            chip.click()
            expect(chip).to_have_attribute("aria-pressed", "true")
            expect(trend.locator(".sales-delta b")).to_have_text("+100 %")
            expect(trend.locator(".sales-delta small")).to_contain_text(count)
            for kind, value in (("before", prior), ("now", amount)):
                figure = trend.locator(".sales-pyramid." + kind)
                expect(figure.locator("strong")).to_have_text(f"{value} kr")
                expect(figure.locator("svg")).to_be_visible()
                expect(figure.locator("svg polygon").first).to_be_visible()
        self.page.reload(wait_until="networkidle")
        expect(self.find("[data-sales-range=month]")).to_have_attribute("aria-pressed", "true")
        self.find("[data-admin-forget]").click()
        expect(self.find("#admin-form")).to_be_visible()
        expect(self.find(".sales-trend, .sales-targets")).to_have_count(0)

    def test_goal_sharing_reset_and_new_sales(self):
        self.unlock()
        form = self.find("#sales-goal-form")
        default = (form.locator("[name=mode]").input_value(), form.locator("[name=amount]").input_value())
        self.goal("week", 1200)
        self.check_goal("week", 1200, 50)
        self.find("nav a[href='#goals']").click()
        self.check_goal("week", 1200, 50)
        self.goal("month", 3000)
        self.check_goal("month", 3000, 40)
        self.page.reload(wait_until="networkidle")
        self.check_goal("month", 3000, 40)
        self.find("nav a[href='#sales']").click()
        self.check_goal("month", 3000, 40)
        self.payments.append(payment("06-17", 300))
        self.find("[data-sales-refresh]").click()
        self.check_goal("month", 3000, 50)
        self.assertIn(("stripe-stats", "admin.refresh"), self.calls)
        self.find("[data-goal-reset]").click()
        self.page.reload(wait_until="networkidle")
        expect(form.locator("[name=mode]")).to_have_value(default[0])
        expect(form.locator("[name=amount]")).to_have_value(default[1])

    def test_invalid_goal_and_missing_sales_data(self):
        self.payments[0]["settled"] = None
        self.unlock()
        expect(self.find(".sales-delta b")).to_have_text("—")
        expect(self.find(".sales-trend .sales-note")).to_contain_text("ofullständigt")
        self.goal("week", 0)
        self.assertFalse(self.find("#sales-goal-form").evaluate("form => form.checkValidity()"))
        self.page.reload(wait_until="networkidle")
        expect(self.find(".sales-targets .panel-header")).to_contain_text("Standardmål")
        expect(self.find(".target-percent")).to_have_text(["—", "—"])

    def test_phone_monthly_breakdown(self):
        self.page.set_viewport_size({"width": 375, "height": 812})
        self.unlock()
        self.find("[data-sales-range=month]").click()
        self.goal("month", 3000)
        self.check_goal("month", 3000, 40)
        split = self.find("details.week-split")
        if split.get_attribute("open") is None:
            split.locator("summary").click()
        rows = split.locator("[data-week-goal]")
        expect(rows).to_have_count(5)
        expect(rows.last).to_be_visible()
        expect(rows.locator("strong")).to_have_text(["700 kr"] * 4 + ["200 kr"])
        expect(split.locator("[aria-current=date]")).to_contain_text("85,7 %")
        for selector in (".sales-trend", ".sales-targets", "details.week-split"):
            el = self.find(selector)
            expect(el).to_be_visible()
            self.assertTrue(el.evaluate("""node => {
                const box = node.getBoundingClientRect();
                return box.left >= 0 && box.right <= innerWidth + 1 && node.scrollWidth <= node.clientWidth + 1;
            }"""), f"Horizontal overflow in {selector}")


if __name__ == "__main__":
    unittest.main()
