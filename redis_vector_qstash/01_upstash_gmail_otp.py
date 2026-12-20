#!/usr/bin/env python3
"""
Modul 01: Pembaca Kod OTP 6-Digit Upstash daripada Gmail (Enjin imap_tools terbukti dari B2)
Menggunakan MailBox("imap.gmail.com").fetch(limit=15, reverse=True) untuk menangkap
kod 6-digit Upstash tanpa terlepas emel akibat tapisan IMAP SEARCH atau Gmail +alias.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
import time
from datetime import datetime, timezone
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


def get_msg_timestamp(msg) -> float:
    """Mengekstrak waktu penerimaan emel dan menukarkannya kepada Unix timestamp (saat)."""
    if not getattr(msg, "date", None):
        return 0.0
    dt = msg.date
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def is_target_recipient(target_email: str, msg) -> bool:
    """
    Memastikan emel diterima padan dengan alias aktif (+neocities001, dsb.):
    Menyemak msg.to, headers (To, Delivered-To, X-Forwarded-To, Envelope-To), dan isi mesej.
    """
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

    # 1. Padanan utama subjek: "611716 is your verification code"
    m_sub = re.search(r"\b(\d{6})\s+is\s+your\s+verification\s+code\b", subject or "", re.IGNORECASE)
    if m_sub:
        return m_sub.group(1)

    # 2. Padanan pada kandungan mesej Upstash
    patterns = [
        r"verification\s+code\s+for\s+Upstash[^0-9]{0,60}\b(\d{6})\b",
        r"Verification\s+code[^0-9]{0,80}\b(\d{6})\b",
        r"\b(\d{6})\s+is\s+your\s+verification\s+code\b",
    ]
    for pat in patterns:
        m = re.search(pat, clean_text, re.IGNORECASE)
        if m:
            return m.group(1)

    # 3. Sandaran jika subjek menyebut Upstash / verification code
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
    poll_interval: int = 12,
) -> str:
    """
    Memantau 15 emel terkini dalam INBOX Gmail menggunakan imap_tools.MailBox
    sehingga kod OTP 6-digit Upstash untuk target_email ditemui.
    """
    if not GMAIL_USER or not GMAIL_APP_PASS:
        raise ValueError("GMAIL_USER atau GMAIL_APP_PASS kosong dalam key_output/email.env")

    start_time = min_timestamp_utc if min_timestamp_utc is not None else time.time()
    cutoff_ts = start_time - 120.0  # Toleransi 120s untuk perbezaan jam pelayan mel
    cutoff_str = datetime.fromtimestamp(cutoff_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    print(f"\n[*] [GMAIL OTP] Menunggu kod 6-digit Upstash untuk: {target_email}")
    print(f"[*] [GMAIL OTP] Kunci Sesi: Mengabaikan emel sebelum {cutoff_str}")
    print("[⏳] Menunggu 6 saat penampan sebelum semakan IMAP pertama...")
    time.sleep(6.0)

    deadline = time.time() + timeout_seconds
    attempt = 1
    max_attempts = max(1, timeout_seconds // poll_interval)

    while time.time() < deadline:
        elapsed = int(timeout_seconds - (deadline - time.time()))
        print(f"[⏳] Pusingan [{attempt}/{max_attempts}] ({elapsed}s/{timeout_seconds}s) - Menyemak 15 emel terkini di Gmail...")

        try:
            with MailBox(IMAP_HOST).login(GMAIL_USER, GMAIL_APP_PASS, initial_folder="INBOX") as mailbox:
                recent_messages = list(mailbox.fetch(limit=15, reverse=True))

                for msg in recent_messages:
                    if not is_target_recipient(target_email, msg):
                        continue

                    msg_ts = get_msg_timestamp(msg)
                    if msg_ts and msg_ts < cutoff_ts:
                        continue

                    subj = str(getattr(msg, "subject", "") or "")
                    sender = str(getattr(msg, "from_", "") or "").lower()
                    full_content = f"{getattr(msg, 'text', '') or ''} {getattr(msg, 'html', '') or ''}"

                    if "upstash" in sender or "upstash" in subj.lower() or "verification code" in subj.lower() or "upstash" in full_content.lower():
                        otp_code = extract_upstash_6digit_code(subj, full_content)
                        if otp_code:
                            msg_time_str = time.strftime("%H:%M:%S", time.localtime(msg_ts)) if msg_ts else "N/A"
                            print(f"   [🔍] Emel Upstash SAH diterima pada {msg_time_str} (Subjek: '{subj}')")
                            print(f"[✓] [GMAIL OTP] Kod pengesahan SEGAR diekstrak untuk {target_email}: {otp_code}")
                            return otp_code
        except Exception as exc:
            print(f"[!] Ralat semakan IMAP pusingan #{attempt} (cuba semula dalam {poll_interval}s): {exc}")

        attempt += 1
        time.sleep(poll_interval)

    raise TimeoutError(f"Kod OTP 6-digit Upstash tidak diterima untuk {target_email} dalam {timeout_seconds}s.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upstash Gmail 6-Digit OTP Reader (imap_tools)")
    parser.add_argument("--dry-run", action="store_true", help="Uji penghurai OTP & sambungan IMAP Gmail.")
    parser.add_argument("--check-imap", action="store_true", help="Log masuk sebenar ke IMAP Gmail untuk sahkan App Password.")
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
            "engine": "imap_tools.MailBox",
            "parser_test_code": sample_code,
            "gmail_user_ready": bool(GMAIL_USER),
            "gmail_app_pass_ready": bool(GMAIL_APP_PASS),
            "imap_login_verified": imap_ok,
        }, indent=2, ensure_ascii=False))
