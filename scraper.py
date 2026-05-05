"""
GTTR scraper — India ICEGATE Gold Tariff Rate (Basic Customs Duty)
Source: https://www.icegate.gov.in/Webappl/

Navigation flow:
  1. Solve image captcha (pytesseract OCR, auto-retries on failure)
  2. Navigate to duty detail page for CTH 71081210 (gold bars — carries the live BCD rate)
  3. Call DueFee1?cth_val=71081210&cntrycd= with session cookies via requests
  4. Parse {"bcd_rate": N} from JSON response

Note: CTH 71081200 (parent "Other unwrought forms") returns empty from DueFee1.
      CTH 71081210 (gold bars) returns the same BCD rate and is the correct query target.

Returns: {"date": "YYYY-MM-DD", "bcd_rate": float}
Frequency: Daily (weekdays), check by 9:00 AM EST

Usage:
  from scraper import fetch_duty_rate
  data = fetch_duty_rate()
"""

import io
import os
import re
import sys
import time
import warnings
from datetime import date

import requests

warnings.filterwarnings("ignore", message="Unverified HTTPS request")

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_URL = "https://www.icegate.gov.in/Webappl/"
CTH_QUERY = "71081210"   # sub-item with live BCD rate (parent 71081200 returns empty)

_STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3]});
Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
window.chrome = {runtime: {}};
"""


def _ocr_captcha(img_bytes: bytes) -> str:
    """OCR a captcha image, trying multiple preprocessing strategies."""
    try:
        from PIL import Image
        import pytesseract
    except ImportError:
        return ""

    img = Image.open(io.BytesIO(img_bytes))
    cfg_psm8 = "--psm 8 --oem 3 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    cfg_psm7 = "--psm 7 --oem 3 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"

    candidates = []
    try:
        candidates.append(pytesseract.image_to_string(img, config=cfg_psm8).strip())
    except Exception:
        pass
    try:
        gray = img.convert("L")
        w, h = gray.size
        big = gray.resize((w * 3, h * 3), Image.LANCZOS)
        thresh = big.point(lambda x: 0 if x < 140 else 255)
        candidates.append(pytesseract.image_to_string(thresh, config=cfg_psm7).strip())
    except Exception:
        pass

    for c in candidates:
        clean = re.sub(r"[^A-Za-z0-9]", "", c)
        if len(clean) == 5:
            return clean
    cleaned = [re.sub(r"[^A-Za-z0-9]", "", c) for c in candidates]
    return max(cleaned, key=len) if cleaned else ""


def _solve_captcha(page, max_attempts: int = 6) -> bool:
    """Submit the captcha page. Returns True when the captcha is no longer shown."""
    for attempt in range(1, max_attempts + 1):
        captcha_input = page.query_selector('input[name="user_captcha"]')
        if not captcha_input:
            return True

        img_el = page.query_selector('img[src="captcha-image.png"]')
        captcha_text = _ocr_captcha(img_el.screenshot()) if img_el else ""
        print(f"[scraper] Captcha attempt {attempt}: OCR = {repr(captcha_text)}")

        if not captcha_text:
            page.reload(wait_until="domcontentloaded")
            time.sleep(2)
            continue

        captcha_input.fill(captcha_text)
        page.click('input[name="submitbutton"]')
        time.sleep(2)

        if not page.query_selector('input[name="user_captcha"]'):
            print(f"[scraper] Captcha solved on attempt {attempt}")
            return True

        print(f"[scraper] Captcha incorrect — refreshing...")
        page.reload(wait_until="domcontentloaded")
        time.sleep(2)

    return False


def _call_duefee1(cookies: dict, cth: str) -> dict | None:
    """
    Call DueFee1 endpoint with session cookies and return parsed JSON,
    or None on failure / empty response.
    """
    session = requests.Session()
    session.cookies.update(cookies)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Referer": (
            f"https://www.icegate.gov.in/Webappl/"
            f"cdc_duty_details.jsp?cth_duty_nw={cth}&cntrycd="
        ),
        "X-Requested-With": "XMLHttpRequest",
    }
    url = f"https://www.icegate.gov.in/Webappl/DueFee1?cth_val={cth}&cntrycd="
    try:
        r = session.get(url, headers=headers, verify=False, timeout=15)
        print(f"[scraper] DueFee1 cth={cth}: status={r.status_code} bytes={len(r.text)}")
        if not r.text.strip():
            return None
        return r.json()
    except Exception as e:
        print(f"[scraper] DueFee1 request error: {e}")
        return None


def fetch_duty_rate(downloads_dir: str = "downloads") -> dict:
    """
    Navigate ICEGATE, solve captcha, then fetch today's Basic Customs Duty rate.

    Returns:
        {"date": "YYYY-MM-DD", "bcd_rate": float}
        or {} if extraction failed.
    """
    from playwright.sync_api import sync_playwright

    os.makedirs(downloads_dir, exist_ok=True)
    today = date.today().strftime("%Y-%m-%d")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="chrome",
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
            locale="en-US",
            ignore_https_errors=True,
        )
        context.add_init_script(_STEALTH_JS)
        page = context.new_page()

        # ── Step 1: Load home page ───────────────────────────────────────────
        print(f"[scraper] Loading {BASE_URL}...")
        try:
            page.goto(BASE_URL, wait_until="domcontentloaded", timeout=60_000)
        except Exception as e:
            print(f"[scraper] Page load warning: {e}")
        time.sleep(2)

        # ── Step 2: Solve captcha ────────────────────────────────────────────
        if page.query_selector('input[name="user_captcha"]'):
            print("[scraper] Captcha detected — solving...")
            if not _solve_captcha(page):
                page.screenshot(path=os.path.join(downloads_dir, "debug_captcha_fail.png"))
                print("[scraper] ERROR: Could not solve captcha")
                browser.close()
                return {}
        else:
            print("[scraper] No captcha — proceeding directly")

        time.sleep(2)

        # ── Step 3: Navigate to duty detail page to warm the session ─────────
        duty_url = (
            f"https://www.icegate.gov.in/Webappl/"
            f"cdc_duty_details.jsp?cth_duty_nw={CTH_QUERY}&cntrycd="
        )
        print(f"[scraper] Loading duty detail page for {CTH_QUERY}...")
        try:
            page.goto(duty_url, wait_until="domcontentloaded", timeout=30_000)
        except Exception as e:
            print(f"[scraper] Duty page load warning: {e}")
        time.sleep(3)

        # ── Step 4: Extract session cookies ──────────────────────────────────
        cookies = {c["name"]: c["value"] for c in context.cookies()}
        print(f"[scraper] Session cookies: {list(cookies.keys())}")
        browser.close()

    # ── Step 5: Call DueFee1 via requests with session cookies ───────────────
    print(f"[scraper] Calling DueFee1 for CTH {CTH_QUERY}...")
    data = _call_duefee1(cookies, CTH_QUERY)

    if data is None:
        print(f"[scraper] ERROR: DueFee1 returned no data for {CTH_QUERY}")
        return {}

    bcd_rate = data.get("bcd_rate")
    if bcd_rate is None:
        print(f"[scraper] ERROR: bcd_rate key missing from response: {data}")
        return {}

    bcd_rate = float(bcd_rate)
    print(f"[scraper] BCD rate: {bcd_rate}%")
    return {"date": today, "bcd_rate": bcd_rate}


if __name__ == "__main__":
    result = fetch_duty_rate()
    print("Result:", result)
