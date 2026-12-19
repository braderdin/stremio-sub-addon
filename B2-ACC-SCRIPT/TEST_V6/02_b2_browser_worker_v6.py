import os
import sys
import time
import json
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

# Pustaka Pelayar
from camoufox.sync_api import Camoufox

# Pengurus Sesi Redis & Bahasa en-US (V6)
b2_session = importlib.import_module("b2_redis_session_v6")
FORCED_BROWSER_LOCALE = b2_session.FORCED_BROWSER_LOCALE

# Import modul tetapan & emel
b2_config = importlib.import_module("00_b2_config")
B2_PASSWORD = b2_config.B2_PASSWORD
TEMP_DIR = b2_config.TEMP_DIR

# Sokongan import fleksibel untuk pengendali emel
try:
    email_handler = importlib.import_module("01_b2_email_handler_v2test")
except ModuleNotFoundError:
    email_handler = importlib.import_module("01_b2_email_handler")

# Import langkah-langkah kerja (Step 1 versi V6, Step 2-5 versi sedia ada)
step01 = importlib.import_module("02_b2_step01_signup_v6")
step02 = importlib.import_module("02_b2_step02_setup")
step03 = importlib.import_module("02_b2_step03_login_2fa")
step04 = importlib.import_module("02_b2_step04_bucket_cors")
step05 = importlib.import_module("02_b2_step05_app_keys")


# -------------------------------------------------------------
# Fungsi Bantuan Asal + Ritme Manusiawi (Delay 3-6s & Silap Taip)
# -------------------------------------------------------------
_QWERTY_NEIGHBORS_W = {
    "a": "sqw", "b": "vgn", "c": "xdf", "d": "ser", "e": "wrd",
    "f": "drt", "g": "fty", "h": "gyu", "i": "uok", "j": "hui",
    "k": "jlo", "l": "kop", "m": "njk", "n": "bmj", "o": "ipl",
    "p": "ol", "q": "wa", "r": "etf", "s": "awd", "t": "ryg",
    "u": "yij", "v": "cfg", "w": "qes", "x": "zsd", "y": "tuh",
    "z": "asx", "0": "9o", "1": "2q", "2": "13", "3": "24",
    "4": "35", "5": "46", "6": "57", "7": "68", "8": "79", "9": "80",
}


def human_delay(min_s: float = 3.0, max_s: float = 6.0):
    time.sleep(random.uniform(min_s, max_s))


def human_type(locator, text: str):
    try:
        box = locator.bounding_box()
        if box and box.get("width", 0) > 0:
            tx = box["x"] + box["width"] * random.uniform(0.3, 0.7)
            ty = box["y"] + box["height"] * random.uniform(0.3, 0.7)
            locator.page.mouse.move(tx + random.uniform(-45, 45), ty + random.uniform(-30, 30), steps=random.randint(12, 20))
            time.sleep(random.uniform(0.25, 0.55))
            locator.page.mouse.move(tx, ty, steps=random.randint(10, 16))
    except Exception:
        pass

    human_delay(3.0, 6.0)
    locator.click()
    human_delay(3.0, 6.0)

    eligible = [i for i, ch in enumerate(text) if ch.lower() in _QWERTY_NEIGHBORS_W and 1 <= i < len(text) - 1]
    typo_indices = set(random.sample(eligible, 1)) if eligible else set()

    for idx, ch in enumerate(text):
        if idx in typo_indices:
            wrong_ch = random.choice(_QWERTY_NEIGHBORS_W[ch.lower()])
            if ch.isupper():
                wrong_ch = wrong_ch.upper()
            locator.type(wrong_ch, delay=random.randint(120, 220))
            time.sleep(random.uniform(0.45, 0.9))
            locator.press("Backspace")
            time.sleep(random.uniform(0.25, 0.5))
        locator.type(ch, delay=random.randint(120, 240))

    human_delay(3.0, 6.0)


def resolve_cloudflare_turnstile(page, max_retries: int = 20):
    for _ in range(max_retries):
        page.wait_for_timeout(2000)
        try:
            for frame in page.frames:
                if "challenges.cloudflare.com" in frame.url or "turnstile" in frame.url:
                    chk = frame.query_selector("input[type=checkbox], .ctp-checkbox-label, #challenge-stage")
                    if chk:
                        chk.click()
                        page.wait_for_timeout(2500)

            content = page.content().lower()
            if "just a moment" not in content and "attention required" not in content:
                break
        except Exception:
            continue


def dump_page_diagnostics(page, acc_idx: int):
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    try:
        html_file = TEMP_DIR / f"page_dump_acc_{acc_idx}.html"
        html_file.write_text(page.content(), encoding="utf-8")
        print(f"[🔍] Fail HTML diagnostik disimpan di: {html_file}")
    except Exception as e:
        print(f"[!] Gagal simpan HTML: {e}")

    try:
        dump_data = {"url": page.url, "title": page.title(), "frames": []}
        for idx, frame in enumerate(page.frames):
            try:
                elements = frame.evaluate("""() => {
                    return Array.from(document.querySelectorAll('input, button, form, iframe, a')).map(el => ({
                        tag: el.tagName.toLowerCase(),
                        type: el.getAttribute('type') || null,
                        name: el.getAttribute('name') || null,
                        id: el.getAttribute('id') || null,
                        placeholder: el.getAttribute('placeholder') || null,
                        text: (el.innerText || el.value || '').trim().slice(0, 100),
                        classes: el.className || null
                    }));
                }""")
                dump_data["frames"].append({"frame_index": idx, "frame_url": frame.url, "elements": elements})
            except Exception as fe:
                dump_data["frames"].append({"frame_index": idx, "error": str(fe)})

        json_file = TEMP_DIR / f"dom_structure_acc_{acc_idx}.json"
        with open(json_file, "w", encoding="utf-8") as jf:
            json.dump(dump_data, jf, indent=2, ensure_ascii=False)
        print(f"[🔍] Struktur DOM JSON disimpan di: {json_file}")
    except Exception as e:
        print(f"[!] Gagal simpan JSON diagnostik: {e}")


# -------------------------------------------------------------
# Aliran Utama Pengendali Akaun (process_b2_account - V6)
# -------------------------------------------------------------
def process_b2_account(acc_data: dict) -> dict:
    target_email = acc_data["email"]
    bucket_name = acc_data["bucket_name"]
    key_name = acc_data["key_name"]
    acc_idx = acc_data["index"]

    saved_state = b2_session.load_b2_session_from_redis()

    with Camoufox(
        headless=False,
        os="windows",
        geoip=True,
        locale=FORCED_BROWSER_LOCALE,
        humanize=True,
        block_webrtc=True,
        i_know_what_im_doing=True,
    ) as browser:
        context_kwargs = {
            "locale": FORCED_BROWSER_LOCALE,
            "extra_http_headers": {"Accept-Language": "en-US,en;q=0.9"},
        }
        if saved_state:
            context_kwargs["storage_state"] = saved_state

        context = browser.new_context(**context_kwargs)
        b2_session.inject_b2_session_scripts(context, saved_state)
        page = context.new_page()

        try:
            # -------------------------------------------------------------
            # [V6: SEMAK KUKI LAMA & AUTO LOG OUT SEBELUM PENDAFTARAN BAHARU]
            # -------------------------------------------------------------
            if saved_state:
                b2_session.ensure_logged_out_before_signup(page, context, human_delay)

            # -------------------------------------------------------------
            # LOGIK RESUME PINTAR (Jika akaun sudah dicipta sebelum ini)
            # -------------------------------------------------------------
            page.goto("https://secure.backblaze.com/user_signin.htm", wait_until="load", timeout=25000)
            human_delay(1.5, 5.5)

            email_field = page.locator('#email-field, input[name="email-field"]').first
            is_existing_account = False

            if acc_idx == 1 and email_field.is_visible():
                print(f"[✓] Mengesan Akaun 1 ({target_email}) telah wujud. Melangkau Langkah 1 & 2...")
                is_existing_account = True

            if not is_existing_account:
                # LANGKAH 1 (V6): Papar emel & pantau pautan pengaktifan semasa di laman tunggu
                activation_link = step01.run_step01(
                    page, target_email, email_handler, human_delay, human_type, resolve_cloudflare_turnstile
                )

                # LANGKAH 2: Kata Laluan, Region US West & Persetujuan Terma
                print("\n---> [LANGKAH 2] Konfigurasi Kata Laluan & Wilayah...")
                step02.run_step02(
                    page, activation_link, B2_PASSWORD, human_delay, human_type, resolve_cloudflare_turnstile
                )

            # LANGKAH 3: Log Masuk & Kod 2FA
            print("\n---> [LANGKAH 3] Log Masuk & Kod Pengesahan 2FA...")
            step03.run_step03(
                page, target_email, B2_PASSWORD, email_handler, human_delay, human_type, resolve_cloudflare_turnstile
            )

            # -------------------------------------------------------------
            # [V6: SIMPAN KUKI & DATA PELAYAR KEKAL SELEPAS LOGIN & 2FA]
            # -------------------------------------------------------------
            print("\n---> [V6 REDIS] Mengeksport & menyimpan kuki + data pelayar selepas pengesahan 2FA...")
            fresh_state = b2_session.export_b2_browser_state(context, page)
            b2_session.save_b2_session_to_redis(
                fresh_state,
                account_email=target_email,
                stage_label="POST_2FA_VERIFIED",
            )

            # LANGKAH 4: Cipta Private Bucket & Tetapkan CORS
            print("\n---> [LANGKAH 4] Cipta Bucket & Aturan CORS...")
            bucket_id, endpoint = step04.run_step04(
                page, bucket_name, human_delay, human_type
            )

            # LANGKAH 5: Jana Kunci Aplikasi & Ambil Kredensial
            print("\n---> [LANGKAH 5] Menjana Kunci Aplikasi (Application Keys)...")
            key_id, app_key = step05.run_step05(
                page, key_name, human_delay, human_type
            )

            print(f"\n[🎉] TAHNIAH! Akaun [{acc_idx}] {target_email} selesai 100%!")

            return {
                "index": acc_idx,
                "email": target_email,
                "B2_KEY_ID": key_id,
                "B2_APP_KEY": app_key,
                "B2_BUCKET_NAME": bucket_name,
                "B2_BUCKET_ID": bucket_id,
                "B2_S3_API_ENDPOINT": endpoint,
                "B2_KEY_NAME": key_name
            }

        except Exception as err:
            err_img = TEMP_DIR / f"crash_acc_{acc_idx}.png"
            try:
                page.screenshot(path=str(err_img), full_page=True)
                print(f"[!] Ralat berlaku. Paparan skrin disimpan di: {err_img}")
            except Exception:
                pass
            dump_page_diagnostics(page, acc_idx)
            raise err

        finally:
            try:
                page.close()
                context.close()
            except Exception:
                pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 Browser Worker")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian import & konfigurasi V6 tanpa membuka pelayar.")
    args = parser.parse_args()

    if args.dry_run:
        st = b2_session.load_b2_session_from_redis()
        print(json.dumps({
            "ok": True,
            "module": "02_b2_browser_worker_v6",
            "mode": "DRY_RUN",
            "forced_locale": FORCED_BROWSER_LOCALE,
            "redis_key": b2_session.REDIS_B2_SESSION_KEY,
            "saved_session_exists": bool(st),
            "saved_cookies_count": len(st.get("cookies") or []) if isinstance(st, dict) else 0,
            "steps_imported": [
                step01.__name__,
                step02.__name__,
                step03.__name__,
                step04.__name__,
                step05.__name__,
            ],
        }, indent=2, ensure_ascii=False))
