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
    """Menutup sepanduk kuki OneTrust ('Accept All Cookies' / X) yang menghalang paparan butang."""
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


def run_step05(page, key_name: str, human_delay, human_type) -> tuple:
    """
    Langkah 5 (V6):
    1. Navigasi ke app_keys.htm.
    2. Bersihkan kunci lama jika wujud akibat larian terputus sebelumnya.
    3. Cipta Application Key khusus projek (Bukan Master Key).
    4. Ekstrak keyID dan applicationKey tepat daripada kotak pengesahan tunggal.
    """
    print(f"\n---> [LANGKAH 5 - V6] Menjana Kunci Aplikasi: {key_name}...")
    observer = b2_advisor.get_b2_observer()

    if "app_keys.htm" not in str(page.url or "").lower():
        page.goto("https://secure.backblaze.com/app_keys.htm", wait_until="domcontentloaded", timeout=40000)
        _smart_pause(1.0, 2.2)

    close_cookie_banner_if_present(page)
    observer.detect_and_close_blocking_modal_with_vlm(page, stage_name="STEP05_APP_KEYS_MODAL_CHECK")

    # 2. Padam kunci lama jika wujud
    try:
        old_key_entry, _ = _llm_selector(
            page,
            objective=f"Find the existing application key entry for '{key_name}'",
            context="Backblaze application keys page, need to locate existing key",
            fallback_selectors=[f'.list-key-container:has-text("{key_name}")', '.list-key-container'],
            element_name=f"existing key entry ({key_name})"
        )
        if old_key_entry.is_visible(timeout=2000):
            print(f"[ℹ] Kunci lama '{key_name}' dikesan. Memadam untuk menjana kunci baharu...")
            page.once("dialog", lambda dialog: dialog.accept())
            del_btn = old_key_entry.locator('a.btn-delete, a:has-text("Delete Key")').first
            if del_btn.is_visible(timeout=2500):
                _human_bezier_click(page, del_btn)
                _smart_pause(1.0, 2.0)
    except Exception as e:
        print(f"[!] Info semakan kunci sedia ada: {e}")

    # 3. Buka modal & jana kunci baharu
    print("[*] Membuka borang Add a New Application Key...")
    close_cookie_banner_if_present(page)
    add_key_btn, _ = _llm_selector(
        page,
        objective="Find the Add a New Application Key button",
        context="Backblaze application keys page, need to create new key",
        fallback_selectors=['.new-app-key-btn:visible', 'a:visible:has-text("Add a New Application Key")', 'button:visible:has-text("Add a New Application Key")'],
        element_name="Add New Application Key button"
    )
    try:
        add_key_btn.wait_for(state="visible", timeout=12000)
    except Exception:
        observer.inspect_setup_or_2fa_screen(page, stage_name="STEP05_ADD_KEY_BTN_CHECK")
        add_key_btn.wait_for(state="visible", timeout=8000)

    _human_bezier_click(page, add_key_btn)
    _smart_pause(0.8, 1.8)

    key_input, _ = _llm_selector(
        page,
        objective="Find the application key name input field",
        context="Backblaze create application key modal, need to enter key name",
        fallback_selectors=['input[id*="keyName"]:visible', 'input[name*="keyName"]:visible'],
        element_name="key name input"
    )
    key_input.wait_for(state="visible", timeout=12000)
    human_type(key_input, key_name)
    _smart_pause(0.7, 1.5)

    print("[*] Menghantar borang Create New Key...")
    close_cookie_banner_if_present(page)
    submit_key_btn, _ = _llm_selector(
        page,
        objective="Find the Create New Key submit button",
        context="Backblaze create application key modal, key name entered, need to submit",
        fallback_selectors=['button:visible:has-text("Create New Key")', 'input[value="Create New Key"]:visible'],
        element_name="Create New Key button"
    )
    submit_key_btn.wait_for(state="visible", timeout=10000)
    _human_bezier_click(page, submit_key_btn)

    # 4. Ekstrak kredensial daripada kotak pengesahan tunggal
    print("[*] Menunggu kotak pengesahan kunci aplikasi pada skrin...")
    confirm_box, _ = _llm_selector(
        page,
        objective="Find the new application key confirmation dialog",
        context="Backblaze application key created, need to copy key ID and application key",
        fallback_selectors=['.new-app-key-confirmation'],
        element_name="key confirmation dialog"
    )
    confirm_box.wait_for(state="visible", timeout=25000)
    _smart_pause(1.2, 2.2)

    key_id = confirm_box.locator(".detail", has_text="keyID:").locator(".right-col").inner_text().strip()
    app_key = confirm_box.locator(".detail", has_text="applicationKey:").locator(".right-col").inner_text().strip()

    print("[✓] Application Key khusus berjaya diekstrak sepenuhnya!")
    print(f"    ├─ Key Name       : {key_name}")
    print(f"    ├─ Key ID         : {key_id}")
    print(f"    └─ Application Key: {app_key}")

    if not key_id or not app_key:
        raise ValueError(f"Gagal mengekstrak pasangan kunci bagi {key_name}.")

    return key_id, app_key


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 Step 05 Application Keys")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian modul tanpa buka pelayar.")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({"ok": True, "module": "X07_b2_step05_app_keys_a1", "mode": "DRY_RUN"}, indent=2))
