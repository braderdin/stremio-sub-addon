import re
import sys
import json
import time
import random
import argparse
import importlib
from pathlib import Path
from X00_llm_client_a1 import llm_get_selector_sync

CURRENT_DIR = Path(__file__).resolve().parent
PARENT_DIR = CURRENT_DIR.parent
ROOT_DIR = PARENT_DIR.parent

for p in [str(CURRENT_DIR), str(PARENT_DIR), str(ROOT_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

b2_advisor = importlib.import_module("X09_vlm_llm_advisor_a1")


def _smart_pause(min_s: float = 0.7, max_s: float = 1.9) -> None:
    """Jeda ritme manusia pintar (sederhana pantas & semula jadi)."""
    time.sleep(random.uniform(min_s, max_s))


def close_cookie_banner_if_present(page, human_delay=None) -> bool:
    """Menutup sepanduk kuki OneTrust ('Accept All Cookies' / X) yang menghalang paparan modal."""
    for sel in (
        '#onetrust-accept-btn-handler',
        'button:has-text("Accept All Cookies")',
        'button.onetrust-close-btn-handler',
        '#onetrust-banner-sdk button[aria-label="Close"]',
    ):
        try:
            cookie_btn = page.locator(sel).first
            if cookie_btn.is_visible(timeout=500):
                cookie_btn.click(force=True)
                print("[✓] Sepanduk kuki ditutup.")
                _smart_pause(0.4, 0.9)
                return True
        except Exception:
            continue
    return False



def _llm_selector(page, objective: str, context: str, fallback_selectors: list, element_name: str):
    """Get selector via LLM, fallback to hardcoded list. Raises if all fail."""
    print(f"[*] [LLM] Minta selector untuk {element_name}...")
    llm_selector, confidence, reasoning = llm_get_selector_sync(
        page, objective=objective, context=context, max_nodes=150
    )
    if llm_selector and confidence > 0.5:
        for frame in page.frames:
            try:
                loc = frame.locator(llm_selector).first
                if loc.is_visible(timeout=2000):
                    print(f"[✓] [LLM] {element_name}: {llm_selector} (conf: {confidence:.2f})")
                    return loc, frame
            except Exception:
                continue
        print(f"[!] [LLM] {element_name} selector not visible, fallback...")
    for sel in fallback_selectors:
        for frame in page.frames:
            try:
                loc = frame.locator(sel).first
                if loc.is_visible(timeout=1000):
                    print(f"[✓] [FALLBACK] {element_name}: {sel}")
                    return loc, frame
            except Exception:
                continue
    raise Exception(f"[{element_name}] All selectors failed. LLM: {llm_selector} (conf: {confidence}), Fallbacks: {fallback_selectors}")


def _human_bezier_click(page, locator) -> bool:
    """Ritme manusiawi: gerak kursor ke bahagian kiri-tengah sasaran, jeda singkat, dan klik elemen terus."""
    close_cookie_banner_if_present(page)
    try:
        locator.scroll_into_view_if_needed()
    except Exception:
        pass
    try:
        box = locator.bounding_box()
        if box and box.get("width", 0) > 0 and box.get("height", 0) > 0:
            tx = box["x"] + box["width"] * random.uniform(0.25, 0.45)
            ty = box["y"] + box["height"] * random.uniform(0.35, 0.65)
            page.mouse.move(tx + random.uniform(-25, 25), ty + random.uniform(-15, 15), steps=random.randint(6, 10))
            time.sleep(random.uniform(0.12, 0.25))
            page.mouse.move(tx, ty, steps=random.randint(5, 8))
            _smart_pause(0.3, 0.65)
    except Exception:
        pass
    try:
        locator.click(timeout=6000)
        return True
    except Exception:
        try:
            locator.click(force=True)
            return True
        except Exception:
            return False


def run_step04(page, bucket_name: str, human_delay, human_type):
    """
    Langkah 4 (V6):
    1. Semak kewujudan balang (selamat untuk larian semula / fallback).
    2. Cipta Private Bucket jika belum wujud dengan ritme manusia pintar.
    3. Ekstrak Bucket ID & S3 Endpoint secara bersih.
    4. Tetapkan CORS Rules: Share All + Both APIs.
    """
    print(f"\n---> [LANGKAH 4 - V6] Mencipta Private Bucket & Tetapan CORS: {bucket_name}...")
    observer = b2_advisor.get_b2_observer()

    if "b2_buckets.htm" not in str(page.url or "").lower():
        page.goto("https://secure.backblaze.com/b2_buckets.htm", wait_until="domcontentloaded", timeout=30000)
        _smart_pause(1.0, 2.2)

    close_cookie_banner_if_present(page)
    observer.detect_and_close_blocking_modal_with_vlm(page, stage_name="STEP04_BUCKETS_WELCOME_CHECK", max_rounds=2)

    # 1. Semak kewujudan balang sedia ada
    is_already_created = False
    try:
        is_already_created = page.evaluate("""(bName) => {
            if (window.bucketsList && Array.isArray(window.bucketsList)) {
                return window.bucketsList.some(b => b.bucketName === bName);
            }
            return false;
        }""", bucket_name)
    except Exception:
        pass

    if not is_already_created:
        try:
            bucket_locator, _ = _llm_selector(
            page,
            objective=f"Find the bucket row for '{bucket_name}'",
            context="Backblaze buckets dashboard, need to locate specific bucket",
            fallback_selectors=[f'.b2-bucket-bucket-name:has-text("{bucket_name}")', '.b2-bucket-bucket-name'],
            element_name=f"bucket row ({bucket_name})"
        )
            is_already_created = bucket_locator.is_visible(timeout=2500)
        except Exception:
            pass

    if is_already_created:
        print(f"[ℹ] Balang '{bucket_name}' dikesan sudah wujud di papan pemuka.")
    else:
        # 2. Buka Modal Cipta Bucket
        print("[*] Membuka modal Create a Bucket...")
        close_cookie_banner_if_present(page)
        create_modal_trigger, _ = _llm_selector(
            page,
            objective="Find the Create a Bucket button/link",
            context="Backblaze buckets dashboard, need to open create bucket modal",
            fallback_selectors=['#create-bucket-button:visible', 'a:visible:has-text("Create a Bucket")'],
            element_name="Create Bucket trigger"
        )
        try:
            create_modal_trigger.wait_for(state="visible", timeout=10000)
        except Exception:
            observer.detect_and_close_blocking_modal_with_vlm(page, stage_name="STEP04_CREATE_BUCKET_BTN_BLOCKED")
            create_modal_trigger.wait_for(state="visible", timeout=8000)

        _human_bezier_click(page, create_modal_trigger)
        _smart_pause(0.8, 1.8)

        # 3. Masukkan Nama Bucket (jika pop-up Resource Center / Welcome menghalang, VLM tutup X & klik semula)
        bucket_input, _ = _llm_selector(
            page,
            objective="Find the bucket name input field in create bucket modal",
            context="Backblaze create bucket modal open, need to enter bucket name",
            fallback_selectors=['#create_bucket_name:visible', 'input[name="bucketName"]:visible'],
            element_name="bucket name input"
        )
        try:
            bucket_input.wait_for(state="visible", timeout=4500)
        except Exception:
            observer.detect_and_close_blocking_modal_with_vlm(page, stage_name="STEP04_MODAL_INPUT_BLOCKED", max_rounds=2)
            close_cookie_banner_if_present(page)
            _human_bezier_click(page, create_modal_trigger)
            _smart_pause(0.6, 1.3)
            bucket_input.wait_for(state="visible", timeout=10000)
        human_type(bucket_input, bucket_name)
        _smart_pause(0.7, 1.5)

        # 4. Pilih Private Bucket
        print("[*] Memilih status bucket: Private...")
        private_radio, _ = _llm_selector(
            page,
            objective="Find the Private bucket type radio button",
            context="Backblaze create bucket modal, need to select Private bucket type",
            fallback_selectors=['#create-bucket-type-private', 'input[type="radio"][value="allPrivate"]'],
            element_name="Private radio"
        )
        try:
            if not private_radio.is_checked():
                private_radio.check(force=True)
        except Exception:
            lbl, _ = _llm_selector(
                page,
                objective="Find the Private label to click",
                context="Backblaze create bucket modal, radio not directly clickable, click label",
                fallback_selectors=['label:visible:has-text("Private")'],
                element_name="Private label"
            )
            _human_bezier_click(page, lbl)
        _smart_pause(0.6, 1.4)

        # 5. Hantar Borang Cipta Bucket (#createBucket)
        print("[*] Menghantar borang cipta bucket (#createBucket)...")
        close_cookie_banner_if_present(page)
        submit_bucket_btn, _ = _llm_selector(
            page,
            objective="Find the Create Bucket submit button",
            context="Backblaze create bucket modal, all fields filled, need to submit",
            fallback_selectors=['#createBucket', 'input[value="Create a Bucket"]'],
            element_name="Create Bucket submit"
        )
        submit_bucket_btn.wait_for(state="attached", timeout=10000)
        _human_bezier_click(page, submit_bucket_btn)

        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        _smart_pause(1.2, 2.2)

        page.reload(wait_until="domcontentloaded")
        _smart_pause(1.0, 2.0)
        close_cookie_banner_if_present(page)

    # 6. Ekstrak Bucket ID & Endpoint
    print(f"[*] Mengekstrak Bucket ID & API Endpoint bagi {bucket_name}...")
    bucket_id = None
    endpoint = None

    try:
        card = page.locator("div.b2-overview", has_text=bucket_name).first
        if not card.is_visible(timeout=2500):
            card = page

        id_elem = card.locator("div.b2-stats-label:has-text('Bucket ID:') + div.b2-stats-data").first
        if id_elem.is_visible(timeout=2500):
            m_id = re.search(r'[a-f0-9]{24}', id_elem.inner_text().strip())
            if m_id:
                bucket_id = m_id.group(0)

        ep_elem = card.locator("div.b2-stats-label:has-text('Endpoint:') + div.b2-stats-data").first
        if ep_elem.is_visible(timeout=2500):
            m_ep = re.search(r's3\.[a-z0-9-]+\.backblazeb2\.com', ep_elem.inner_text().strip())
            if m_ep:
                endpoint = m_ep.group(0)
    except Exception as e:
        print(f"[!] Info semakan elemen DOM data: {e}")

    if not bucket_id or not endpoint:
        try:
            b_data = page.evaluate("""(bName) => {
                if (window.bucketsList && Array.isArray(window.bucketsList)) {
                    const item = window.bucketsList.find(b => b.bucketName === bName);
                    if (item) return { id: item.bucketId, ep: item.s3Endpoint };
                }
                return null;
            }""", bucket_name)
            if b_data:
                bucket_id = bucket_id or b_data.get("id")
                endpoint = endpoint or b_data.get("ep")
        except Exception:
            pass

    if not bucket_id or not endpoint:
        try:
            html_text = page.content()
            if not bucket_id:
                m = re.search(rf'"{bucket_name}".*?"bucketId":\s*"([a-f0-9]{{24}})"', html_text, re.DOTALL) or re.search(r'"bucketId":\s*"([a-f0-9]{24})"', html_text)
                if m:
                    bucket_id = m.group(1)
            if not endpoint:
                m = re.search(rf'"{bucket_name}".*?"s3Endpoint":\s*"([^"]+)"', html_text, re.DOTALL) or re.search(r'"s3Endpoint":\s*"([^"]+)"', html_text)
                if m:
                    endpoint = m.group(1)
        except Exception:
            pass

    print(f"    ├─ Bucket ID : {bucket_id}")
    print(f"    └─ Endpoint  : {endpoint}")

    if not bucket_id or not endpoint:
        raise ValueError(f"Gagal mengekstrak Bucket ID atau Endpoint bersih untuk {bucket_name}.")

    # 7. Tetapkan CORS Rules (Share All + Both)
    print("[*] Membuka dialog CORS Rules...")
    close_cookie_banner_if_present(page)
    cors_link, _ = _llm_selector(
        page,
        objective=f"Find the CORS rules link for bucket '{bucket_name}'",
        context="Backblaze buckets dashboard, need to open CORS configuration",
        fallback_selectors=[f'a[data-cors-rules-bucket-name="{bucket_name}"]:visible'],
        element_name="CORS rules link"
    )
    if not cors_link.is_visible(timeout=2500):
        cors_link, _ = _llm_selector(
            page,
            objective=f"Find the CORS rules link for bucket '{bucket_name}' (fallback)",
            context="Backblaze buckets dashboard, alternative CORS link location",
            fallback_selectors=['div.b2-overview a[data-cors-rules]:visible'],
            element_name="CORS rules link (fallback)"
        )
    if not cors_link.is_visible(timeout=2500):
        cors_link, _ = _llm_selector(
            page,
            objective="Find any visible CORS rules link",
            context="Backblaze buckets dashboard, generic CORS link",
            fallback_selectors=['a[data-cors-rules]:visible'],
            element_name="CORS rules link (generic)"
        )

    cors_link.wait_for(state="visible", timeout=12000)
    _human_bezier_click(page, cors_link)
    _smart_pause(0.8, 1.8)

    print("[*] Menandakan: Share everything in this bucket with every origin...")
    share_all_radio, _ = _llm_selector(
        page,
        objective="Find the 'Share All' CORS option radio",
        context="Backblaze CORS configuration, need to select Share All",
        fallback_selectors=['#cors_option_all', 'input[type="radio"][value="all"]'],
        element_name="Share All CORS radio"
    )
    share_all_radio.wait_for(state="attached", timeout=10000)
    share_all_radio.check(force=True)
    _smart_pause(0.6, 1.3)

    both_api_radio, _ = _llm_selector(
        page,
        objective="Find the 'Both API' CORS option radio",
        context="Backblaze CORS configuration, need to select Both API",
        fallback_selectors=['#cors_api_option_both', 'input[type="radio"][value="both"]'],
        element_name="Both API CORS radio"
    )
    if both_api_radio.is_visible(timeout=2500):
        both_api_radio.check(force=True)
        print("[✓] Pilihan API: Both (S3 & B2 Native) ditanda.")
    _smart_pause(0.6, 1.3)

    print("[*] Menghantar kemas kini CORS Rules (#UpdateCorsRules)...")
    close_cookie_banner_if_present(page)
    update_cors_btn, _ = _llm_selector(
        page,
        objective="Find the Update CORS Rules submit button",
        context="Backblaze CORS configuration, all options selected, need to save",
        fallback_selectors=['#UpdateCorsRules', 'input[value="Update CORS Rules"]'],
        element_name="Update CORS Rules button"
    )
    _human_bezier_click(page, update_cors_btn)

    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    _smart_pause(1.0, 2.0)
    print("[✓] CORS Rules berjaya ditetapkan!")

    return bucket_id, endpoint


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 Step 04 Bucket & CORS")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian modul tanpa buka pelayar.")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({"ok": True, "module": "X06_b2_step04_bucket_cors_a1", "mode": "DRY_RUN"}, indent=2))
