#!/usr/bin/env python3
"""
Modul 03: Pembina Pangkalan Data Redis Upstash & Pengekstrak Kunci
Aliran visual (Langkah 9-13):
1. Buka https://console.upstash.com/redis -> klik '+ Create Database'.
2. Isi Name (cth: redis-001-neocities-bot-din), pilih Primary Region = 'Singapore (ap-southeast-1)',
   biarkan Eviction OFF, klik 'Next'.
3. Pilih pelan 'Free' ($0) -> klik 'Create'.
4. Pada tab Details -> Connect -> REST: nyahsembunyi token (ikon mata) & ekstrak
   UPSTASH_REDIS_REST_URL serta UPSTASH_REDIS_REST_TOKEN.
5. Tukar tab Connect -> TCP & ekstrak REDIS_URL (rediss://...).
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


def _reveal_and_read_connect_env(page) -> str:
    """Mengklik ikon mata (show token) pada bahagian Connect supaya token sebenar dipaparkan."""
    try:
        eye_btn = page.locator(
            'button:has(svg):right-of(:text("Read-Only Token")), '
            'div:has(> :text("Read-Only Token")) button'
        ).first
        if eye_btn.is_visible(timeout=2500):
            eye_btn.click(force=True)
            auth_mod.human_pause(0.4, 0.8)
    except Exception:
        pass

    try:
        body_txt = page.evaluate("""() => (document.body && document.body.innerText) || ''""") or ""
        if "********" in body_txt:
            btns = page.locator("button:visible")
            cnt = btns.count()
            for i in range(cnt):
                b = btns.nth(i)
                aria = (b.get_attribute("aria-label") or b.get_attribute("title") or "").lower()
                if "show" in aria or "reveal" in aria or "token" in aria or "visibility" in aria:
                    b.click(force=True)
                    auth_mod.human_pause(0.3, 0.6)
                    break
    except Exception:
        pass

    return page.evaluate("""() => (document.body && document.body.innerText) || ''""") or ""


def _parse_redis_rest_credentials(text_blob: str) -> Dict[str, str]:
    url_m = re.search(r'UPSTASH_REDIS_REST_URL\s*=\s*"?(https://[a-zA-Z0-9.-]+\.upstash\.io)"?', text_blob)
    tok_m = re.search(r'UPSTASH_REDIS_REST_TOKEN\s*=\s*"?([A-Za-z0-9_=+/.-]{16,})"?', text_blob)
    rest_url = url_m.group(1).strip() if url_m else ""
    rest_tok = tok_m.group(1).strip() if tok_m else ""
    if "*" in rest_tok:
        rest_tok = ""
    return {"REDIS_REST_URL": rest_url, "REDIS_REST_TOKEN": rest_tok}


def _parse_redis_tcp_url(text_blob: str) -> str:
    tcp_m = re.search(r'REDIS_URL\s*=\s*"?(rediss?://[^\s"\']+)"?', text_blob)
    if not tcp_m:
        tcp_m = re.search(r'(rediss?://default:[^\s"\']+@[^\s"\']+:\d+)', text_blob)
    val = tcp_m.group(1).strip() if tcp_m else ""
    return "" if "*" in val else val


def create_and_extract_redis(page, acc_spec: Dict[str, Any]) -> Dict[str, str]:
    """Mencipta pangkalan data Redis (Singapore ap-southeast-1, Free) & mengekstrak 3 kunci."""
    redis_name = acc_spec["redis_name"]
    idx_str = acc_spec["index"]

    print(f"\n---> [LANGKAH 9-13 REDIS] Membina & Mengekstrak: {redis_name} (Singapore ap-southeast-1)...")
    page.goto("https://console.upstash.com/redis", wait_until="domcontentloaded", timeout=25000)
    auth_mod.human_pause(1.0, 1.8)

    existing_db = page.locator(f'a:visible:has-text("{redis_name}"), div:visible:has-text("{redis_name}")').first
    already_exists = False
    try:
        if existing_db.is_visible(timeout=2000):
            print(f"[ℹ] Pangkalan data '{redis_name}' sudah wujud — membuka halaman Details...")
            auth_mod.human_click_element(page, existing_db)
            auth_mod.human_pause(1.0, 1.8)
            already_exists = True
    except Exception:
        pass

    if not already_exists:
        create_trigger = page.locator(
            'button:visible:has-text("Create Database"), a:visible:has-text("Create Database")'
        ).first
        try:
            create_trigger.wait_for(state="visible", timeout=10000)
        except Exception as exc:
            auth_mod.save_step_failure_bundle(page, f"acc{idx_str}_redis_create_btn_missing")
            raise RuntimeError(f"Butang Create Database Redis tidak ditemui: {exc}") from exc

        auth_mod.human_click_element(page, create_trigger)
        auth_mod.human_pause(0.7, 1.3)

        # Langkah 9: Isi Name & pilih Primary Region = Singapore (ap-southeast-1)
        name_input = page.locator('input[name="name"]:visible, input[placeholder*="name" i]:visible, dialog input[type="text"]:visible').first
        name_input.wait_for(state="visible", timeout=8000)
        name_input.fill("")
        auth_mod.human_type_natural(name_input, redis_name, allow_typo=False)

        print("[*] Memilih Primary Region: Singapore (ap-southeast-1)...")
        region_dropdown = page.locator(
            'button[role="combobox"]:visible, select:visible, div[role="combobox"]:visible'
        ).first
        if region_dropdown.is_visible(timeout=4000):
            auth_mod.human_click_element(page, region_dropdown)
            auth_mod.human_pause(0.5, 1.0)
            sg_opt = page.locator(
                '[role="option"]:has-text("Singapore"), [role="option"]:has-text("ap-southeast-1"), '
                'li:has-text("Singapore"), div:visible:has-text("Singapore (ap-southeast-1)")'
            ).first
            sg_opt.wait_for(state="visible", timeout=6000)
            auth_mod.human_click_element(page, sg_opt)
            auth_mod.human_pause(0.4, 0.8)

        next_btn = page.locator('button:visible:has-text("Next")').first
        next_btn.wait_for(state="visible", timeout=6000)
        auth_mod.human_click_element(page, next_btn)
        auth_mod.human_pause(0.7, 1.3)

        # Langkah 10: Pilih pelan Free & klik Next
        print("[*] Memilih pelan Redis: Free ($0)...")
        free_card = page.locator('div:visible:has-text("Free forever for hobbyists"), label:visible:has-text("Free")').first
        if free_card.is_visible(timeout=4000):
            auth_mod.human_click_element(page, free_card)
            auth_mod.human_pause(0.4, 0.8)

        next_btn2 = page.locator('button:visible:has-text("Next")').first
        if next_btn2.is_visible(timeout=3000):
            auth_mod.human_click_element(page, next_btn2)
            auth_mod.human_pause(0.7, 1.3)

        # Langkah 11: Klik butang hijau 'Create'
        create_final_btn = page.locator('button:visible:has-text("Create")').last
        create_final_btn.wait_for(state="visible", timeout=8000)
        print("[*] Menghantar penciptaan pangkalan data Redis (Create)...")
        auth_mod.human_click_element(page, create_final_btn)

        deadline = time.time() + 25.0
        while time.time() < deadline:
            txt_now = page.evaluate("""() => (document.body && document.body.innerText) || ''""") or ""
            if "UPSTASH_REDIS_REST_URL" in txt_now or "Connect" in txt_now:
                break
            time.sleep(0.4)
        auth_mod.human_pause(0.8, 1.4)

    # Langkah 12: Ekstrak REST URL & REST TOKEN
    rest_tab = page.locator('button:visible:has-text("REST"), [role="tab"]:visible:has-text("REST")').first
    if rest_tab.is_visible(timeout=2500):
        rest_tab.click(force=True)
        auth_mod.human_pause(0.3, 0.6)

    revealed_txt = _reveal_and_read_connect_env(page)
    creds = _parse_redis_rest_credentials(revealed_txt)

    # Langkah 13: Tukar tab Connect -> TCP & ekstrak REDIS_URL
    tcp_tab = page.locator('button:visible:has-text("TCP"), [role="tab"]:visible:has-text("TCP")').first
    if tcp_tab.is_visible(timeout=3000):
        tcp_tab.click(force=True)
        auth_mod.human_pause(0.4, 0.8)
    tcp_txt = _reveal_and_read_connect_env(page)
    tcp_url = _parse_redis_tcp_url(tcp_txt)

    if not tcp_url and creds["REDIS_REST_URL"] and creds["REDIS_REST_TOKEN"]:
        host = creds["REDIS_REST_URL"].replace("https://", "").rstrip("/")
        tcp_url = f"rediss://default:{creds['REDIS_REST_TOKEN']}@{host}:6379"

    creds["REDIS_TCP_URL"] = tcp_url

    if not creds["REDIS_REST_URL"] or not creds["REDIS_REST_TOKEN"] or not creds["REDIS_TCP_URL"]:
        auth_mod.save_step_failure_bundle(page, f"acc{idx_str}_redis_extract_incomplete")
        raise RuntimeError(f"Gagal mengekstrak kunci penuh Redis untuk {redis_name}: {creds}")

    print(f"[✓] [REDIS] Kunci diekstrak: {creds['REDIS_REST_URL']}")
    return creds


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upstash Redis Builder & Key Extractor")
    parser.add_argument("--dry-run", action="store_true", help="Uji penghurai kunci Redis tanpa membuka pelayar.")
    args = parser.parse_args()

    if args.dry_run:
        sample_rest = 'UPSTASH_REDIS_REST_URL="https://skilled-monitor-258894.upstash.io"\nUPSTASH_REDIS_REST_TOKEN="AX1234567890ABCDEFGH"'
        sample_tcp = 'REDIS_URL="rediss://default:AX1234567890ABCDEFGH@skilled-monitor-258894.upstash.io:6379"'
        parsed = _parse_redis_rest_credentials(sample_rest)
        parsed["REDIS_TCP_URL"] = _parse_redis_tcp_url(sample_tcp)
        print(json.dumps({"ok": True, "module": "03_upstash_redis_builder", "parsed_sample": parsed}, indent=2))
