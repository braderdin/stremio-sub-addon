#!/usr/bin/env python3
"""
Modul 05: Pengekstrak Kunci QStash Upstash (US Region / AWS US-EAST-1)
Aliran visual (QStash 1-2 / Langkah 15):
1. Buka https://console.upstash.com/qstash.
2. Pada bahagian REGIONS, klik 'US Region' (AWS US-EAST-1).
3. Pada Overview -> Quickstart -> .env: nyahsembunyi token (ikon mata) & ekstrak
   QSTASH_URL, QSTASH_TOKEN, QSTASH_CURRENT_SIGNING_KEY, dan QSTASH_NEXT_SIGNING_KEY.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

cfg = importlib.import_module("00_upstash_config")
auth_mod = importlib.import_module("02_upstash_auth_signup")
redis_mod = importlib.import_module("03_upstash_redis_builder")


def _parse_qstash_credentials(text_blob: str) -> Dict[str, str]:
    u_m = re.search(r'QSTASH_URL\s*=\s*"?(https://[a-zA-Z0-9.-]+\.upstash\.io)"?', text_blob)
    t_m = re.search(r'QSTASH_TOKEN\s*=\s*"?([A-Za-z0-9_=+/.-]{16,})"?', text_blob)
    c_m = re.search(r'QSTASH_CURRENT_SIGNING_KEY\s*=\s*"?([A-Za-z0-9_=+/.-]{12,})"?', text_blob)
    n_m = re.search(r'QSTASH_NEXT_SIGNING_KEY\s*=\s*"?([A-Za-z0-9_=+/.-]{12,})"?', text_blob)

    res = {
        "QSTASH_URL": u_m.group(1).strip() if u_m else "",
        "QSTASH_TOKEN": t_m.group(1).strip() if t_m else "",
        "QSTASH_CURRENT_SIGNING_KEY": c_m.group(1).strip() if c_m else "",
        "QSTASH_NEXT_SIGNING_KEY": n_m.group(1).strip() if n_m else "",
    }
    for k in ("QSTASH_TOKEN", "QSTASH_CURRENT_SIGNING_KEY", "QSTASH_NEXT_SIGNING_KEY"):
        if "*" in res[k]:
            res[k] = ""
    return res


def extract_qstash_us_region(page, acc_spec: Dict[str, Any]) -> Dict[str, str]:
    """Memilih QStash US Region (AWS US-EAST-1) & mengekstrak keempat-empat kunci .env."""
    idx_str = acc_spec["index"]
    q_label = acc_spec["qstash_name"]

    print(f"\n---> [LANGKAH 15 QSTASH] Mengambil Kunci {q_label} (US Region / US-EAST-1)...")
    page.goto("https://console.upstash.com/qstash", wait_until="domcontentloaded", timeout=25000)
    auth_mod.human_pause(1.0, 1.8)

    us_region_card = page.locator(
        'a:visible:has-text("US Region"), div[role="button"]:visible:has-text("US Region"), '
        'tr:visible:has-text("US Region"), div:visible:has-text("US-EAST-1")'
    ).first
    try:
        if us_region_card.is_visible(timeout=4000):
            print("[*] Memilih QStash US Region (AWS US-EAST-1)...")
            auth_mod.human_click_element(page, us_region_card)
            auth_mod.human_pause(1.0, 1.8)
    except Exception:
        pass

    deadline = time.time() + 18.0
    while time.time() < deadline:
        txt_now = page.evaluate("""() => (document.body && document.body.innerText) || ''""") or ""
        if "QSTASH_CURRENT_SIGNING_KEY" in txt_now or "QSTASH_URL" in txt_now:
            break
        time.sleep(0.4)

    revealed_txt = redis_mod._reveal_and_read_connect_env(page)
    creds = _parse_qstash_credentials(revealed_txt)

    if not all(creds.values()):
        auth_mod.save_step_failure_bundle(page, f"acc{idx_str}_qstash_extract_incomplete")
        raise RuntimeError(f"Gagal mengekstrak kunci penuh QStash US Region untuk {q_label}: {creds}")

    print(f"[✓] [QSTASH] 4 kunci berjaya diekstrak: {creds['QSTASH_URL']}")
    return creds


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upstash QStash US Region Extractor")
    parser.add_argument("--dry-run", action="store_true", help="Uji penghurai kunci QStash tanpa membuka pelayar.")
    args = parser.parse_args()

    if args.dry_run:
        sample_q = (
            'QSTASH_URL="https://qstash-us-east-1.upstash.io"\n'
            'QSTASH_TOKEN="eyJVc2VySUQiOiIxMjM0NTY3ODkwIn0="\n'
            'QSTASH_CURRENT_SIGNING_KEY="sig_curr_1234567890"\n'
            'QSTASH_NEXT_SIGNING_KEY="sig_next_0987654321"'
        )
        print(json.dumps({"ok": True, "module": "05_upstash_qstash_extractor", "parsed_sample": _parse_qstash_credentials(sample_q)}, indent=2))
