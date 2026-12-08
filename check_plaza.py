import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from playwright.sync_api import sync_playwright

RESORT_URL = "https://www.plazaresortbonaire.com/en"
CHECK_IN = "2026-12-26"
CHECK_OUT = "2027-01-01"
ADULTS = 4

# Direct pre-filled booking search URL for Dec 26, 2026 - Jan 1, 2027 (4 adults)
BOOKING_DEEP_LINK = (
    f"https://www.plazaresortbonaire.com/en/rooms-suites"
    f"?arrival={CHECK_IN}&departure={CHECK_OUT}&adults={ADULTS}"
)

# Send daily heartbeat email during this UTC hour (13 UTC = 8:00 AM EST)
HEARTBEAT_UTC_HOUR = 13


def send_email(subject: str, body: str):
    gmail_user = os.environ["GMAIL_USER"]
    gmail_pass = os.environ["GMAIL_APP_PASSWORD"]
    recipient = os.environ["ALERT_EMAIL"]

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
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        print(f"[{now_utc.isoformat()}] Opening {RESORT_URL}...")
        page.goto(RESORT_URL, wait_until="networkidle", timeout=60000)

        # Dismiss cookie banner if present
        for btn_text in ["Accept", "Agree", "Accept all", "OK"]:
            try:
                page.get_by_role("button", name=btn_text, exact=False).first.click(timeout=2000)
                break
            except Exception:
                pass

        # Click 'Show availability' widget on Van der Valk Plaza Resort Bonaire
        try:
            page.get_by_text("Show availability", exact=False).first.click(timeout=5000)
            page.wait_for_timeout(4000)
        except Exception:
            print("Could not click initial availability button directly; navigating to booking link.")

        # Navigate directly to booking search parameters if form interaction doesn't redirect
        if "booking" not in page.url and "reserve" not in page.url:
            page.goto(BOOKING_DEEP_LINK, wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(5000)

        body_text = page.inner_text("body").lower()
        direct_booking_url = page.url if ("booking" in page.url or "reserve" in page.url) else BOOKING_DEEP_LINK

        unavailable_phrases = [
            "no rooms available",
            "no availability",
            "sold out",
            "not available for the selected dates",
            "geen kamers beschikbaar",
        ]

        available_phrases = [
            "book this room",
            "select room",
            "per night",
            "total price",
            "junior suite",
            "grand suite",
            "penthouse",
        ]

        is_sold_out = any(phrase in body_text for phrase in unavailable_phrases)
        has_room_cards = any(phrase in body_text for phrase in available_phrases)

        # Save a screenshot artifact so you can inspect what the script saw
        page.screenshot(path="last_check.png", full_page=True)
        browser.close()

        if has_room_cards and not is_sold_out:
            email_body = (
                f"ROOM FOUND at Van der Valk Plaza Resort Bonaire!\n\n"
                f"Dates: {CHECK_IN} to {CHECK_OUT}\n"
                f"Guests: {ADULTS} adults\n\n"
                f"Book directly here:\n{direct_booking_url}\n"
            )
            sms_body = (
                f"Plaza Resort Bonaire room open ({CHECK_IN} to {CHECK_OUT}, {ADULTS} guests)! "
                f"Book now: {direct_booking_url}"
            )
            print(email_body)
            send_email("Plaza Resort Bonaire Availability Found (Dec 26 - Jan 1)!", email_body)
            send_sms(sms_body)
        else:
            print("No availability detected on this run.")
            if now_utc.hour == HEARTBEAT_UTC_HOUR:
                status_body = (
                    f"Daily Monitor Status: Active\n"
                    f"Checked at: {now_utc.strftime('%Y-%m-%d %H:%M UTC')}\n"
                    f"Dates: {CHECK_IN} to {CHECK_OUT} ({ADULTS} adults)\n"
                    f"Result: Still sold out / no open rooms detected.\n"
                    f"Booking page link: {direct_booking_url}\n\n"
                    f"Hourly checks will continue automatically."
                )
                send_email("Daily Status: Plaza Resort Bonaire Monitor Active (Sold Out)", status_body)


if __name__ == "__main__":
    check_availability()
