import os
import sys
import time
import json
import asyncio
import random
import argparse
import importlib
import tempfile
import urllib.request
from pathlib import Path

# -------------------------------------------------------------
# Penyelarasan Laluan Direktori (sys.path)
# -------------------------------------------------------------
CURRENT_DIR = Path(__file__).resolve().parent           # .../B2-ACC-SCRIPT/TEST_A1
PARENT_DIR = CURRENT_DIR.parent                         # .../B2-ACC-SCRIPT
ROOT_DIR = PARENT_DIR.parent                            # .../stremio-sub-addon
TEST_DIR = PARENT_DIR / "TEST"

for p in [str(CURRENT_DIR), str(PARENT_DIR), str(ROOT_DIR), str(TEST_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

# Kebergantungan Pengecaman Audio Asal V2
import pydub
import speech_recognition

# Enjin Pelayar Stealth Camoufox
from camoufox.sync_api import Camoufox  # pyright: ignore[reportMissingImports]
from X00_llm_client_a1 import llm_get_selector_sync
from X00_llm_client_a1 import llm_agent
from X00_llm_client_a1 import capture_axtree

# Import Redis Session Manager (A1 version)
b2_session = importlib.import_module("X08_redis_session_a1")
FORCED_BROWSER_LOCALE = b2_session.FORCED_BROWSER_LOCALE

# Import VLM/LLM Advisor (A1 version)
b2_advisor = importlib.import_module("X09_vlm_llm_advisor_a1")

# Import Camoufox cookie seed (A1 version)
camoufox_seed = importlib.import_module("X12_camoufox_cookie_seed_a1")



def solve_captcha_target(page, target_mode: str = "signup", max_attempts: int = 4) -> bool:
    """
    V7 CAPTCHA Solver dengan Smart LLM Fallback:
    - Percubaan 1: V7 legacy solver (audio STT + VLM verify)
    - Jika percubaan 1 gagal: Gunakan LLM DOM planner untuk lapisan seterusnya
    - Setiap klik CAPTCHA ada delay dinamik 1-3 saat
    - VLM dipanggil sequential dengan delay yang mencukupi
    """
    print(f"[*] [SMART CAPTCHA] Menangani cabaran mod: {target_mode.upper()}...")

    # Try V7 legacy solver for FIRST ATTEMPT only
    try:
        result = _solve_captcha_v7_legacy(page, target_mode, max_attempts=1)
        if result:
            return True
        print("[!] Percubaan pertama V7 gagal, beralih ke Smart LLM Fallback untuk lapisan seterusnya...")
    except Exception as e:
        print(f"[!] V7 solver exception pada percubaan pertama, beralih ke LLM: {e}")

    # Smart LLM DOM Fallback untuk lapisan captcha yang tinggal
    try:
        return solve_captcha_with_llm_dom(page, target_mode, max_attempts - 1)
    except Exception as e:
        print(f"[!] LLM DOM fallback failed: {e}")
        return False


def _solve_captcha_v7_legacy(page, target_mode: str = "signup", max_attempts: int = 4) -> bool:
    """
    V7 Legacy CAPTCHA Solver (proven working from TEST_V7):
    Audio STT + VLM verification + smart delays
    """
    print(f"[*] [V7 CAPTCHA] Menangani cabaran mod: {target_mode.upper()}...")

    for attempt in range(1, max_attempts + 1):
        print(f"[*] Percubaan penyelesaian #{attempt}/{max_attempts}...")

        # 1. Kenal pasti anchor frame yang sepadan
        anchor_frame = None
        for frame in page.frames:
            f_url = frame.url.lower()
            if "recaptcha" in f_url and "anchor" in f_url and "size=invisible" not in f_url:
                if target_mode == "signup" and "sa=signup" in f_url:
                    anchor_frame = frame
                    break
                elif target_mode == "gate" and ("sa=login" in f_url or "sa=signup" not in f_url):
                    anchor_frame = frame
                    break

        if not anchor_frame:
            for frame in page.frames:
                f_url = frame.url.lower()
                if "recaptcha" in f_url and "anchor" in f_url and "size=invisible" not in f_url:
                    anchor_frame = frame
                    break

        # 2. Klik kotak semakan anchor hanya jika pop-up cabaran belum terbuka
        if anchor_frame and not _is_captcha_popup_visible_dom(page):
            try:
                chk = anchor_frame.locator("#recaptcha-anchor, .recaptcha-checkbox").first
                if chk.is_visible(timeout=2500):
                    if chk.get_attribute("aria-checked") != "true":
                        print(f"[*] Mengklik kotak semak Captcha ({target_mode})...")
                        chk.click(force=True)
                        captcha_click_delay(1.5, 3.0)

                    if chk.get_attribute("aria-checked") == "true":
                        print(f"[✓] Kotak semak {target_mode} disahkan hijau!")
                        token = get_recaptcha_token(page)
                        apply_recaptcha_token_to_page(page, token)
                        return True
            except Exception:
                pass

        token = get_recaptcha_token(page)
        if token and not _is_captcha_popup_visible_dom(page):
            apply_recaptcha_token_to_page(page, token)
            return True

        # 3. Cari bframe cabaran (ikon fon kepala / gambar)
        bframe = None
        for _ in range(6):
            for frame in page.frames:
                f_url = frame.url.lower()
                if "recaptcha" in f_url and "bframe" in f_url:
                    bframe = frame
                    break
            if bframe:
                break
            page.wait_for_timeout(1500)

        if not bframe:
            if _verify_captcha_cleared_with_vlm(page, target_mode, attempt):
                return True
            continue

        # 4. Mekanisme Pintar: Simulasi klik 1-4 gambar dahulu sebelum ikon telinga
        try:
            resp_input = bframe.locator("#audio-response").first
            audio_already_open = False
            try:
                audio_already_open = resp_input.is_visible(timeout=800)
            except Exception:
                audio_already_open = False

            if not audio_already_open:
                tiles = bframe.locator("td.rc-imageselect-tile")
                tile_count = tiles.count()
                if tile_count > 0:
                    pick_n = min(tile_count, random.randint(1, 4))
                    chosen_tiles = random.sample(range(tile_count), pick_n)
                    print(f"[*] Pop-up gambar dikesan — buat-buat klik {pick_n} petak gambar (tanpa Verify)...")
                    for t_idx in chosen_tiles:
                        try:
                            t_loc = tiles.nth(t_idx)
                            if t_loc.is_visible(timeout=1000):
                                t_loc.click(force=True)
                                captcha_click_delay(0.35, 0.85)
                        except Exception:
                            continue
                    # HANYA selepas klik gambar (solve sebenar) baru delay 1-3 saat
                    print("[*] Menunggu 1-3 saat selepas klik gambar sebelum klik ikon telinga (audio)...")
                    captcha_click_delay(1.0, 3.0)

                audio_btn = bframe.locator("#recaptcha-audio-button").first
                if audio_btn.is_visible(timeout=5000):
                    print("[*] Menekan butang audio reCAPTCHA (ikon fon kepala)...")
                    audio_btn.click(force=True)
                    captcha_click_delay(1.0, 3.0)

            dos_err = bframe.locator(".rc-doscaptcha-header, .rc-audiochallenge-error-message").first
            if dos_err.is_visible(timeout=1500):
                print("[!] Google mengehadkan audio ('automated queries'). Bertenang seketika...")
                captcha_click_delay(5.0, 8.0)
                reload_btn = bframe.locator("#recaptcha-reload-button").first
                if reload_btn.is_visible(timeout=2000):
                    reload_btn.click(force=True)
                    captcha_click_delay(1.5, 3.0)
                continue

            # 5. Tunggu 1-3 saat sebelum muat turun audio MP3
            print("[*] Menunggu 1-3 saat sebelum memuat turun audio...")
            captcha_click_delay(1.0, 3.0)

            audio_url = None
            audio_el = bframe.locator(".rc-audiochallenge-tdownload-link, a[href*='payload/audio.mp3'], a[href*='audio']").first
            if audio_el.is_visible(timeout=4000):
                audio_url = audio_el.get_attribute("href")
            else:
                audio_src = bframe.locator("audio#player, #audio-source").first
                if audio_src.count() > 0:
                    audio_url = audio_src.get_attribute("src")

            if audio_url:
                print("[+] Memuat turun audio MP3 dan menukar ke format WAV...")
                temp_dir = tempfile.gettempdir()
                mp3_file = os.path.join(temp_dir, f"cap_{random.randint(1000, 9999)}.mp3")
                wav_file = os.path.join(temp_dir, f"cap_{random.randint(1000, 9999)}.wav")

                try:
                    req = urllib.request.Request(
                        audio_url,
                        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
                    )
                    with urllib.request.urlopen(req) as resp, open(mp3_file, "wb") as f_out:
                        f_out.write(resp.read())

                    sound = pydub.AudioSegment.from_mp3(mp3_file)
                    sound.export(wav_file, format="wav")

                    recognizer = speech_recognition.Recognizer()
                    with speech_recognition.AudioFile(wav_file) as src:
                        audio_data = recognizer.record(src)
                        transcribed_text = recognizer.recognize_google(audio_data)  # type: ignore[attr-defined]

                    print(f"[✓] Teks audio berjaya dikesan: '{transcribed_text}'")

                    # 6. Tunggu 1-3 saat lagi sebelum menaip & Verify
                    print("[*] Menunggu 1-3 saat sebelum menaip jawapan audio...")
                    captcha_click_delay(1.0, 3.0)

                    resp_input = bframe.locator("#audio-response").first
                    if resp_input.is_visible(timeout=3000):
                        resp_input.fill(transcribed_text)
                        captcha_click_delay(0.8, 1.8)
                        bframe.locator("#recaptcha-verify-button").first.click(force=True)
                        captcha_click_delay(1.5, 2.5)

                        # [EDGE FIX] Tunggu 2-4 saat untuk reCAPTCHA proses token & tutup popup SEBELUM VLM snapshot
                        captcha_click_delay(2.0, 4.0)

                        # [EDGE FIX] Wait eksplisit untuk bframe audio hilang dari DOM (maks 5 saat)
                        for _ in range(10):
                            if not _is_captcha_popup_visible_dom(page):
                                break
                            time.sleep(0.5)

                        # 7. Terus snapshot & teliti guna VLM: jika sudah hilang, berhenti serta-merta
                        if _verify_captcha_cleared_with_vlm(page, target_mode, attempt):
                            return True
                finally:
                    if os.path.exists(mp3_file):
                        os.remove(mp3_file)
                    if os.path.exists(wav_file):
                        os.remove(wav_file)
        except Exception as ae:
            print(f"[*] Info percubaan audio: {ae}")

        # Semakan VLM akhir pusingan sebelum memulakan percubaan seterusnya
        if _verify_captcha_cleared_with_vlm(page, target_mode, attempt):
            return True

    return False

def human_delay(min_s: float = 1.5, max_s: float = 4.5):
    time.sleep(random.uniform(min_s, max_s))


def captcha_click_delay(min_s: float = 1.0, max_s: float = 3.0):
    """Delay dinamik 1-3 saat untuk semua klik CAPTCHA - elak bertembung dalam step yang sama."""
    time.sleep(random.uniform(min_s, max_s))


def robust_human_type(locator, page, text: str):
    """
    Menaip emel mengikut ritme manusiawi dan mencetuskan acara DOM penuh
    bagi menghapuskan ralat merah 'Please enter a valid email address'.
    """
    locator.scroll_into_view_if_needed()
    locator.click()
    human_delay(0.8, 2.5)

    # Kosongkan medan input terlebih dahulu
    locator.fill("")
    time.sleep(0.5)

    # Taip satu persatu aksara
    locator.press_sequentially(text, delay=random.randint(110, 200))
    human_delay(1.0, 2.8)

    # Semak sekiranya ada aksara tertinggal
    if locator.input_value() != text:
        print(f"[!] Emel tidak lengkap. Mengisi semula nilai tepat: {text}")
        locator.fill(text)
        human_delay(1.0, 3.0)

    # Cetuskan event agar validasi borang React Backblaze mengiktiraf emel
    try:
        locator.dispatch_event("input")
        locator.dispatch_event("change")
        locator.press("Tab")
    except Exception:
        pass
    human_delay(1.0, 3.5)

    # Semak jika amaran merah masih wujud
    err_notice = page.locator("text=/Please enter a valid email address/i").first
    try:
        if err_notice.is_visible(timeout=1000):
            print("[!] Ralat merah dikesan. Memaksa pengemaskinian status borang...")
            locator.fill(text)
            locator.dispatch_event("input")
            locator.dispatch_event("change")
            locator.press("Tab")
            human_delay(1.0, 3.5)
    except Exception:
        pass


# -------------------------------------------------------------
# Sistem Pengekstrakan & Suntikan Token reCAPTCHA V2
# -------------------------------------------------------------
def get_recaptcha_token(page) -> str:
    """Mengambil token g-recaptcha-response dari DOM."""
    try:
        return page.evaluate("""() => {
            const el = document.querySelector('#emailRecaptcha textarea[name="g-recaptcha-response"]')
                       || document.querySelector('textarea[name="g-recaptcha-response"]')
                       || document.getElementById('g-recaptcha-response');
            return el ? el.value : '';
        }""")
    except Exception:
        return ""


def apply_recaptcha_token_to_page(page, token: str):
    """Menghantar token kepada sistem Backblaze mengikut jenis halangan."""
    if not token:
        return

    print(f"[✓] Token reCAPTCHA diperoleh: {token[:25]}...")
    page_title = page.title().lower()
    page_html = page.content().lower()

    if "security check" in page_title or "not so fast" in page_html:
        print("[✓] Menghantar token pengesahan onSubmit ke Backblaze...")
        page.evaluate("token => { if (typeof onSubmit === 'function') onSubmit(token); }", token)
        human_delay(3.0, 5.0)
    else:
        print("[✓] Menyuntik token ke dalam window.emailFormIframe...")
        page.evaluate("""token => {
            if (window.emailFormIframe && typeof window.emailFormIframe.updateProps === 'function') {
                window.emailFormIframe.updateProps({ fieldValues: { formCaptchaToken: token } });
            }
        }""", token)
        human_delay(3.0, 5.0)


def resolve_cloudflare_turnstile(page, max_retries: int = 15):
    """Pemeriksaan dan klik cabaran Cloudflare Turnstile."""
    for _ in range(max_retries):
        try:
            for frame in page.frames:
                if "challenges.cloudflare.com" in frame.url or "turnstile" in frame.url:
                    chk = frame.query_selector("input[type=checkbox], .ctp-checkbox-label, #challenge-stage")
                    if chk:
                        print("[*] Mengklik cabaran Cloudflare Turnstile...")
                        chk.click()
                        page.wait_for_timeout(3000)

            content = page.content().lower()
            if "just a moment" not in content and "attention required" not in content:
                break
        except Exception:
            pass
        page.wait_for_timeout(3000)


# -------------------------------------------------------------
# Enjin Automatik Pengecaman Suara Pintar + Pengesan VLM 512px
# -------------------------------------------------------------
def _is_captcha_popup_visible_dom(page) -> bool:
    """Menyemak secara pantas sama ada bframe cabaran gambar/audio masih terbuka pada DOM."""
    for frame in page.frames:
        f_url = (frame.url or "").lower()
        if "recaptcha" in f_url and "bframe" in f_url:
            try:
                is_open = frame.evaluate(
                    """() => {
                        const sels = ['#audio-response', '.rc-audiochallenge', '#rc-imageselect', '.rc-doscaptcha-header'];
                        for (const s of sels) {
                            const el = document.querySelector(s);
                            if (el) {
                                const st = window.getComputedStyle(el);
                                const r = el.getBoundingClientRect();
                                if (st.display !== 'none' && st.visibility !== 'hidden' && r.width > 10 && r.height > 10) {
                                    return true;
                                }
                            }
                        }
                        return false;
                    }"""
                )
                if is_open:
                    return True
            except Exception:
                continue
    return False


def _verify_captcha_cleared_with_vlm(page, target_mode: str, attempt: int) -> bool:
    """
    Mengambil snapshot selepas penyelesaian audio dan menelitinya dengan VLM 512px.
    Memulangkan True jika pop-up Captcha sudah hilang/selesai (tidak perlu ulang percubaan).
    Termasuk retry logic untuk false positive CAPTCHA_AUDIO_OPEN (Edge timing issue).
    """
    token = get_recaptcha_token(page)
    dom_popup_open = _is_captcha_popup_visible_dom(page)

    if token and not dom_popup_open:
        apply_recaptcha_token_to_page(page, token)
        return True

    # [EDGE FIX] Wait eksplisit untuk bframe audio benar-benar hilang dari DOM (maks 8 saat)
    # sebelum panggil VLM - elak snapshot ambil semasa popup masih dalam transisi
    for _ in range(16):
        if not _is_captcha_popup_visible_dom(page):
            break
        time.sleep(0.5)
    
    # [CRITICAL] Tambah delay 2-4 saat SEBELUM panggil VLM untuk elak engine jem
    captcha_click_delay(2.0, 4.0)
    
    # Re-check DOM after wait
    dom_popup_open = _is_captcha_popup_visible_dom(page)
    if token and not dom_popup_open:
        apply_recaptcha_token_to_page(page, token)
        return True

    try:
        observer = b2_advisor.get_b2_observer()
        if observer.enabled:
            vlm_res = observer.inspect_captcha_screen(
                page,
                context_note=f"mode={target_mode}, post_audio_attempt={attempt}"
            )
            if vlm_res.get("ok"):
                v_data = vlm_res.get("data") or {}
                p_state = str(v_data.get("page_state") or "").upper()
                cap_vis = v_data.get("captcha_visible")
                ch_mode = str(v_data.get("challenge_mode") or "").upper()

                if (
                    p_state == "CAPTCHA_SOLVED_OR_CLEAR"
                    or cap_vis is False
                    or (ch_mode == "NONE" and not dom_popup_open)
                ):
                    print(f"[✓] [VLM CAPTCHA] Pop-up disahkan sudah hilang/selesai selepas cubaan #{attempt}!")
                    if token:
                        apply_recaptcha_token_to_page(page, token)
                    return True

                # [EDGE FIX] Retry logic untuk false positive CAPTCHA_AUDIO_OPEN
                # Jika token wujud, DOM popup tertutup, tapi VLM nampak state lama
                if p_state == "CAPTCHA_AUDIO_OPEN" and token and not dom_popup_open:
                    print(f"[⚠] [EDGE FIX] False positive CAPTCHA_AUDIO_OPEN dikesan - token ada, DOM bersih. Retry VLM sekali...")
                    # Tunggu 2-3 saat untuk state stabil sebelum retry VLM
                    captcha_click_delay(2.0, 3.0)
                    vlm_res2 = observer.inspect_captcha_screen(
                        page,
                        context_note=f"mode={target_mode}, post_audio_attempt={attempt}, retry_after_false_positive"
                    )
                    if vlm_res2.get("ok"):
                        v_data2 = vlm_res2.get("data") or {}
                        p_state2 = str(v_data2.get("page_state") or "").upper()
                        cap_vis2 = v_data2.get("captcha_visible")
                        ch_mode2 = str(v_data2.get("challenge_mode") or "").upper()
                        dom_popup_open2 = _is_captcha_popup_visible_dom(page)
                        
                        if (
                            p_state2 == "CAPTCHA_SOLVED_OR_CLEAR"
                            or cap_vis2 is False
                            or (ch_mode2 == "NONE" and not dom_popup_open2)
                        ):
                            print(f"[✓] [VLM CAPTCHA RETRY] Pop-up disahkan hilang pada retry kedua!")
                            if token:
                                apply_recaptcha_token_to_page(page, token)
                            return True

                print(f"[!] [VLM CAPTCHA] Pop-up susulan masih dikesan (state={p_state}, mode={ch_mode}). Meneruskan...")
                return False
    except Exception as v_exc:
        print(f"[*] Info semakan VLM Captcha: {v_exc}")

    return bool(token and not dom_popup_open)

# ================= LLM AUDIO CAPTCHA PLANNER =================

# ================= SMART LLM DOM CAPTCHA FALLBACK =================
def solve_captcha_with_llm_dom(page, target_mode: str = "signup", max_attempts: int = 4) -> bool:
    """
    Smart LLM DOM-based CAPTCHA Solver (Fallback).
    Uses VLM visual report + AXTree + LLM planner to decide actions.
    Setiap klik CAPTCHA ada delay dinamik 1-3 saat, VLM sequential dengan delay.
    """
    print(f"[*] [LLM DOM CAPTCHA] Menangani cabaran mod: {target_mode.upper()} (smart fallback)...")

    for attempt in range(1, max_attempts + 1):
        print(f"[*] Percubaan penyelesaian LLM DOM #{attempt}/{max_attempts}...")

        # 1. Get VLM visual report dengan delay sebelum panggil
        observer = b2_advisor.get_b2_observer()
        vlm_report = {"ok": False, "data": {}}
        if observer.enabled:
            # Delay sebelum VLM untuk elak engine jem
            captcha_click_delay(1.0, 2.0)
            vlm_report = observer.inspect_captcha_screen(
                page,
                context_note=f"mode={target_mode}, attempt={attempt}, fallback=llm_dom"
            )

        # 2. Capture AXTree for DOM context
        ax_tree = capture_axtree(page, max_nodes=150)
        if not ax_tree:
            print("[!] AXTree capture failed, waiting...")
            captcha_click_delay(2.0, 4.0)
            continue

        # 3. Ask LLM for next action using captcha_planner prompt
        try:
            import json
            ax_tree_json = json.dumps(ax_tree, ensure_ascii=False)
            vlm_report_json = json.dumps(vlm_report, ensure_ascii=False)

            result, _ = llm_agent("captcha_planner",
                target_mode=target_mode,
                attempt=attempt,
                max_attempts=max_attempts,
                vlm_report_json=vlm_report_json,
                ax_tree_json=ax_tree_json,
            )

            action = result.get("action", "wait")
            selector = result.get("selector")
            value = result.get("value")
            reason = result.get("reason", "")
            confidence = result.get("confidence", 0.0)

            print(f"[🤖 LLM DOM] Action: {action} | Selector: {selector} | Confidence: {confidence:.2f} | Reason: {reason}")

            # 4. Execute action
            if action == "done":
                print("[🤖 LLM DOM] LLM menasihatkan CAPTCHA selesai.")
                break

            success = _execute_llm_dom_action(page, action, selector or "", value or "", target_mode)
            if not success:
                print(f"[!] LLM DOM action '{action}' failed, retrying...")
                captcha_click_delay(2.0, 4.0)
                continue

            # Delay selepas action sebelum verify VLM
            captcha_click_delay(2.0, 4.0)

            # 5. Verify with VLM (sudah ada delay dalam _verify_captcha_cleared_with_vlm)
            if _verify_captcha_cleared_with_vlm(page, target_mode, attempt):
                print(f"[✓] [LLM DOM CAPTCHA] Berjaya disahkan selesai pada cubaan #{attempt}")
                return True

        except Exception as e:
            print(f"[!] LLM DOM planner error: {e}")
            captcha_click_delay(2.0, 4.0)

    return False


def _execute_llm_dom_action(page, action: str, selector: str, value: str, target_mode: str) -> bool:
    """Execute CAPTCHA action suggested by LLM DOM planner. Semua klik CAPTCHA guna captcha_click_delay."""
    try:
        # Find bframe for CAPTCHA actions
        bframe = None
        for frame in page.frames:
            f_url = frame.url.lower()
            if "recaptcha" in f_url and "bframe" in f_url:
                bframe = frame
                break
        
        target_frame = bframe if bframe else page

        if action == "click_checkbox" and selector:
            loc = target_frame.locator(selector).first
            if loc.is_visible(timeout=3000):
                if loc.get_attribute("aria-checked") != "true":
                    loc.click(force=True)
                    captcha_click_delay(1.5, 3.0)
                return True

        elif action == "click_audio_button" and selector:
            loc = target_frame.locator(selector).first
            if loc.is_visible(timeout=5000):
                loc.click(force=True)
                captcha_click_delay(1.0, 3.0)
                return True

        elif action == "click_image_tile" and selector:
            tiles = target_frame.locator(selector)
            tile_count = tiles.count()
            if tile_count > 0:
                pick_n = min(tile_count, random.randint(1, 3))
                chosen = random.sample(range(tile_count), pick_n)
                for t_idx in chosen:
                    try:
                        tiles.nth(t_idx).click(force=True)
                        captcha_click_delay(0.35, 0.85)
                    except Exception:
                        continue
                captcha_click_delay(1.0, 3.0)
                return True

        elif action == "download_audio" and selector:
            loc = target_frame.locator(selector).first
            if loc.is_visible(timeout=4000):
                href = loc.get_attribute("href")
                if href:
                    # Download and transcribe audio
                    print("[+] Memuat turun audio MP3 dan menukar ke format WAV...")
                    temp_dir = tempfile.gettempdir()
                    mp3_file = os.path.join(temp_dir, f"cap_{random.randint(1000, 9999)}.mp3")
                    wav_file = os.path.join(temp_dir, f"cap_{random.randint(1000, 9999)}.wav")
                    try:
                        req = urllib.request.Request(
                            href,
                            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
                        )
                        with urllib.request.urlopen(req) as resp, open(mp3_file, "wb") as f_out:
                            f_out.write(resp.read())
                        sound = pydub.AudioSegment.from_mp3(mp3_file)
                        sound.export(wav_file, format="wav")
                        recognizer = speech_recognition.Recognizer()
                        with speech_recognition.AudioFile(wav_file) as src:
                            audio_data = recognizer.record(src)
                            transcribed_text = recognizer.recognize_google(audio_data)  # type: ignore[attr-defined]
                        print(f"[✓] Teks audio berjaya dikesan: '{transcribed_text}'")
                        # Store for next action
                        return True
                    finally:
                        if os.path.exists(mp3_file): os.remove(mp3_file)
                        if os.path.exists(wav_file): os.remove(wav_file)

        elif action == "transcribe_and_fill" and value:
            resp_input = target_frame.locator("#audio-response").first
            if resp_input.is_visible(timeout=3000):
                resp_input.fill(value)
                captcha_click_delay(0.8, 1.8)
                target_frame.locator("#recaptcha-verify-button").first.click(force=True)
                captcha_click_delay(1.5, 2.5)
                return True

        elif action == "click_verify" and selector:
            loc = target_frame.locator(selector).first
            if loc.is_visible(timeout=3000):
                loc.click(force=True)
                captcha_click_delay(1.5, 2.5)
                return True

        elif action == "click_reload" and selector:
            loc = target_frame.locator(selector).first
            if loc.is_visible(timeout=3000):
                loc.click(force=True)
                captcha_click_delay(1.5, 3.0)
                return True

        elif action == "wait":
            captcha_click_delay(2.0, 4.0)
            return True

    except Exception as e:
        print(f"[!] LLM DOM action execution failed: {e}")
    return False

def run_step01_chromium(target_email: str) -> bool:
    """
    Pelayar 1 (Enjin Camoufox Stealth V6):
    - Bersaiz kemas 1280x720, dikunci locale='en-US' supaya bahasa tidak berubah.
    - Pada larian ulangan, memuatkan kuki tersimpan daripada Redis & klik Log Out
      terlebih dahulu sebelum memulakan pendaftaran akaun baharu.
    - Menangani Captcha Gerbang (Lapisan 1).
    - Mencari kotak emel & menangani Captcha Sebelum Taip (Lapisan 2).
    - Menaip emel & menangani Captcha Selepas Taip (Lapisan 3).
    - Klik 'Get Started Free' & memantau Captcha sehingga 'sign-up-thank-you' (Lapisan 4).
    - Jeda 10 saat sebelum menutup pelayar secara bersih.
    """
    print("\n" + "=" * 75)
    print("🦊 [PELAYAR 1: CAMOUFOX STEALTH V6] Memulakan Pendaftaran Awal")
    print(f"👉 Sasaran Emel: {target_email} | Bahasa: {FORCED_BROWSER_LOCALE}")
    print("=" * 75)

    saved_state = camoufox_seed.load_camoufox_state_from_redis()
    if saved_state:
        print(f"[✓] [REDIS CAMOUFOX] Memuatkan {len(saved_state.get('cookies') or [])} kuki dari {camoufox_seed.CAMOUFOX_REDIS_KEY}")
    else:
        print(f"[*] [REDIS CAMOUFOX] Tiada kuki tersimpan dalam {camoufox_seed.CAMOUFOX_REDIS_KEY} (mula bersih).")

    with Camoufox(headless=False, geoip=True, locale=FORCED_BROWSER_LOCALE, i_know_what_im_doing=True) as browser:
        context_kwargs = {
            "viewport": {"width": 1280, "height": 720},
            "locale": FORCED_BROWSER_LOCALE,
            "extra_http_headers": {"Accept-Language": "en-US,en;q=0.9"},
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0",
        }
        if saved_state:
            context_kwargs["storage_state"] = saved_state

        context = browser.new_context(**context_kwargs)
        b2_session.inject_b2_session_scripts(context, saved_state)
        page = context.new_page()

        try:
            # -------------------------------------------------------------
            # [LAPISAN 0 (V6): SEMAK KUKI LAMA & AUTO LOG OUT SEBELUM DAFTAR]
            # -------------------------------------------------------------
            if saved_state:
                b2_session.ensure_logged_out_before_signup(page, context, human_delay)

            # -------------------------------------------------------------
            # [LAPISAN 1: PINTU MASUK & KESELAMATAN GERBANG]
            # -------------------------------------------------------------
            target_url = "https://www.backblaze.com/sign-up/cloud-storage?referrer=getstarted"
            print(f"[*] Membuka laman pendaftaran: {target_url}")
            page.goto(target_url, wait_until="load", timeout=60000)
            human_delay(2.5, 4.0)

            resolve_cloudflare_turnstile(page)

            page_title = page.title().lower()
            page_html = page.content().lower()
            if "security check" in page_title or "not so fast" in page_html or page.locator("#captcha-form").count() > 0:
                print("[!] Sekatan 'Security Check' dikesan di pintu masuk!")
                solve_captcha_target(page, target_mode="gate")
                print("[*] Memuat semula laman pendaftaran...")
                page.reload(wait_until="load")
                human_delay(1.5, 4.0)

            # Tutup banner cookie sekiranya muncul
            try:
                cookie_btn = page.locator("#onetrust-accept-btn-handler, button:has-text('Accept All Cookies')").first
                if cookie_btn.is_visible(timeout=2000):
                    print("[*] Menutup banner cookie...")
                    cookie_btn.click()
                    human_delay(1.5, 4.5)
            except Exception:
                pass

            # -------------------------------------------------------------
            # [LAPISAN 2: MENGESAN KOTAK EMEL & SEMAKAN CAPTCHA SEBELUM TAIP]
            # -------------------------------------------------------------
            email_locator = None
            target_frame = page

            # Try LLM-assisted selector first (resilient)
            print("[*] [LLM] Minta selector resilient untuk kotak emel...")
            llm_selector, confidence, reasoning = llm_get_selector_sync(
                page,
                objective="Find the email input field on Backblaze sign-up form",
                context="Backblaze cloud storage sign-up page, need to locate email input field",
                max_nodes=150,
            )
            if llm_selector and confidence > 0.5:
                try:
                    # Try in all frames
                    for frame in page.frames:
                        loc = frame.locator(llm_selector).first
                        if loc.is_visible(timeout=2000):
                            email_locator = loc
                            target_frame = frame
                            print(f"[✓] [LLM] Email field found via selector: {llm_selector} (confidence: {confidence:.2f})")
                            break
                    if email_locator:
                        pass  # success
                except Exception as e:
                    print(f"[!] [LLM] Selector failed, falling back: {e}")

            # Fallback: original hardcoded selectors
            if not email_locator:
                print("[*] [FALLBACK] Mengesan kotak medan emel dengan selector asal...")
                selectors = [
                    'input[type="email"]',
                    'input[name="email"]',
                    'input[id*="email" i]',
                    'input[placeholder*="email" i]'
                ]
                start_search = time.time()
                while time.time() - start_search < 35:
                    for frame in page.frames:
                        for sel in selectors:
                            try:
                                loc = frame.locator(sel).first
                                if loc.is_visible():
                                    email_locator = loc
                                    target_frame = frame
                                    break
                            except Exception:
                                continue
                        if email_locator:
                            break
                    if email_locator:
                        break
                    page.wait_for_timeout(2000)

            if not email_locator:
                raise TimeoutError("Kotak medan emel tidak ditemui pada borang pendaftaran.")

            # Periksa jika captcha sudah aktif sebelum menaip
            if page.locator("#emailRecaptcha").is_visible():
                print("[!] Captcha dikesan aktif sebelum menaip! Menyelesaikan sekarang...")
                solve_captcha_target(page, target_mode="signup")
                human_delay(1.5, 3.5)

            print(f"[✓] Kotak emel ditemui! Menaip sasaran: {target_email}")
            robust_human_type(email_locator, page, target_email)

            # -------------------------------------------------------------
            # [LAPISAN 3: SEMAKAN CAPTCHA SEBELUM MENEKAN BUTANG (PRE-SUBMIT)]
            # -------------------------------------------------------------
            if page.locator("#emailRecaptcha").is_visible():
                print("[!] Captcha muncul sebaik sahaja emel diisi! Menyelesaikan...")
                solve_captcha_target(page, target_mode="signup")
                human_delay(1.5, 3.5)

            # -------------------------------------------------------------
            # [LAPISAN 4: SERAHAN & GELUNG PEMANTAU SEHINGGA THANK-YOU]
            # -------------------------------------------------------------
            # Try LLM-assisted selector for submit button
            submit_btn = None
            print("[*] [LLM] Minta selector resilient untuk butang 'Get Started Free'...")
            llm_selector, confidence, reasoning = llm_get_selector_sync(
                page,
                objective="Find the submit button 'Get Started Free' on Backblaze sign-up form",
                context="Backblaze sign-up form, email filled, need to click submit button",
                max_nodes=150,
            )
            if llm_selector and confidence > 0.5:
                try:
                    for frame in page.frames:
                        loc = frame.locator(llm_selector).first
                        if loc.is_visible(timeout=2000):
                            submit_btn = loc
                            target_frame = frame
                            print(f"[✓] [LLM] Submit button found via selector: {llm_selector} (confidence: {confidence:.2f})")
                            break
                except Exception as e:
                    print(f"[!] [LLM] Submit selector failed: {e}")

            # Fallback: original hardcoded selectors
            if not submit_btn:
                submit_btn = target_frame.locator('button:has-text("Get Started Free"), input[value="Get Started Free"], button#form-submit').first
                if not submit_btn.is_visible():
                    submit_btn = page.locator('button:has-text("Get Started Free"), input[value="Get Started Free"]').first

            print("[*] Menekan butang 'Get Started Free'...")
            submit_btn.click()
            human_delay(1.5, 2.5)

            # ===== PRIORITI UTAMA: DETECT & SOLVE SEMUA 5 LAPISAN CAPTCHA =====
            print("[*] [CAPTCHA FIRST] Detect & solve SEMUA 5 lapisan captcha...")
            
            def detect_and_solve_all_captcha_layers(page, target_mode="signup", max_rounds=3):
                """
                Detect & solve SEMUA 5 lapisan captcha secara berulang.
                Lapisan 1: #emailRecaptcha (form captcha)
                Lapisan 2: reCAPTCHA popup (checkbox -> image grid -> audio)
                Lapisan 3: Security Check gate ("Security Check" / "Not so fast")
                Lapisan 4: Cloudflare Turnstile
                Lapisan 5: VLM verify captcha cleared
                Return True jika semua captcha cleared, False jika stuck.
                """
                for round_num in range(1, max_rounds + 1):
                    print(f"[*] [CAPTCHA LAYERS] Round {round_num}/{max_rounds} - Detect semua lapisan...")
                    any_captcha_solved = False
                    
                    # ---- LAPISAN 1: #emailRecaptcha (form captcha) ----
                    try:
                        if page.locator("#emailRecaptcha").is_visible(timeout=1000):
                            print("[!] [L1] Captcha borang (#emailRecaptcha) aktif! Menyelesaikan...")
                            solve_captcha_target(page, target_mode="signup")
                            human_delay(1.5, 3.0)
                            any_captcha_solved = True
                    except Exception:
                        pass
                    
                    # ---- LAPISAN 2: reCAPTCHA popup (checkbox -> image grid -> audio) ----
                    try:
                        if page.locator(".rc-imageselect, .rc-audiochallenge, #recaptcha-anchor").first.is_visible(timeout=1000):
                            print("[!] [L2] reCAPTCHA popup dikesan! Menyelesaikan...")
                            solve_captcha_target(page, target_mode="signup")
                            human_delay(1.5, 3.0)
                            any_captcha_solved = True
                    except Exception:
                        pass
                    
                    # ---- LAPISAN 3: Security Check gate ----
                    try:
                        page_title = page.title().lower()
                        page_content = page.content().lower()
                        if "security check" in page_title or "not so fast" in page_content:
                            print("[!] [L3] Security Check gate dikesan! Menyelesaikan...")
                            solve_captcha_target(page, target_mode="gate")
                            human_delay(1.5, 3.0)
                            any_captcha_solved = True
                    except Exception:
                        pass
                    
                    # ---- LAPISAN 4: Cloudflare Turnstile ----
                    try:
                        resolve_cloudflare_turnstile(page, max_retries=3)
                    except Exception:
                        pass
                    
                    # ---- LAPISAN 5: VLM verify captcha cleared ----
                    try:
                        observer = b2_advisor.get_b2_observer()
                        if observer.enabled:
                            vlm_res = observer.inspect_captcha_screen(
                                page,
                                context_note=f"mode={target_mode}, post_layers_check_round={round_num}"
                            )
                            if vlm_res.get("ok"):
                                v_data = vlm_res.get("data") or {}
                                p_state = str(v_data.get("page_state") or "").upper()
                                cap_vis = v_data.get("captcha_visible")
                                ch_mode = str(v_data.get("challenge_mode") or "").upper()
                                
                                if (p_state == "CAPTCHA_SOLVED_OR_CLEAR" or cap_vis is False or (ch_mode == "NONE")):
                                    print(f"[✓] [L5] VLM confirm semua captcha cleared pada round {round_num}!")
                                    return True
                                else:
                                    print(f"[!] [L5] VLM: captcha masih ada (state={p_state}, mode={ch_mode})")
                    except Exception:
                        pass
                    
                    # Jika tiada captcha diselesaikan dalam round ini, kemungkinan cleared
                    if not any_captcha_solved:
                        # Double check dengan DOM
                        has_recaptcha = False
                        try:
                            for frame in page.frames:
                                f_url = (frame.url or "").lower()
                                if "recaptcha" in f_url and "bframe" in f_url:
                                    has_recaptcha = True
                                    break
                        except Exception:
                            pass
                        
                        if not has_recaptcha and not page.locator("#emailRecaptcha").is_visible(timeout=500):
                            page_title = page.title().lower()
                            page_content = page.content().lower()
                            if "security check" not in page_title and "not so fast" not in page_content:
                                print(f"[✓] [CAPTCHA LAYERS] Tiada captcha dikesan pada round {round_num} - cleared!")
                                return True
                    
                    # Tunggu sebentar sebelum round seterusnya
                    if round_num < max_rounds:
                        human_delay(2.0, 3.0)
                
                print(f"[!] [CAPTCHA LAYERS] Masih ada captcha selepas {max_rounds} round")
                return False
            
            # Panggil fungsi detect & solve semua lapisan
            captcha_all_cleared = detect_and_solve_all_captcha_layers(page, target_mode="signup", max_rounds=3)
            
            if not captcha_all_cleared:
                print("[⚠] Captcha tidak fully cleared, teruskan monitor...")
            
            # ===== VERIFY SUBMIT: URL CHECK SAHAJA (tiada VLM) =====
            print("[*] [VERIFY] Memantau URL untuk thank-you page...")
            submit_success = False
            
            # Monitor URL untuk 10 saat
            for _ in range(10):
                time.sleep(1.0)
                curr_url = page.url.lower()
                if "sign-up-thank-you" in curr_url:
                    print("[✓] URL berubah ke thank-you page - submit berjaya!")
                    submit_success = True
                    break
            
            # Jika belum berjaya, cek butang submit masih ada (click failed)
            if not submit_success:
                try:
                    if submit_btn.is_visible(timeout=500):
                        print("[⚠] Butang submit masih kelihatan - klik mungkin tidak berjaya. Klik semula...")
                        submit_btn.click(force=True)
                        human_delay(2.0, 3.0)
                        
                        # Monitor URL lagi 5 saat
                        for _ in range(5):
                            time.sleep(1.0)
                            curr_url = page.url.lower()
                            if "sign-up-thank-you" in curr_url:
                                print("[✓] URL berubah ke thank-you page - submit berjaya!")
                                submit_success = True
                                break
                except Exception:
                    pass
            
            # Jika masih gagal, refresh sekali + re-enter email + retry
            if not submit_success:
                print("[!] Submit gagal. Refresh page, masukkan email semula, retry sekali...")
                try:
                    page.reload(wait_until="domcontentloaded", timeout=30000)
                    human_delay(2.0, 3.0)
                    
                    # Re-enter email
                    email_locator = page.locator('input[type="email"], input[name="email"], input[id*="email" i]').first
                    if email_locator.is_visible(timeout=5000):
                        email_locator.fill("")
                        human_delay(0.5, 1.0)
                        robust_human_type(email_locator, page, target_email)
                        human_delay(1.0, 2.0)
                        
                        # Check captcha sebelum klik
                        if page.locator("#emailRecaptcha").is_visible(timeout=1000):
                            print("[!] Captcha aktif selepas refresh! Menyelesaikan...")
                            solve_captcha_target(page, target_mode="signup")
                            human_delay(1.5, 3.0)
                        
                        # Re-get submit button
                        submit_btn = page.locator('button:has-text("Get Started Free"), input[value="Get Started Free"], button#form-submit').first
                        if not submit_btn.is_visible():
                            submit_btn = page.locator('button:has-text("Get Started Free"), input[value="Get Started Free"]').first
                        
                        print("[*] [RETRY] Klik submit selepas refresh...")
                        submit_btn.click(force=True)
                        human_delay(2.0, 3.0)
                        
                        # Monitor URL 8 saat
                        for _ in range(8):
                            time.sleep(1.0)
                            curr_url = page.url.lower()
                            if "sign-up-thank-you" in curr_url:
                                print("[✓] URL berubah ke thank-you page - submit berjaya!")
                                submit_success = True
                                break
                except Exception as refresh_exc:
                    print(f"[*] Refresh/retry failed: {refresh_exc}")
            
            # Final check - if still not thank-you, continue monitoring in watchdog loop
            if not submit_success:
                print("[⚠] Belum tiba thank-you page. Akan dipantau dalam watchdog loop...")

            print("[*] Memantau proses pendaftaran sehingga tiba di 'sign-up-thank-you' (had 180 saat)...")
            start_watchdog = time.time()
            reached_thank_you = False

            while time.time() - start_watchdog < 180:
                curr_url = page.url.lower()
                if "sign-up-thank-you" in curr_url:
                    print(f"[✓] Pendaftaran BERJAYA! Tiba di halaman konfirmasi: {page.url}")
                    reached_thank_you = True
                    break

                # 1. Semak sekiranya #emailRecaptcha muncul selepas submit
                email_recaptcha_el = page.locator("#emailRecaptcha").first
                try:
                    if email_recaptcha_el.is_visible(timeout=2000):
                        print("[!] Captcha borang (#emailRecaptcha) aktif! Menyelesaikan...")
                        solve_captcha_target(page, target_mode="signup")
                        human_delay(1.5, 3.5)

                        # Tekan butang submit semula jika butang aktif kembali
                        for frame in page.frames:
                            sub = frame.locator('button#form-submit, button:has-text("Get Started Free")').first
                            if sub.is_visible(timeout=2000):
                                print("[*] Menekan semula butang 'Get Started Free' selepas token dihantar...")
                                sub.click()
                                human_delay(1.5, 4.0)
                                break
                except Exception:
                    pass

                # 2. Semak jika terlompat ke sekatan Security Check
                if "security check" in page.title().lower() or "not so fast" in page.content().lower():
                    print("[!] Sekatan Security Check dikesan! Menyelesaikan...")
                    solve_captcha_target(page, target_mode="gate")
                    human_delay(1.5, 4.0)

                # 3. Semak Turnstile
                resolve_cloudflare_turnstile(page, max_retries=1)

                page.wait_for_timeout(3000)

            if not reached_thank_you:
                raise TimeoutError("Pendaftaran gagal tiba di laman 'sign-up-thank-you' dalam tempoh 180 saat.")

            # -------------------------------------------------------------
            # [LAPISAN 5: BUKA GOOGLE.COM, SIMPAN KUKI BERSIH KE REDIS & JEDA 10 SAAT]
            # -------------------------------------------------------------
            print("\n[*] [NAVIGASI BERSIH] Membuka https://www.google.com/ sebelum kemas kini kuki Redis...")
            try:
                page.goto("https://www.google.com/", wait_until="domcontentloaded", timeout=30000)
                human_delay(1.2, 2.5)
            except Exception as nav_exc:
                print(f"[!] [NAVIGASI BERSIH] Info buka Google: {nav_exc}")

            print("[*] [REDIS CAMOUFOX] Mengeksport, menyemak kesihatan & menggabungkan kuki ke Redis...")
            try:
                fresh_state = b2_session.export_b2_browser_state(context, page)
                kept_cookies = [
                    c for c in (fresh_state.get("cookies") or [])
                    if isinstance(c, dict) and "backblaze.com" not in str(c.get("domain") or "").lower()
                ]
                new_google = [
                    c for c in kept_cookies
                    if "google." in str(c.get("domain") or "").lower()
                ]
                orig_cookies = (saved_state.get("cookies") or []) if isinstance(saved_state, dict) else []
                orig_google = [
                    c for c in orig_cookies
                    if isinstance(c, dict) and "google." in str(c.get("domain") or "").lower()
                ]
                auth_keys = {"SID", "HSID", "SSID", "APISID", "SAPISID", "__Secure-1PSID", "__Secure-3PSID"}
                orig_auth = {str(c.get("name") or "") for c in orig_google} & auth_keys
                new_auth = {str(c.get("name") or "") for c in new_google} & auth_keys

                min_google_ok = max(2, len(orig_google) // 2) if orig_google else 2
                auth_intact = (not orig_auth) or bool(new_auth)

                if len(new_google) >= min_google_ok and auth_intact:
                    fresh_state["cookies"] = kept_cookies
                    fresh_state["origins"] = [
                        o for o in (fresh_state.get("origins") or [])
                        if isinstance(o, dict) and "backblaze.com" not in str(o.get("origin") or "").lower()
                    ]
                    merged_state = b2_session.merge_storage_states(saved_state, fresh_state) or fresh_state
                    merged_cookies = [
                        c for c in (merged_state.get("cookies") or [])
                        if isinstance(c, dict) and "backblaze.com" not in str(c.get("domain") or "").lower()
                    ]
                    merged_state["cookies"] = merged_cookies
                    merged_state["cookie_domains"] = sorted({str(c.get("domain") or "") for c in merged_cookies if c.get("domain")})
                    merged_state["cookie_names"] = sorted({str(c.get("name") or "") for c in merged_cookies if c.get("name")})
                    save_res = camoufox_seed.save_camoufox_state_to_redis(
                        merged_state,
                        stage_label="CAMOUFOX_MERGED_CLEAN",
                    )
                    print(
                        f"[✓] [REDIS CAMOUFOX] ok={save_res.get('ok')} | "
                        f"{save_res.get('cookies_count')} kuki digabung (Google={len(new_google)}) "
                        f"-> {save_res.get('redis_key')}"
                    )
                else:
                    print(
                        f"[!] [REDIS CAMOUFOX] Kuki baharu tidak melepasi semakan kesihatan "
                        f"(Google={len(new_google)}/{len(orig_google)}, auth_intact={auth_intact}) — "
                        f"simpanan Redis sedia ada dikekalkan."
                    )
            except Exception as save_exc:
                print(f"[!] [REDIS CAMOUFOX] Gagal kemas kini sesi: {save_exc}")

            print("\n" + "=" * 65)
            print("⏳ [SELESAI] Halaman thank-you dicapai! Menunggu 10 saat sebelum menutup pelayar...")
            print("=" * 65)
            for s in range(10, 0, -1):
                print(f"   Pelayar Camoufox akan ditutup dalam masa {s} saat...", end="\r")
                time.sleep(1)
            print("\n[✓] Jeda 10 saat selesai. Menutup Pelayar 1 secara bersih.\n")
            return True

        finally:
            try:
                page.close()
                context.close()
            except Exception:
                pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 Step 01: Camoufox Signup + Redis Session")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian modul & sesi Redis tanpa buka pelayar.")
    parser.add_argument("--email", type=str, default="test@example.com", help="Emel ujian jika dijalankan terus.")
    args = parser.parse_args()

    if args.dry_run:
        st = camoufox_seed.load_camoufox_state_from_redis()
        print(json.dumps({
            "ok": True,
            "module": "X02_b2_step01_chromium_a1",
            "mode": "DRY_RUN",
            "storage_mode": "REDIS_ONLY",
            "forced_locale": FORCED_BROWSER_LOCALE,
            "redis_key": camoufox_seed.CAMOUFOX_REDIS_KEY,
            "saved_session_exists": bool(st),
            "saved_cookies_count": len(st.get("cookies") or []) if isinstance(st, dict) else 0,
        }, indent=2, ensure_ascii=False))
    else:
        run_step01_chromium(args.email)
