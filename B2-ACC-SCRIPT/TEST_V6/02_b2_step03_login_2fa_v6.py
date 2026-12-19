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
    """Menggerakkan kursor tetikus secara lembut ke sasaran sebelum mengklik."""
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


def run_step03(page, target_email: str, b2_password: str, email_handler, human_delay, human_type, resolve_turnstile):
    """Langkah 3 (V6): Log masuk di user_signin.htm (Next -> Password), ambil kod 2FA dan masuk ke Dashboard."""
    print("\n---> [LANGKAH 3 - V6] Log Masuk & Pengesahan Kod 2FA...")
    observer = b2_advisor.get_b2_observer()

    # Jika pelayar belum berada di user_signin.htm, navigasikan terus
    if "user_signin.htm" not in page.url.lower():
        page.goto("https://secure.backblaze.com/user_signin.htm", wait_until="load", timeout=20000)
        human_delay(1.8, 3.2)

    resolve_turnstile(page)

    # 1. Pastikan medan emel diisi
    email_field = page.locator('#email-field, input[name="email-field"]').first
    if email_field.is_visible(timeout=10000):
        val = email_field.input_value()
        if not val or target_email.lower() not in val.lower():
            human_type(email_field, target_email)
            human_delay(1.0, 2.0)

    # 2. Klik Butang 'Next'
    next_btn = page.locator('#submit-button, button:has-text("Next")').first
    if next_btn.is_visible(timeout=4000):
        _organic_move_and_click(page, next_btn, human_delay)
        human_delay(1.8, 3.2)

    # 3. Masukkan Kata Laluan
    pass_field = page.locator('input[type="password"]:not(.hidden-password-field), input#password-field, input[name*="password" i]').first
    try:
        pass_field.wait_for(state="visible", timeout=7000)
    except Exception:
        vlm_rep = observer.inspect_setup_or_2fa_screen(page, stage_name="STEP03_PASSWORD_FIELD_CHECK")
        observer.consult_llm_supervisor(
            stage_name="STEP03_PASSWORD_FIELD_CHECK",
            current_url=str(page.url or ""),
            vlm_report=vlm_rep,
            extra_context="Password field not visible after clicking Next on user_signin.htm.",
        )
        if next_btn.is_visible(timeout=2000):
            _organic_move_and_click(page, next_btn, human_delay)
        pass_field.wait_for(state="visible", timeout=8000)

    human_type(pass_field, b2_password)
    human_delay(1.0, 2.0)

    # Klik Log Masuk (Sign In)
    signin_btn = page.locator('#submit-button, button[type="submit"]:has-text("Sign in"), button:has-text("Sign In")').first
    _organic_move_and_click(page, signin_btn, human_delay)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    human_delay(2.0, 4.5)

    # 4. Tunggu Halaman 2FA & Kod OTP
    print("[*] Menunggu kotak input kod 2FA di skrin...")
    code_field = page.locator('input[name="code"], input[id*="code" i]').first
    try:
        code_field.wait_for(state="visible", timeout=25000)
    except Exception:
        b2_advisor.save_v6_diagnostic_bundle(page, "step03_2fa_box_missing")
        vlm_2fa = observer.inspect_setup_or_2fa_screen(page, stage_name="STEP03_2FA_INPUT_CHECK")
        observer.consult_llm_supervisor(
            stage_name="STEP03_2FA_INPUT_CHECK",
            current_url=str(page.url or ""),
            vlm_report=vlm_2fa,
            extra_context="2FA OTP input box did not appear within 25s after Sign In.",
        )
        code_field.wait_for(state="visible", timeout=10000)

    human_delay(1.8, 3.0)

    # Ambil kod OTP dari Gmail
    otp_code = email_handler.wait_for_2fa_code(target_email, timeout_seconds=300, poll_interval=30)
    human_type(code_field, otp_code)
    human_delay(1.2, 3.2)

    try:
        trust_chk = page.locator('input[type="checkbox"], .toggle').first
        if trust_chk.is_visible(timeout=2000):
            trust_chk.check()
    except Exception:
        pass

    enter_code_btn = page.locator('button:has-text("Enter Code"), input[value="Enter Code"]').first
    _organic_move_and_click(page, enter_code_btn, human_delay)

    # Tunggu sehingga tiba di papan pemuka bucket
    try:
        page.wait_for_url("**/b2_buckets.htm*", timeout=25000)
    except Exception:
        vlm_dash = observer.inspect_setup_or_2fa_screen(page, stage_name="STEP03_POST_2FA_DASHBOARD_CHECK")
        if vlm_dash.get("ok") and vlm_dash.get("data", {}).get("page_state") != "B2_BUCKETS_DASHBOARD":
            if enter_code_btn.is_visible(timeout=1500):
                _organic_move_and_click(page, enter_code_btn, human_delay)
        page.wait_for_url("**/b2_buckets.htm*", timeout=15000)

    human_delay(2.0, 5.0)
    print("[✓] Berjaya melepasi 2FA dan tiba di Papan Pemuka Buckets!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 Step 03 Login & 2FA Verification")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian modul & advisor VLM/LLM tanpa buka pelayar.")
    args = parser.parse_args()

    if args.dry_run:
        obs = b2_advisor.get_b2_observer()
        print(json.dumps({
            "ok": True,
            "module": "02_b2_step03_login_2fa_v6",
            "mode": "DRY_RUN",
            "observer_enabled": obs.enabled,
            "vlm_dim_px": b2_advisor.VLM_TARGET_DIM_PX,
        }, indent=2, ensure_ascii=False))
