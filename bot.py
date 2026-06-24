"""
Greenball360 Telegram Alert Bot - Multi-User Version
Sends alerts to ALL users who have started the bot.
"""

import time
import json
import hashlib
import logging
import os
import sys
import threading
import requests
from playwright.sync_api import sync_playwright

# ── Config ──────────────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "8844327544:AAE8vDlhQUnzYJ0HbMY4ZT79Cjcsof99ckA")
GREENBALL_EMAIL    = os.environ.get("GREENBALL_EMAIL",    "echesifx@gmail.com")
GREENBALL_PASSWORD = os.environ.get("GREENBALL_PASSWORD", "Kenrock13")

CHECK_INTERVAL_SECONDS = 10
RELOGIN_EVERY          = 30

# ── Files ────────────────────────────────────────────────────────────────────
SEEN_FIXTURES_FILE = "seen_fixtures.json"
USERS_FILE         = "users.json"   # ← stores every chat_id that pressed /start

# ── Logging ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(
            stream=open(sys.stdout.fileno(), mode="w", encoding="utf-8", closefd=False)
        ),
        logging.FileHandler("bot.log", encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)


# ════════════════════════════════════════════════════════════════════════════
#  USER STORAGE  –  load / save the list of subscribed chat IDs
# ════════════════════════════════════════════════════════════════════════════

def load_users() -> set:
    if os.path.exists(USERS_FILE):
        with open(USERS_FILE) as f:
            return set(json.load(f))
    return set()

def save_users(users: set):
    with open(USERS_FILE, "w") as f:
        json.dump(list(users), f)


# ════════════════════════════════════════════════════════════════════════════
#  TELEGRAM HELPERS
# ════════════════════════════════════════════════════════════════════════════

def send_telegram(chat_id: str, message: str) -> bool:
    """Send a message to ONE specific chat_id."""
    url     = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id":                  chat_id,
        "text":                     message,
        "parse_mode":               "HTML",
        "disable_web_page_preview": True,
    }
    try:
        r = requests.post(url, json=payload, timeout=10)
        r.raise_for_status()
        log.info(f"Alert sent to {chat_id}.")
        return True
    except Exception as e:
        log.error(f"Telegram send to {chat_id} failed: {e}")
        return False


def broadcast(message: str, users: set):
    """Send the same message to ALL subscribed users."""
    if not users:
        log.warning("No users to broadcast to yet.")
        return
    for chat_id in list(users):
        send_telegram(str(chat_id), message)
        time.sleep(0.3)   # small delay to respect Telegram rate limits


def get_updates(offset: int = 0) -> list:
    """Poll Telegram for new messages (to catch /start commands)."""
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates"
    try:
        r = requests.get(url, params={"offset": offset, "timeout": 5}, timeout=10)
        r.raise_for_status()
        return r.json().get("result", [])
    except Exception as e:
        log.error(f"getUpdates failed: {e}")
        return []


# ════════════════════════════════════════════════════════════════════════════
#  LISTENER THREAD  –  registers new users who press /start
# ════════════════════════════════════════════════════════════════════════════

def listener_thread(users: set):
    """
    Runs in the background. Checks for new Telegram messages every 3 seconds.
    When a user sends /start, their chat_id is added to the users set and saved.
    """
    offset = 0
    log.info("Listener thread started – waiting for /start commands...")
    while True:
        try:
            updates = get_updates(offset)
            for update in updates:
                offset = update["update_id"] + 1
                msg = update.get("message", {})
                text    = msg.get("text", "").strip()
                chat_id = str(msg.get("chat", {}).get("id", ""))
                first_name = msg.get("chat", {}).get("first_name", "there")

                if text == "/start" and chat_id:
                    if chat_id not in users:
                        users.add(chat_id)
                        save_users(users)
                        log.info(f"New user registered: {chat_id} ({first_name})")
                        send_telegram(
                            chat_id,
                            f"👋 Hi {first_name}!\n\n"
                            "You're now subscribed to <b>Greenball360 alerts</b>.\n"
                            "You'll be notified the moment a new game is available to predict! 🎯"
                        )
                    else:
                        send_telegram(
                            chat_id,
                            f"✅ You're already subscribed, {first_name}!\n"
                            "You'll receive alerts for every new game."
                        )

                elif text == "/stop" and chat_id:
                    if chat_id in users:
                        users.discard(chat_id)
                        save_users(users)
                        log.info(f"User unsubscribed: {chat_id}")
                        send_telegram(chat_id, "🔕 You've been unsubscribed. Send /start to re-subscribe.")
                    else:
                        send_telegram(chat_id, "You weren't subscribed. Send /start to subscribe.")

        except Exception as e:
            log.error(f"Listener error: {e}")

        time.sleep(3)


# ════════════════════════════════════════════════════════════════════════════
#  GREENBALL SCRAPING  (unchanged logic, just passes `users` to broadcast)
# ════════════════════════════════════════════════════════════════════════════

def load_seen() -> set:
    if os.path.exists(SEEN_FIXTURES_FILE):
        with open(SEEN_FIXTURES_FILE) as f:
            return set(json.load(f))
    return set()

def save_seen(seen: set):
    with open(SEEN_FIXTURES_FILE, "w") as f:
        json.dump(list(seen), f)

def fixture_id(home: str, away: str) -> str:
    return hashlib.md5(f"{home.strip().lower()}|{away.strip().lower()}".encode()).hexdigest()

def extract_vs(line: str):
    for sep in [" vs ", " Vs ", " VS "]:
        if sep in line:
            parts = line.split(sep, 1)
            home, away = parts[0].strip(), parts[1].strip()
            if (
                1 < len(home) < 50 and 1 < len(away) < 50
                and not any(x in home + away for x in [
                    "http", "Head to", "Analysis", "Special",
                    "Friendl", "International", "2026:", "Top 30"
                ])
            ):
                return home, away
    return None


def login(page) -> bool:
    try:
        log.info("Logging in...")
        page.goto("https://www.greenball360.com/login", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        page.evaluate("document.getElementById('email').value = ''")
        page.evaluate("document.getElementById('password').value = ''")
        page.fill("#email", GREENBALL_EMAIL)
        page.fill("#password", GREENBALL_PASSWORD)
        page.wait_for_timeout(500)
        page.press("#password", "Enter")
        page.wait_for_timeout(5000)
        if "login" in page.url:
            page.click("button[type='submit']")
            page.wait_for_timeout(4000)
        if "login" not in page.url:
            log.info(f"Logged in. URL: {page.url}")
            return True
        else:
            log.error("Login failed!")
            return False
    except Exception as e:
        log.error(f"Login error: {e}")
        return False


def go_to_predict(page) -> bool:
    try:
        predict_url = None
        for link in page.query_selector_all("a"):
            text = (link.inner_text() or "").strip().lower()
            href = link.get_attribute("href") or ""
            if text == "predict" and href:
                predict_url = href
                break
        if predict_url:
            if predict_url.startswith("/"):
                predict_url = f"https://www.greenball360.com{predict_url}"
            page.goto(predict_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(3000)
            log.info(f"On predict page: {page.url}")
            return True
        else:
            log.warning("Predict link not found")
            return False
    except Exception as e:
        log.error(f"Navigate error: {e}")
        return False


def parse_fixtures_from_page(page, tab_name: str) -> list:
    fixtures = []
    try:
        page_text = page.inner_text("body")
        lines = [l.strip() for l in page_text.split("\n") if l.strip()]
        i = 0
        while i < len(lines):
            result = extract_vs(lines[i])
            if result:
                home, away = result
                next_line = lines[i + 1].lower() if i + 1 < len(lines) else ""
                if not any(x in next_line for x in ["match started", "locked", "read-only"]):
                    fixtures.append({"home": home, "away": away, "tab": tab_name})
                    log.info(f"  [{tab_name}] Open: {home} vs {away}")
            i += 1
    except Exception as e:
        log.warning(f"Parse error on {tab_name}: {e}")
    return fixtures


def check_fixtures(page) -> list:
    all_fixtures = []
    try:
        page.reload(wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        if "login" in page.url:
            log.warning("Session expired")
            return None
        all_fixtures.extend(parse_fixtures_from_page(page, "Today"))
        try:
            next_btn = page.query_selector("button:has-text('Next')")
            if next_btn:
                next_btn.click()
                page.wait_for_timeout(2000)
                all_fixtures.extend(parse_fixtures_from_page(page, "Tomorrow"))
                today_btn = page.query_selector("button:has-text('Today')")
                if today_btn:
                    today_btn.click()
                    page.wait_for_timeout(1000)
        except Exception as e:
            log.warning(f"Next button error: {e}")
    except Exception as e:
        log.error(f"Check error: {e}")
        return None

    seen_pairs, unique = set(), []
    for f in all_fixtures:
        pair = f"{f['home'].lower()}|{f['away'].lower()}"
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            unique.append(f)
    return unique


def build_alert(fixture: dict) -> str:
    label = "Tomorrow" if fixture.get("tab") == "Tomorrow" else "Today"
    return (
        f"⚽ <b>NEW Game on Greenball360!</b>\n"
        f"---------------------------\n"
        f"[{label}]\n"
        f"{fixture['home']} vs {fixture['away']}\n\n"
        f"🎯 Predict now:\n"
        f"https://www.greenball360.com/profile/play"
    )


# ════════════════════════════════════════════════════════════════════════════
#  MAIN
# ════════════════════════════════════════════════════════════════════════════

def main():
    log.info("Bot starting (multi-user mode)...")

    # Load previously subscribed users
    users = load_users()
    log.info(f"Loaded {len(users)} existing user(s): {users}")

    # Start the listener thread (registers new /start users in the background)
    t = threading.Thread(target=listener_thread, args=(users,), daemon=True)
    t.start()

    # Announce to all existing subscribers that the bot is live
    broadcast(
        "🤖 <b>Greenball360 Alert Bot is live!</b>\n"
        "Checking every 10 seconds. You'll be notified the instant a new game opens.",
        users,
    )

    seen = load_seen()

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        page = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        ).new_page()

        if not login(page):
            log.error("Could not log in. Exiting.")
            return
        if not go_to_predict(page):
            log.error("Could not reach predict page. Exiting.")
            return

        cycle = 0
        while True:
            cycle += 1
            log.info(f"Cycle {cycle} | Subscribers: {len(users)}")

            if cycle % RELOGIN_EVERY == 0:
                log.info("Refreshing session...")
                login(page)
                go_to_predict(page)

            fixtures = check_fixtures(page)

            if fixtures is None:
                log.info("Re-logging in...")
                login(page)
                go_to_predict(page)
                fixtures = check_fixtures(page) or []

            new_count = 0
            for f in fixtures:
                fid = fixture_id(f["home"], f["away"])
                if fid not in seen:
                    log.info(f"NEW: {f['home']} vs {f['away']} [{f.get('tab', '')}]")
                    # ← Broadcasts to ALL users, not just one
                    broadcast(build_alert(f), users)
                    seen.add(fid)
                    new_count += 1

            if new_count == 0:
                log.info("No new fixtures.")
            else:
                save_seen(seen)

            time.sleep(CHECK_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()