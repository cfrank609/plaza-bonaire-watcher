import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from playwright.sync_api import sync_playwright

RESORT_URL = "https://www.plazaresortbonaire.com/en"
CHECK_IN = "2026-12-26"
CHECK_OUT = "2027-01-01"
ADULTS = 4

# Send daily heartbeat email during this UTC hour (13 UTC = 8:00 AM EST)
HEARTBEAT_UTC_HOUR = 13


def send_email(subject: str, body: str):
    gmail_user = os.environ.get("GMAIL_USER")
    gmail_pass = os.environ.get("GMAIL_APP_PASSWORD")
    recipient = os.environ.get("ALERT_EMAIL")

    if not all([gmail_user, gmail_pass, recipient]):
        print("Missing one or more email secrets (GMAIL_USER, GMAIL_APP_PASSWORD, ALERT_EMAIL); skipping email.")
        return

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = gmail_user
    msg["To"] = recipient
    msg.set_content(body)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(gmail_user, gmail_pass)
        smtp.send_message(msg)
    print(f"Email sent: {subject}")


def send_sms(message_text: str):
    sid = os.environ.get("TWILIO_ACCOUNT_SID")
    token = os.environ.get("TWILIO_AUTH_TOKEN")
    from_num = os.environ.get("TWILIO_FROM_NUMBER")
    to_num = os.environ.get("ALERT_PHONE")

    if not all([sid, token, from_num, to_num]):
        print("Twilio secrets not configured; skipping SMS.")
        return

    from twilio.rest import Client
    client = Client(sid, token)
    client.messages.create(body=message_text, from_=from_num, to=to_num)
    print("SMS alert sent.")


def check_availability():
    now_utc = datetime.now(timezone.utc)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
        page = context.new_page()

        print(f"[{now_utc.isoformat()}] Opening {RESORT_URL}...")
        page.goto(RESORT_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)

        # 1. Dismiss cookie consent overlay if present
        for btn_text in ["Accept all", "Accept", "Agree", "Allow all", "OK"]:
            try:
                btn = page.get_by_role("button", name=btn_text, exact=False).first
                if btn.is_visible(timeout=1500):
                    btn.click()
                    page.wait_for_timeout(1500)
                    break
            except Exception:
                pass

        # 2. Click the primary Book / Check Availability trigger on the homepage
        clicked_booking = False
        for trigger_text in ["Book now", "Check availability", "Show availability", "Book", "Search"]:
            try:
                el = page.get_by_text(trigger_text, exact=False).first
                if el.is_visible(timeout=2000):
                    el.click()
                    clicked_booking = True
                    page.wait_for_timeout(4000)
                    break
            except Exception:
                pass

        if not clicked_booking:
            print("No booking trigger clicked on homepage; capturing homepage state.")

        # 3. Try filling date/guest parameters if the booking engine opened
        try:
            url_with_params = page.url
            if "?" not in url_with_params and ("book" in url_with_params.lower() or "valk" in url_with_params.lower()):
                page.goto(
                    f"{url_with_params}?arrival={CHECK_IN}&departure={CHECK_OUT}&adults={ADULTS}",
                    wait_until="domcontentloaded",
                    timeout=60000,
                )
                page.wait_for_timeout(4000)
        except Exception as e:
            print(f"Parameter navigation skipped: {e}")

        body_text = page.inner_text("body").lower()
        final_url = page.url if "404" not in body_text else RESORT_URL

        # Save screenshot artifact BEFORE closing browser so it always exists even if checks fail
        page.screenshot(path="last_check.png", full_page=True)
        browser.close()

        unavailable_phrases = [
            "no rooms available",
            "no availability",
            "sold out",
            "not available for the selected dates",
            "geen kamers beschikbaar",
            "page not found",
        ]

        available_phrases = [
            "book this room",
            "select room",
            "per night",
            "total price",
            "junior suite",
            "grand suite",
            "penthouse",
            "lagoon view",
            "ocean view",
        ]

        is_sold_out = any(phrase in body_text for phrase in unavailable_phrases)
        has_room_cards = any(phrase in body_text for phrase in available_phrases)

        if has_room_cards and not is_sold_out:
            email_body = (
                f"ROOM FOUND at Van der Valk Plaza Resort Bonaire!\n\n"
                f"Dates: {CHECK_IN} to {CHECK_OUT}\n"
                f"Guests: {ADULTS} adults\n\n"
                f"Book directly here:\n{final_url}\n"
            )
            sms_body = (
                f"Plaza Resort Bonaire room open ({CHECK_IN} to {CHECK_OUT}, {ADULTS} guests)! "
                f"Book now: {final_url}"
            )
            print(email_body)
            send_email("Plaza Resort Bonaire Availability Found (Dec 26 - Jan 1)!", email_body)
            send_sms(sms_body)
        else:
            print(f"No availability detected on this run. Landed on: {final_url}")
            if now_utc.hour == HEARTBEAT_UTC_HOUR:
                status_body = (
                    f"Daily Monitor Status: Active\n"
                    f"Checked at: {now_utc.strftime('%Y-%m-%d %H:%M UTC')}\n"
                    f"Dates: {CHECK_IN} to {CHECK_OUT} ({ADULTS} adults)\n"
                    f"Result: Still sold out / no open rooms detected.\n"
                    f"Resort link: {final_url}\n\n"
                    f"Hourly checks will continue automatically."
                )
                send_email("Daily Status: Plaza Resort Bonaire Monitor Active (Sold Out)", status_body)


if __name__ == "__main__":
    check_availability()
