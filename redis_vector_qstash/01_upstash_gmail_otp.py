#!/usr/bin/env python3
"""
Modul 01: Pembaca Kod OTP 6-Digit Upstash daripada Gmail (Enjin imap_tools)
- Mengabaikan semua emel sebelum masa klik pendaftaran/log masuk (min_timestamp).
- Memaparkan semua log masa dalam zon waktu Malaysia (MYT / UTC+8).
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

from imap_tools import MailBox

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

cfg = importlib.import_module("00_upstash_config")

IMAP_HOST = "imap.gmail.com"
GMAIL_USER = cfg.GMAIL_USER
GMAIL_APP_PASS = cfg.GMAIL_APP_PASS.replace(" ", "").strip() if cfg.GMAIL_APP_PASS else ""
MYT = timezone(timedelta(hours=8))


def fmt_myt(ts: float, full: bool = True) -> str:
    dt = datetime.fromtimestamp(ts, tz=MYT)
    return dt.strftime("%Y-%m-%d %H:%M:%S MYT") if full else dt.strftime("%H:%M:%S MYT")


def get_msg_timestamp(msg) -> float:
    """Mengekstrak waktu penerimaan emel dan menukarkannya kepada Unix timestamp (saat)."""
    if not getattr(msg, "date", None):
        return 0.0
    dt = msg.date
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def is_target_recipient(target_email: str, msg) -> bool:
    """Memastikan emel diterima padan dengan alias aktif (+neocities001, dsb.)."""
    target = target_email.strip().lower()

    if getattr(msg, "to", None):
        for addr in msg.to:
            if target in str(addr).strip().lower():
                return True

    headers = getattr(msg, "headers", None) or {}
    for h in ("to", "delivered-to", "x-forwarded-to", "envelope-to"):
        val = headers.get(h)
        if val:
            val_str = " ".join(str(v) for v in val).lower() if isinstance(val, (list, tuple)) else str(val).lower()
            if target in val_str:
                return True

    all_body = f"{getattr(msg, 'text', '') or ''} {getattr(msg, 'html', '') or ''}".lower()
    return target in all_body


def extract_upstash_6digit_code(subject: str, content: str) -> Optional[str]:
    """Mengekstrak kod 6-digit pengesahan Upstash daripada subjek atau kandungan emel."""
    clean_text = re.sub(r"<[^>]+>", " ", content or "")
    clean_text = clean_text.replace("&nbsp;", " ").replace("&#160;", " ")
    clean_text = re.sub(r"\s+", " ", clean_text).strip()

    m_sub = re.search(r"\b(\d{6})\s+is\s+your\s+verification\s+code\b", subject or "", re.IGNORECASE)
    if m_sub:
        return m_sub.group(1)

    patterns = [
        r"verification\s+code\s+for\s+Upstash[^0-9]{0,60}\b(\d{6})\b",
        r"Verification\s+code[^0-9]{0,80}\b(\d{6})\b",
        r"\b(\d{6})\s+is\s+your\s+verification\s+code\b",
    ]
    for pat in patterns:
        m = re.search(pat, clean_text, re.IGNORECASE)
        if m:
            return m.group(1)

    if "upstash" in (subject or "").lower() or "verification code" in (subject or "").lower():
        m_any = re.search(r"\b(\d{6})\b", subject or "")
        if m_any:
            return m_any.group(1)

    return None


def verify_imap_connection() -> bool:
    """Mengesahkan sambungan IMAP Gmail menggunakan kredensial dalam key_output/email.env."""
    if not GMAIL_USER or not GMAIL_APP_PASS:
        raise ValueError("GMAIL_USER atau GMAIL_APP_PASS tiada dalam key_output/email.env")
    with MailBox(IMAP_HOST).login(GMAIL_USER, GMAIL_APP_PASS, initial_folder="INBOX") as mailbox:
        _ = list(mailbox.fetch(limit=1, reverse=True))
    return True


def wait_for_upstash_otp(
    target_email: str,
    min_timestamp_utc: Optional[float] = None,
    timeout_seconds: int = 300,
    poll_interval: int = 10,
) -> str:
    """
    Memantau emel terbaharu dalam INBOX Gmail selepas masa klik pendaftaran (MYT),
    mengabaikan semua emel lama sebelum masa tersebut.
    """
    if not GMAIL_USER or not GMAIL_APP_PASS:
        raise ValueError("GMAIL_USER atau GMAIL_APP_PASS kosong dalam key_output/email.env")

    click_ts = min_timestamp_utc if min_timestamp_utc is not None else time.time()
    # Masa penampan 6 saat ke belakang semasa semakan emel kod 2FA
    cutoff_ts = click_ts - 6.0
    click_myt = fmt_myt(click_ts, full=True)
    cutoff_myt = fmt_myt(cutoff_ts, full=True)

    print(f"\n[*] [GMAIL OTP] Menunggu kod 6-digit baharu untuk: {target_email}")
    print(f"[*] [GMAIL OTP] Masa Klik Butang : {click_myt}")
    print(f"[*] [GMAIL OTP] Had Penampan (-6s): {cutoff_myt} (abaikan emel lama sebelum waktu ini)")
    print("[⏳] Menunggu 5 saat penampan sebelum semakan IMAP pertama...")
    time.sleep(5.0)

    deadline = time.time() + timeout_seconds
    attempt = 1
    max_attempts = max(1, timeout_seconds // poll_interval)

    while time.time() < deadline:
        now_myt = fmt_myt(time.time(), full=False)
        elapsed = int(timeout_seconds - (deadline - time.time()))
        print(f"[⏳] [{now_myt}] Pusingan [{attempt}/{max_attempts}] ({elapsed}s/{timeout_seconds}s) - Menyemak emel baharu...")

        try:
            with MailBox(IMAP_HOST).login(GMAIL_USER, GMAIL_APP_PASS, initial_folder="INBOX") as mailbox:
                recent_messages = list(mailbox.fetch(limit=10, reverse=True))

                for msg in recent_messages:
                    msg_ts = get_msg_timestamp(msg)
                    # Abaikan terus emel yang tiba sebelum waktu klik pendaftaran
                    if not msg_ts or msg_ts < cutoff_ts:
                        continue

                    if not is_target_recipient(target_email, msg):
                        continue

                    subj = str(getattr(msg, "subject", "") or "")
                    sender = str(getattr(msg, "from_", "") or "").lower()
                    full_content = f"{getattr(msg, 'text', '') or ''} {getattr(msg, 'html', '') or ''}"

                    if "upstash" in sender or "upstash" in subj.lower() or "verification code" in subj.lower() or "upstash" in full_content.lower():
                        otp_code = extract_upstash_6digit_code(subj, full_content)
                        if otp_code:
                            msg_myt = fmt_myt(msg_ts, full=True)
                            print(f"   [🔍] Emel OTP SAH diterima pada {msg_myt} (Subjek: '{subj}')")
                            print(f"[✓] [GMAIL OTP] Kod pengesahan SEGAR diekstrak: {otp_code}")
                            return otp_code
        except Exception as exc:
            print(f"[!] Ralat semakan IMAP pusingan #{attempt} (cuba semula dalam {poll_interval}s): {exc}")

        attempt += 1
        time.sleep(poll_interval)

    raise TimeoutError(f"Kod OTP 6-digit Upstash tidak diterima untuk {target_email} dalam {timeout_seconds}s selepas {cutoff_myt}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upstash Gmail 6-Digit OTP Reader (MYT Strict Cutoff)")
    parser.add_argument("--dry-run", action="store_true", help="Uji penghurai OTP & sambungan IMAP Gmail.")
    parser.add_argument("--check-imap", action="store_true", help="Log masuk sebenar ke IMAP Gmail.")
    args = parser.parse_args()

    if args.dry_run:
        sample_code = extract_upstash_6digit_code(
            "611716 is your verification code",
            "Verification code Enter the following verification code for Upstash when prompted: 611716",
        )
        imap_ok = verify_imap_connection() if args.check_imap else None
        print(json.dumps({
            "ok": True,
            "module": "01_upstash_gmail_otp",
            "timezone": "MYT (UTC+8)",
            "current_time_myt": fmt_myt(time.time(), full=True),
            "parser_test_code": sample_code,
            "imap_login_verified": imap_ok,
        }, indent=2, ensure_ascii=False))
