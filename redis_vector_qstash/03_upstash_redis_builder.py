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


def dump_detailed_dom_snapshot(page, tag: str) -> None:
    """Menyimpan 1 .html, 1 .json lengkap & 1 .jpg mampat ke temp/ tanpa mencipta fail berganda."""
    auth_mod.save_step_failure_bundle(page, tag)

def _extract_from_dom_and_react_state(page) -> str:
    """Lapisan 1 (Tanpa Klik): Baca teks DOM, Monaco models, Next.js __next_f & React Fiber secara terus."""
    try:
        chunks = page.evaluate("""() => {
            const out = [];
            if (document.body && document.body.innerText) {
                out.push(document.body.innerText);
            }
            // 1. Model Monaco Editor
            try {
                if (window.monaco && window.monaco.editor && window.monaco.editor.getModels) {
                    for (const m of window.monaco.editor.getModels()) {
                        const v = m.getValue();
                        if (v) out.push(v);
                    }
                }
            } catch (e) {}

            // 2. Baris .view-lines Monaco dalam DOM
            try {
                document.querySelectorAll('.view-lines').forEach(el => {
                    if (el.innerText) out.push(el.innerText);
                });
            } catch (e) {}

            // 3. Imbas Next.js App Router payload (self.__next_f)
            try {
                if (Array.isArray(window.__next_f)) {
                    for (const entry of window.__next_f) {
                        const s = JSON.stringify(entry);
                        if (s && (s.includes('UPSTASH_') || s.includes('QSTASH_') || s.includes('rest_token'))) {
                            out.push(s);
                        }
                    }
                }
            } catch (e) {}

            // 4. Imbas React Fiber / Props untuk nilai token tidak bertutup
            try {
                const seen = new Set();
                const scanObj = (obj, depth) => {
                    if (!obj || depth > 6 || typeof obj !== 'object' || seen.has(obj)) return;
                    seen.add(obj);
                    for (const k of Object.keys(obj)) {
                        if (k.startsWith('_') && !k.startsWith('__reactProps')) continue;
                        let val;
                        try { val = obj[k]; } catch (e) { continue; }
                        if (typeof val === 'string') {
                            if ((val.includes('UPSTASH_') || val.includes('QSTASH_') || val.includes('rediss://')) && !val.includes('********')) {
                                out.push(val);
                            }
                        } else if (val && typeof val === 'object' && !Array.isArray(val) && !(val instanceof Element)) {
                            scanObj(val, depth + 1);
                        }
                    }
                };
                const candidates = document.querySelectorAll('[class*="monaco"], [class*="ant-tabs"], main, pre, code');
                for (let i = 0; i < Math.min(candidates.length, 50); i++) {
                    const el = candidates[i];
                    for (const pk of Object.keys(el)) {
                        if (pk.startsWith('__reactProps') || pk.startsWith('__reactFiber')) {
                            scanObj(el[pk], 0);
                        }
                    }
                }
            } catch (e) {}

            return out.join('\n---\n');
        }""")
        return chunks or ""
    except Exception:
        return ""


def _has_complete_unmasked_token(blob: str) -> bool:
    """Mengesahkan sekurang-kurangnya satu token sebenar (bukan ********) telah berjaya dibaca."""
    patterns = [
        r'UPSTASH_REDIS_REST_TOKEN\s*=\s*"?([A-Za-z0-9_=+/.-]{16,})"?',
        r'UPSTASH_VECTOR_REST_TOKEN\s*=\s*"?([A-Za-z0-9_=+/.-]{16,})"?',
        r'QSTASH_TOKEN\s*=\s*"?([A-Za-z0-9_=+/.-]{16,})"?',
    ]
    for pat in patterns:
        m = re.search(pat, blob)
        if m and "*" not in m.group(1):
            return True
    return False


def _locate_connect_action_icons(page) -> list:
    """
    Mencari koordinat tepat semua ikon (Mata & Salin) yang sejajar di sebelah kanan
    label 'Read-Only Token' pada kad Connect / Quickstart.
    """
    try:
        pts = page.evaluate("""() => {
            const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
            let node;
            let labelRect = null;
            while ((node = walker.nextNode())) {
                if ((node.nodeValue || '').trim() === 'Read-Only Token') {
                    const el = node.parentElement;
                    if (!el) continue;
                    el.scrollIntoView({block: 'center'});
                    const r = el.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0) {
                        labelRect = r;
                        break;
                    }
                }
            }
            if (!labelRect) return [];

            // Cari semua elemen <svg> yang sejajar secara melintang di sebelah kanan 'Read-Only Token'
            const svgs = Array.from(document.querySelectorAll('svg'));
            const matched = [];
            for (const svg of svgs) {
                const r = svg.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) continue;
                const sameRow = Math.abs((r.top + r.height / 2) - (labelRect.top + labelRect.height / 2)) <= 22;
                const toRight = r.left >= (labelRect.right - 4) && r.left <= (labelRect.right + 160);
                if (sameRow && toRight) {
                    const clickTarget = svg.closest('button, [role="button"], span, div') || svg;
                    const cr = clickTarget.getBoundingClientRect();
                    matched.push({
                        x: cr.left + (cr.width / 2),
                        y: cr.top + (cr.height / 2),
                        svgX: r.left + (r.width / 2),
                        svgY: r.top + (r.height / 2),
                        tag: clickTarget.tagName,
                        cls: (svg.getAttribute('class') || '').toString()
                    });
                }
            }
            matched.sort((a, b) => a.svgX - b.svgX);
            return matched;
        }""")
        return pts or []
    except Exception:
        return []


def _reveal_and_read_connect_env(page, dump_tag: str = "upstash_extract") -> str:
    """
    Enjin Pengekstrak Pintar Multi-Lapisan (Tanpa VLM):
    Lapisan 1: Baca terus DOM / Monaco / __next_f / React Fiber tanpa klik.
    Lapisan 2: Klik tepat pada titik tengah SVG ikon mata pertama di sebelah kanan 'Read-Only Token'.
    Lapisan 3: Pintas papan keratan & klik ikon salin kedua di sebelah kanan 'Read-Only Token'.
    Lapisan 4: Simpan 3 fail rujukan tunggal ke temp/ untuk audit segera.
    """
    # Lapisan 1: Cuba baca terus tanpa sebarang klik
    blob = _extract_from_dom_and_react_state(page)
    if _has_complete_unmasked_token(blob):
        dump_detailed_dom_snapshot(page, f"{dump_tag}_ok")
        return blob

    # Lapisan 2: Kesan koordinat tepat ikon SVG sejajar di sebelah kanan 'Read-Only Token'
    icons = _locate_connect_action_icons(page)
    if icons:
        first_eye = icons[0]
        try:
            page.mouse.click(float(first_eye["svgX"]), float(first_eye["svgY"]))
            auth_mod.human_pause(0.8, 1.3)
        except Exception:
            pass

        blob = _extract_from_dom_and_react_state(page)
        if _has_complete_unmasked_token(blob):
            dump_detailed_dom_snapshot(page, f"{dump_tag}_ok")
            return blob

        # Jika klik pada pusat SVG belum mencetuskan handler induk, klik pada bekas induknya
        try:
            page.mouse.click(float(first_eye["x"]), float(first_eye["y"]))
            auth_mod.human_pause(0.8, 1.3)
        except Exception:
            pass

        blob = _extract_from_dom_and_react_state(page)
        if _has_complete_unmasked_token(blob):
            dump_detailed_dom_snapshot(page, f"{dump_tag}_ok")
            return blob

    # Lapisan 3: Pintas navigator.clipboard.writeText & klik ikon kedua (Copy)
    try:
        page.evaluate("""() => {
            window.__CAPTURED_UPSTASH_CLIPBOARD__ = "";
            try {
                const origWrite = navigator.clipboard && navigator.clipboard.writeText
                    ? navigator.clipboard.writeText.bind(navigator.clipboard)
                    : null;
                Object.defineProperty(navigator, 'clipboard', {
                    configurable: true,
                    value: {
                        writeText: async (text) => {
                            window.__CAPTURED_UPSTASH_CLIPBOARD__ = String(text || "");
                            if (origWrite) {
                                try { await origWrite(text); } catch (e) {}
                            }
                        }
                    }
                });
            } catch (e) {}
        }""")
        icons_after = _locate_connect_action_icons(page)
        if len(icons_after) >= 2:
            copy_icon = icons_after[1]
            page.mouse.click(float(copy_icon["svgX"]), float(copy_icon["svgY"]))
            auth_mod.human_pause(0.6, 1.0)
            clip_txt = page.evaluate("""() => window.__CAPTURED_UPSTASH_CLIPBOARD__ || ''""") or ""
            if clip_txt:
                blob = f"{blob}\n---\n{clip_txt}"
    except Exception:
        pass

    dump_detailed_dom_snapshot(page, f"{dump_tag}_checked")
    return blob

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



def _fallback_extract_redis_direct(page, redis_name: str, current: Dict[str, str]) -> Dict[str, str]:
    """Fallback pintar tanpa VLM: baca terus DOM/teks, endpoint kad, & fail rujukan temp jika ada."""
    out = dict(current or {})
    blobs = []
    try:
        blobs.append(_extract_from_dom_and_react_state(page))
    except Exception:
        pass
    try:
        blobs.append(page.evaluate("() => (document.body && document.body.innerText) || ''") or "")
    except Exception:
        pass
    ref_json = cfg.TEMP_DIR / "gemini_ref_state.json"
    if ref_json.exists():
        try:
            blobs.append(ref_json.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            pass

    combined = "\n".join(b for b in blobs if b)
    parsed = _parse_redis_rest_credentials(combined)
    for k, v in parsed.items():
        if v and not out.get(k):
            out[k] = v

    if not out.get("REDIS_REST_URL"):
        m_ep = re.search(r"([a-z0-9-]+\.upstash\.io)", combined)
        if m_ep:
            out["REDIS_REST_URL"] = f"https://{m_ep.group(1)}"

    if not out.get("REDIS_REST_TOKEN"):
        m_tok = re.search(r'(?:UPSTASH_REDIS_REST_TOKEN|token)\s*[:=]\s*["\']?([A-Za-z0-9_=-]{20,})["\']?', combined)
        if m_tok and "*" not in m_tok.group(1):
            out["REDIS_REST_TOKEN"] = m_tok.group(1).strip()

    tcp_val = _parse_redis_tcp_url(combined)
    if tcp_val and not out.get("REDIS_TCP_URL"):
        out["REDIS_TCP_URL"] = tcp_val

    if not out.get("REDIS_TCP_URL") and out.get("REDIS_REST_URL") and out.get("REDIS_REST_TOKEN"):
        host = out["REDIS_REST_URL"].replace("https://", "").replace("http://", "").rstrip("/")
        out["REDIS_TCP_URL"] = f"rediss://default:{out['REDIS_REST_TOKEN']}@{host}:6379"

    return out


def create_and_extract_redis(page, acc_spec: Dict[str, Any]) -> Dict[str, str]:
    """Mencipta pangkalan data Redis (Singapore ap-southeast-1, Free) & mengekstrak 3 kunci."""
    redis_name = acc_spec["redis_name"]
    idx_str = acc_spec["index"]

    print(f"\n---> [LANGKAH 9-13 REDIS] Membina & Mengekstrak: {redis_name} (Singapore ap-southeast-1)...")
    page.goto("https://console.upstash.com/redis", wait_until="domcontentloaded", timeout=35000)
    auth_mod.refresh_and_dismiss_popups(page)

    # Tunggu senarai pangkalan data / butang Create Database selesai dipaparkan (maks 25s)
    existing_row = page.locator(
        f'tr:visible:has-text("{redis_name}"), [role="row"]:visible:has-text("{redis_name}"), '
        f'a[href*="/redis/"]:visible:has-text("{redis_name}"), a[href*="/redis/"]:visible, '
        f'tr:visible:has-text("ap-southeast-1"), [role="row"]:visible:has-text("ap-southeast-1")'
    ).first
    create_trigger = page.locator(
        'button:visible:has-text("Create Database"), a:visible:has-text("Create Database")'
    ).first

    wait_list_end = time.time() + 25.0
    while time.time() < wait_list_end:
        try:
            if existing_row.is_visible(timeout=150):
                break
            body_l = (page.evaluate("""() => (document.body && document.body.innerText) || ''""") or "").lower()
            if create_trigger.is_visible(timeout=150) and "loading" not in body_l and "calculating" not in body_l:
                break
        except Exception:
            pass
        time.sleep(0.5)

    already_exists = False
    try:
        if existing_row.is_visible(timeout=1500):
            found_label = (existing_row.inner_text() or redis_name).strip().splitlines()[0]
            print(f"[ℹ] Pangkalan data Redis sedia ada dikesan ('{found_label}') — membuka Details untuk ambil kunci...")
            inner_a = existing_row.locator('a[href*="/redis/"]').first
            if inner_a.is_visible(timeout=500):
                href_val = inner_a.get_attribute("href") or ""
                auth_mod.human_click_element(page, inner_a)
                auth_mod.human_pause(2.0, 3.0)
                if "/redis/" not in str(page.url or "") and href_val.startswith("/"):
                    page.goto(f"https://console.upstash.com{href_val}", wait_until="domcontentloaded", timeout=30000)
            else:
                auth_mod.human_click_element(page, existing_row)
                auth_mod.human_pause(2.0, 3.0)
            if "/redis/" not in str(page.url or ""):
                found_href = page.evaluate("""(dbName) => {
                    const a = Array.from(document.querySelectorAll('a[href*="/redis/"]')).find(el => (el.innerText || '').includes(dbName))
                        || document.querySelector('a[href*="/redis/"]');
                    return a ? a.getAttribute('href') : '';
                }""", redis_name) or ""
                if found_href.startswith("/"):
                    page.goto(f"https://console.upstash.com{found_href}", wait_until="domcontentloaded", timeout=30000)
            auth_mod.refresh_and_dismiss_popups(page)
            already_exists = True
    except Exception:
        pass

    if not already_exists:
        try:
            create_trigger.wait_for(state="visible", timeout=15000)
        except Exception as exc:
            auth_mod.save_step_failure_bundle(page, f"acc{idx_str}_redis_create_btn_missing")
            raise RuntimeError(f"Butang Create Database Redis tidak ditemui: {exc}") from exc

        auth_mod.human_click_element(page, create_trigger)
        auth_mod.human_pause(2.0, 3.2)

        # Langkah 9: Isi Name & pilih Primary Region = Singapore (ap-southeast-1)
        name_input = page.locator('input[name="name"]:visible, input[placeholder*="name" i]:visible, dialog input[type="text"]:visible, input[type="text"]:visible').first
        name_input.wait_for(state="visible", timeout=20000)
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
        auth_mod.refresh_and_dismiss_popups(page)

    # Langkah 12-13: Terus ekstrak REST URL, REST TOKEN & bina TCP URL tanpa klik tab merapu
    creds = {"REDIS_REST_URL": "", "REDIS_REST_TOKEN": "", "REDIS_TCP_URL": ""}
    for attempt in range(1, 6):
        revealed_txt = _reveal_and_read_connect_env(page, dump_tag=f"acc{idx_str}_redis_try{attempt}")
        parsed_rest = _parse_redis_rest_credentials(revealed_txt)
        if parsed_rest["REDIS_REST_URL"]:
            creds["REDIS_REST_URL"] = parsed_rest["REDIS_REST_URL"]
        if parsed_rest["REDIS_REST_TOKEN"]:
            creds["REDIS_REST_TOKEN"] = parsed_rest["REDIS_REST_TOKEN"]

        if creds["REDIS_REST_URL"] and creds["REDIS_REST_TOKEN"]:
            host = creds["REDIS_REST_URL"].replace("https://", "").rstrip("/")
            creds["REDIS_TCP_URL"] = f"rediss://default:{creds['REDIS_REST_TOKEN']}@{host}:6379"
            break

        auth_mod.human_pause(1.0, 1.6)

    creds = _fallback_extract_redis_direct(page, redis_name, creds)
    if not creds["REDIS_REST_URL"] or not creds["REDIS_REST_TOKEN"] or not creds["REDIS_TCP_URL"]:
        auth_mod.save_step_failure_bundle(page, f"acc{idx_str}_redis_extract_incomplete")
        raise RuntimeError(f"Gagal mengekstrak kunci penuh Redis untuk {redis_name}: {creds}")

    print(f"[✓] [REDIS] Semua 3 kunci terus diekstrak: {creds['REDIS_REST_URL']}")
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
