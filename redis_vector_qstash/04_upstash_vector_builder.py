#!/usr/bin/env python3
"""
Modul 04: Pembina Indeks Vector Upstash & Pengekstrak Kunci
Aliran visual (Vector 1-4 / Langkah 14):
1. Buka https://console.upstash.com/vector -> klik '+ Create Index'.
2. Isi Name (cth: vector-001-neocities-bot-din), kekalkan Region = 'N. Virginia, USA (us-east-1)',
   Type = 'Dense', pilih Embedding Model = 'openai/text-embedding-3-small' (Dimensions 1536, Metric COSINE).
3. Klik 'Next' -> pilih pelan 'Free' ($0) -> klik 'Create'.
4. Pada tab Details -> Connect -> .env: nyahsembunyi token & ekstrak
   UPSTASH_VECTOR_REST_URL serta UPSTASH_VECTOR_REST_TOKEN.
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


def _parse_vector_credentials(text_blob: str) -> Dict[str, str]:
    url_m = re.search(r'UPSTASH_VECTOR_REST_URL\s*=\s*"?(https://[a-zA-Z0-9.-]+\.upstash\.io)"?', text_blob)
    tok_m = re.search(r'UPSTASH_VECTOR_REST_TOKEN\s*=\s*"?([A-Za-z0-9_=+/.-]{16,})"?', text_blob)
    v_url = url_m.group(1).strip() if url_m else ""
    v_tok = tok_m.group(1).strip() if tok_m else ""
    if "*" in v_tok:
        v_tok = ""
    return {"VECTOR_REST_URL": v_url, "VECTOR_REST_TOKEN": v_tok}


def create_and_extract_vector(page, acc_spec: Dict[str, Any]) -> Dict[str, str]:
    """Mencipta indeks Vector (us-east-1, Dense, openai/text-embedding-3-small, Free) & ekstrak 2 kunci."""
    vector_name = acc_spec["vector_name"]
    idx_str = acc_spec["index"]

    print(f"\n---> [LANGKAH 14 VECTOR] Membina & Mengekstrak: {vector_name} (us-east-1 | text-embedding-3-small)...")
    page.goto("https://console.upstash.com/vector", wait_until="domcontentloaded", timeout=35000)
    auth_mod.refresh_and_dismiss_popups(page)

    existing_vrow = page.locator(
        f'tr:visible:has-text("{vector_name}"), [role="row"]:visible:has-text("{vector_name}"), '
        f'a[href*="/vector/"]:visible:has-text("{vector_name}"), a[href*="/vector/"]:visible, '
        f'tr:visible:has-text("us-east-1"), [role="row"]:visible:has-text("us-east-1")'
    ).first
    create_idx_btn = page.locator(
        'button:visible:has-text("Create Index"), a:visible:has-text("Create Index")'
    ).first

    wait_vec_end = time.time() + 25.0
    while time.time() < wait_vec_end:
        try:
            if existing_vrow.is_visible(timeout=150):
                break
            body_l = (page.evaluate("""() => (document.body && document.body.innerText) || ''""") or "").lower()
            if create_idx_btn.is_visible(timeout=150) and "loading" not in body_l and "calculating" not in body_l:
                break
        except Exception:
            pass
        time.sleep(0.5)

    already_exists = False
    try:
        if existing_vrow.is_visible(timeout=1500):
            found_vec = (existing_vrow.inner_text() or vector_name).strip().splitlines()[0]
            print(f"[ℹ] Indeks Vector sedia ada dikesan ('{found_vec}') — membuka Details untuk ambil kunci...")
            inner_va = existing_vrow.locator('a[href*="/vector/"]').first
            if inner_va.is_visible(timeout=500):
                href_val = inner_va.get_attribute("href") or ""
                auth_mod.human_click_element(page, inner_va)
                auth_mod.human_pause(2.0, 3.0)
                if "/vector/" not in str(page.url or "") and href_val.startswith("/"):
                    page.goto(f"https://console.upstash.com{href_val}", wait_until="domcontentloaded", timeout=30000)
            else:
                auth_mod.human_click_element(page, existing_vrow)
                auth_mod.human_pause(2.0, 3.0)
            if "/vector/" not in str(page.url or ""):
                found_vhref = page.evaluate("""(idxName) => {
                    const a = Array.from(document.querySelectorAll('a[href*="/vector/"]')).find(el => (el.innerText || '').includes(idxName))
                        || document.querySelector('a[href*="/vector/"]');
                    return a ? a.getAttribute('href') : '';
                }""", vector_name) or ""
                if found_vhref.startswith("/"):
                    page.goto(f"https://console.upstash.com{found_vhref}", wait_until="domcontentloaded", timeout=30000)
            auth_mod.refresh_and_dismiss_popups(page)
            already_exists = True
    except Exception:
        pass

    if not already_exists:
        # Vector 1: Klik '+ Create Index'
        try:
            create_idx_btn.wait_for(state="visible", timeout=15000)
        except Exception as exc:
            auth_mod.save_step_failure_bundle(page, f"acc{idx_str}_vector_create_btn_missing")
            raise RuntimeError(f"Butang Create Index Vector tidak ditemui: {exc}") from exc

        auth_mod.human_click_element(page, create_idx_btn)
        auth_mod.human_pause(2.0, 3.2)

        # Vector 2: Isi Name, pastikan Type = Dense & pilih Embedding Model = openai/text-embedding-3-small
        name_input = page.locator('input[name="name"]:visible, input[placeholder*="name" i]:visible, dialog input[type="text"]:visible, input[type="text"]:visible').first
        name_input.wait_for(state="visible", timeout=20000)
        name_input.fill("")
        auth_mod.human_type_natural(name_input, vector_name, allow_typo=False)

        dense_btn = page.locator('button:visible:has-text("Dense"), div[role="radio"]:visible:has-text("Dense")').first
        if dense_btn.is_visible(timeout=2000):
            auth_mod.human_click_element(page, dense_btn)
            auth_mod.human_pause(0.3, 0.6)

        print("[*] Memilih Embedding Model: openai/text-embedding-3-small (1536 / COSINE)...")
        model_dropdown = page.locator(
            'button[role="combobox"]:visible:has-text("Custom"), '
            'div[role="combobox"]:visible:has-text("Custom"), '
            'button[role="combobox"]:visible'
        ).last
        if model_dropdown.is_visible(timeout=4000):
            auth_mod.human_click_element(page, model_dropdown)
            auth_mod.human_pause(0.5, 1.0)
            emb_opt = page.locator(
                '[role="option"]:has-text("openai/text-embedding-3-small"), '
                'div:visible:has-text("openai/text-embedding-3-small"), '
                'li:has-text("openai/text-embedding-3-small")'
            ).first
            emb_opt.wait_for(state="visible", timeout=6000)
            auth_mod.human_click_element(page, emb_opt)
            auth_mod.human_pause(0.5, 0.9)

        # Vector 3: Klik 'Next'
        next_btn = page.locator('button:visible:has-text("Next")').first
        next_btn.wait_for(state="visible", timeout=6000)
        auth_mod.human_click_element(page, next_btn)
        auth_mod.human_pause(0.7, 1.3)

        # Vector 4: Pilih pelan Free ($0) & klik 'Create'
        print("[*] Memilih pelan Vector: Free ($0)...")
        free_card = page.locator('div:visible:has-text("10K Updates, 10K Queries"), label:visible:has-text("Free")').first
        if free_card.is_visible(timeout=3500):
            auth_mod.human_click_element(page, free_card)
            auth_mod.human_pause(0.4, 0.8)

        create_btn = page.locator('button:visible:has-text("Create")').last
        create_btn.wait_for(state="visible", timeout=8000)
        print("[*] Menghantar penciptaan indeks Vector (Create)...")
        auth_mod.human_click_element(page, create_btn)

        deadline = time.time() + 25.0
        while time.time() < deadline:
            txt_now = page.evaluate("""() => (document.body && document.body.innerText) || ''""") or ""
            if "UPSTASH_VECTOR_REST_URL" in txt_now or "Connect" in txt_now:
                break
            time.sleep(0.4)
        auth_mod.refresh_and_dismiss_popups(page)

    # Langkah 14: Terus ekstrak UPSTASH_VECTOR_REST_URL & UPSTASH_VECTOR_REST_TOKEN tanpa VLM
    creds = {"VECTOR_REST_URL": "", "VECTOR_REST_TOKEN": ""}
    for attempt in range(1, 6):
        revealed_txt = redis_mod._reveal_and_read_connect_env(page, dump_tag=f"acc{idx_str}_vector_try{attempt}")
        parsed_v = _parse_vector_credentials(revealed_txt)
        if parsed_v["VECTOR_REST_URL"]:
            creds["VECTOR_REST_URL"] = parsed_v["VECTOR_REST_URL"]
        if parsed_v["VECTOR_REST_TOKEN"]:
            creds["VECTOR_REST_TOKEN"] = parsed_v["VECTOR_REST_TOKEN"]

        if creds["VECTOR_REST_URL"] and creds["VECTOR_REST_TOKEN"]:
            break

        auth_mod.human_pause(1.0, 1.6)

    if not creds["VECTOR_REST_URL"] or not creds["VECTOR_REST_TOKEN"]:
        raw_v = redis_mod._extract_from_dom_and_react_state(page)
        p_v = _parse_vector_credentials(raw_v)
        for k, v in p_v.items():
            if v and not creds.get(k):
                creds[k] = v
    if not creds["VECTOR_REST_URL"] or not creds["VECTOR_REST_TOKEN"]:
        auth_mod.save_step_failure_bundle(page, f"acc{idx_str}_vector_extract_incomplete")
        raise RuntimeError(f"Gagal mengekstrak kunci penuh Vector untuk {vector_name}: {creds}")

    print(f"[✓] [VECTOR] Kedua-dua kunci terus diekstrak: {creds['VECTOR_REST_URL']}")
    return creds


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upstash Vector Builder & Key Extractor")
    parser.add_argument("--dry-run", action="store_true", help="Uji penghurai kunci Vector tanpa membuka pelayar.")
    args = parser.parse_args()

    if args.dry_run:
        sample_v = 'UPSTASH_VECTOR_REST_URL="https://sweet-scorpion-77762-us1-vector.upstash.io"\nUPSTASH_VECTOR_REST_TOKEN="AB1234567890ABCDEFGH"'
        print(json.dumps({"ok": True, "module": "04_upstash_vector_builder", "parsed_sample": _parse_vector_credentials(sample_v)}, indent=2))
