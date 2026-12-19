import os
import sys
import json
import time
import random
import argparse
import importlib
from pathlib import Path

# -------------------------------------------------------------
# Penyelarasan Laluan Direktori (sys.path)
# -------------------------------------------------------------
CURRENT_DIR = Path(__file__).resolve().parent           # .../B2-ACC-SCRIPT/TEST_V6
PARENT_DIR = CURRENT_DIR.parent                         # .../B2-ACC-SCRIPT
ROOT_DIR = PARENT_DIR.parent                            # .../stremio-sub-addon
TEST_DIR = PARENT_DIR / "TEST"

for p in [str(CURRENT_DIR), str(PARENT_DIR), str(ROOT_DIR), str(TEST_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

b2_advisor = importlib.import_module("b2_vlm_llm_advisor_v6")


def _organic_move_and_click(page, locator, human_delay) -> bool:
    """Menggerakkan kursor secara lembut ke sasaran sebelum mengklik."""
    try:
        locator.scroll_into_view_if_needed()
    except Exception:
        pass
    try:
        box = locator.bounding_box()
        if box and box.get("width", 0) > 0 and box.get("height", 0) > 0:
            tx = box["x"] + box["width"] * random.uniform(0.32, 0.68)
            ty = box["y"] + box["height"] * random.uniform(0.32, 0.68)
            page.mouse.move(tx + random.uniform(-40, 40), ty + random.uniform(-25, 25), steps=random.randint(10, 18))
            time.sleep(random.uniform(0.2, 0.45))
            page.mouse.move(tx, ty, steps=random.randint(8, 14))
            human_delay(0.6, 1.4)
            page.mouse.click(tx, ty, delay=random.randint(65, 145))
            return True
    except Exception:
        pass
    try:
        locator.click()
        return True
    except Exception:
        return False


def _is_page_forbidden(page) -> bool:
    """Menyemak sama ada pelayan memulangkan halaman sekatan 'Forbidden' (HTTP 403)."""
    try:
        body_txt = (page.evaluate("() => (document.body && document.body.innerText) || ''") or "").strip().lower()
        if body_txt == "forbidden" or (len(body_txt) < 120 and "forbidden" in body_txt):
            return True
    except Exception:
        pass
    return False


def _warmup_backblaze_domains(page, human_delay, resolve_turnstile) -> None:
    """Melawat domain utama & gerbang signin Backblaze untuk kuki WAF sebelum buka pautan emel."""
    try:
        print("[*] [V6 WARM-UP] Menyediakan kuki WAF di www.backblaze.com & secure.backblaze.com...")
        page.goto("https://www.backblaze.com/", wait_until="domcontentloaded", timeout=30000)
        human_delay(1.8, 3.2)
        resolve_turnstile(page, max_retries=4)

        page.goto("https://secure.backblaze.com/user_signin.htm", wait_until="domcontentloaded", timeout=30000)
        human_delay(2.0, 3.5)
        resolve_turnstile(page, max_retries=4)
    except Exception as exc:
        print(f"[*] Info warm-up domain sebelum pengaktifan: {exc}")


def run_step02(page, activation_link: str, b2_password: str, human_delay, human_type, resolve_turnstile):
    """Langkah 2 (V6): Buka pautan pengaktifan tanpa Forbidden, set kata laluan, pilih US West, tanda syarat, klik Create Account."""
    print("\n---> [LANGKAH 2 - V6] Penetapan Kata Laluan & Wilayah US West...")
    observer = b2_advisor.get_b2_observer()

    # Pastikan domain Backblaze dipanaskan dahulu jika pelayar baru berada di laman tunggu (Github/Neocities)
    cur_url = str(page.url or "").lower()
    if "backblaze.com" not in cur_url:
        _warmup_backblaze_domains(page, human_delay, resolve_turnstile)

    # Buka pautan pengaktifan dengan referer sah daripada secure.backblaze.com
    for attempt in range(1, 4):
        print(f"[*] Membuka pautan pengaktifan (cubaan #{attempt}/3)...")
        try:
            page.goto(
                activation_link,
                wait_until="load",
                timeout=30000,
                referer="https://secure.backblaze.com/user_signin.htm",
            )
        except Exception as nav_exc:
            print(f"[!] Info navigasi pautan pengaktifan: {nav_exc}")

        human_delay(2.0, 4.0)
        resolve_turnstile(page)

        if not _is_page_forbidden(page):
            break

        print(f"[!] Sekatan 'Forbidden' dikesan pada cubaan #{attempt}! Memanggil VLM & LLM Supervisor...")
        b2_advisor.save_v6_diagnostic_bundle(page, f"step02_forbidden_try{attempt}")
        vlm_rep = observer.inspect_setup_or_2fa_screen(page, stage_name=f"STEP02_FORBIDDEN_TRY_{attempt}")
        llm_dec = observer.consult_llm_supervisor(
            stage_name=f"STEP02_FORBIDDEN_TRY_{attempt}",
            current_url=str(page.url or activation_link),
            vlm_report=vlm_rep,
            extra_context="Server returned HTTP 403 Forbidden when opening email activation_link.",
        )
        wait_s = 5.0
        if llm_dec.get("ok") and isinstance(llm_dec.get("decision"), dict):
            wait_s = max(3.0, min(15.0, float(llm_dec["decision"].get("wait_seconds") or 6.0)))
        time.sleep(wait_s)
        _warmup_backblaze_domains(page, human_delay, resolve_turnstile)

    if _is_page_forbidden(page):
        b2_advisor.save_v6_diagnostic_bundle(page, "step02_forbidden_final")
        raise RuntimeError("Halaman pautan pengaktifan Backblaze masih memulangkan 'Forbidden' selepas 3 cubaan pemulihan.")

    # 1. Isi Kata Laluan Utama & Pengesahan
    pass_input = page.locator('#create-account-password, input[type="password"]').first
    try:
        pass_input.wait_for(state="visible", timeout=12000)
    except Exception:
        vlm_rep = observer.inspect_setup_or_2fa_screen(page, stage_name="STEP02_PASSWORD_NOT_VISIBLE")
        observer.consult_llm_supervisor(
            stage_name="STEP02_PASSWORD_NOT_VISIBLE",
            current_url=str(page.url or ""),
            vlm_report=vlm_rep,
            extra_context="Password field #create-account-password not visible after loading activation_link.",
        )
        pass_input.wait_for(state="visible", timeout=8000)

    human_type(pass_input, b2_password)
    human_delay(1.0, 2.0)

    confirm_input = page.locator('#create-account-reenter-password, input[type="password"]').nth(1)
    if confirm_input.is_visible(timeout=3000):
        human_type(confirm_input, b2_password)
        human_delay(1.0, 2.0)

    # 2. Pilih Wilayah Storan US West (Fallback US East)
    try:
        region_select = page.locator('#storage-region-select, .ant-select-selection-search-input, .ant-select-selector').first
        if region_select.is_visible(timeout=3000):
            _organic_move_and_click(page, region_select, human_delay)
            human_delay(1.2, 2.8)
            us_west_option = page.locator('.ant-select-item-option-content:has-text("US West"), div[title*="US West" i]').first
            if us_west_option.is_visible(timeout=4000):
                _organic_move_and_click(page, us_west_option, human_delay)
                print("[✓] Wilayah US West dipilih.")
            else:
                print("[ℹ] Pilihan US West tidak wujud, kekal pada lalai (US East).")
                page.keyboard.press("Escape")
    except Exception as e:
        print(f"[!] Pemilihan wilayah: {e}")

    # 3. Tandakan Checkbox Terma (Terms of Service)
    print("[*] Menandakan persetujuan Terma Perkhidmatan...")
    tos_checkbox = page.locator('.ant-checkbox-input, input[type="checkbox"]').first
    try:
        if not tos_checkbox.is_checked():
            tos_checkbox.check(force=True)
    except Exception:
        tos_label = page.locator('.ant-checkbox, label:has-text("Terms of Service")').first
        _organic_move_and_click(page, tos_label, human_delay)
    human_delay(1.2, 3.0)

    # 4. Hantar Borang Create Account
    create_btn = page.locator('button[type="submit"]:has-text("Create Account"), button:has-text("Create Account")').first
    create_btn.wait_for(state="visible", timeout=10000)
    _organic_move_and_click(page, create_btn, human_delay)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    human_delay(2.0, 4.5)

    # Semak jika butang Create Account tidak respon (masih berada di account_setup.htm)
    if "account_setup.htm" in str(page.url or "").lower() and create_btn.is_visible(timeout=1500):
        print("[!] Halaman masih di account_setup.htm selepas klik Create Account — memeriksa dengan VLM...")
        vlm_sub = observer.inspect_setup_or_2fa_screen(page, stage_name="STEP02_CREATE_BTN_CHECK")
        if vlm_sub.get("ok") and vlm_sub.get("data", {}).get("page_state") == "ACCOUNT_SETUP_PASSWORD_FORM":
            print("[*] Mencuba klik semula 'Create Account' selepas pemerhatian VLM...")
            _organic_move_and_click(page, create_btn, human_delay)
            human_delay(2.5, 4.5)

    print("[✓] Borang Create Account berjaya dihantar.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 Step 02 Setup Password & Region")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian modul & advisor VLM/LLM tanpa buka pelayar.")
    args = parser.parse_args()

    if args.dry_run:
        obs = b2_advisor.get_b2_observer()
        print(json.dumps({
            "ok": True,
            "module": "02_b2_step02_setup_v6",
            "mode": "DRY_RUN",
            "observer_enabled": obs.enabled,
            "vlm_dim_px": b2_advisor.VLM_TARGET_DIM_PX,
        }, indent=2, ensure_ascii=False))
