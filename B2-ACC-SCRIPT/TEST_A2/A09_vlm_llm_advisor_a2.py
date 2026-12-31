#!/usr/bin/env python3
# ==============================================================================
# PROJEK: STREMIO-SUB-ADDON (B2-ACC-SCRIPT - TEST_A2)
# MODUL : A09_vlm_llm_advisor_a2.py
# FUNGSI:
#   1. Membaca HF_TOKEN daripada /home/braderdin/stremio-sub-addon/.env.local.
#   2. Pemerhati Visual VLM Cohere Command A+ (command-a-plus-05-2026, thinking=1024, max_tokens=4096, detail=high)
#      mampatan jelas 512px) untuk memantau skrin pelayar pada peringkat kritikal:
#      - Kemunculan & status penyelesaian Captcha (grid gambar vs audio)
#      - Pengisian emel & tindak balas butang 'Get Started Free'
#      - Pengesahan ketibaan halaman 'sign-up-thank-you'
#      - Pengesanan sekatan 'Forbidden', borang kata laluan & skrin kod 2FA
#   3. Penasihat LLM Supervisor Qwen3.5-4B (mod thinking=True, max_tokens=5000)
#      apabila VLM mengesan sekatan/anomali yang memerlukan pelan pemulihan.
#   4. Menyimpan snapshot diagnostik 3-serangkai (.png, .html, .json) apabila
#      berlaku anomali UI.
# ==============================================================================

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

# -------------------------------------------------------------
# Penyelarasan Jalur Direktori & Pemuatan .env.local Tanpa Ralat Baris
# -------------------------------------------------------------
CURRENT_DIR = Path(__file__).resolve().parent           # .../B2-ACC-SCRIPT/TEST_A2
PARENT_DIR = CURRENT_DIR.parent                         # .../B2-ACC-SCRIPT
ROOT_DIR = PARENT_DIR.parent                            # .../stremio-sub-addon
TEST_DIR = PARENT_DIR / "TEST"

for p in [str(CURRENT_DIR), str(PARENT_DIR), str(ROOT_DIR), str(TEST_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

ENV_LOCAL_PATH = ROOT_DIR / ".env.local"
MYT = timezone(timedelta(hours=8))

VLM_MAX_TOKENS = 4096
VLM_THINKING_BUDGET = 1024
VLM_IMAGE_DETAIL = "high"
VLM_TARGET_DIM_PX = 512
LLM_MAX_TOKENS = 5000


def _load_clean_env_local() -> None:
    """Memuatkan kunci sah daripada .env.local tanpa amaran baris komen/multiline."""
    if not ENV_LOCAL_PATH.exists():
        return
    try:
        for raw_line in ENV_LOCAL_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k):
                continue
            v = v.strip().strip('"').strip("'")
            if k and not os.getenv(k):
                os.environ[k] = v
    except Exception as exc:
        print(f"[!] Amaran bacaan .env.local: {exc}")


_load_clean_env_local()

_hf_tok = str(os.getenv("HF_TOKEN") or os.getenv("SSE_HF_TOKEN") or "").strip()
if _hf_tok:
    os.environ.setdefault("HF_TOKEN", _hf_tok)
    os.environ.setdefault("SSE_HF_TOKEN", _hf_tok)

b2_config = importlib.import_module("00_b2_config")
TEMP_DIR: Path = b2_config.TEMP_DIR
TEMP_DIR.mkdir(parents=True, exist_ok=True)

from core_mini_engine.F01_hf_mini_space_guard import get_mini_space_guard
from core_mini_engine.F02_hf_qwen35_llm_engine import get_mini_llm_engine
import base64
from core_mini_engine.F05_hf_cohere_command_a_plus_client import CommandAPlusConfig, get_command_a_plus_client


def _ts_myt() -> str:
    return datetime.now(tz=MYT).strftime("%Y-%m-%d %H:%M:%S MYT")


def _extract_json_dict(raw_text: str) -> Optional[Dict[str, Any]]:
    txt = str(raw_text or "").strip()
    if not txt:
        return None
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", txt)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def save_v6_diagnostic_bundle(page: Any, tag: str) -> Dict[str, str]:
    """Menyimpan 3-serangkai diagnostik (.png + .html + .json) ke B2-ACC-SCRIPT/temp."""
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    ts_tag = datetime.now(tz=MYT).strftime("%Y%m%d_%H%M%S")
    png_path = TEMP_DIR / f"v6_{tag}_{ts_tag}.png"
    html_path = TEMP_DIR / f"v6_{tag}_{ts_tag}.html"
    json_path = TEMP_DIR / f"v6_{tag}_{ts_tag}.json"

    try:
        page.screenshot(path=str(png_path), full_page=False)
    except Exception:
        pass
    try:
        html_path.write_text(page.content()[:300000], encoding="utf-8")
    except Exception:
        pass
    try:
        dom_summary = page.evaluate(
            """() => ({
                url: window.location.href,
                title: document.title || '',
                viewport: { w: window.innerWidth, h: window.innerHeight },
                body_snippet: (document.body.innerText || '').trim().slice(0, 800),
                inputs: Array.from(document.querySelectorAll('input, button')).slice(0, 30).map(el => ({
                    tag: el.tagName.toLowerCase(),
                    type: el.getAttribute('type') || '',
                    id: el.id || '',
                    name: el.getAttribute('name') || '',
                    text: (el.innerText || el.value || '').trim().slice(0, 60)
                }))
            })"""
        )
        json_path.write_text(json.dumps(dom_summary, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    print(f"[🔍] [DIAGNOSTIK V6] Snapshot disimpan: {png_path.name}, {html_path.name}, {json_path.name}")
    return {"png": str(png_path), "html": str(html_path), "json": str(json_path)}


# -------------------------------------------------------------
# Kelas Pemerhati VLM (512px, no_thinking) & Penasihat LLM (thinking)
# -------------------------------------------------------------
class B2VlmLlmObserver:
    """Pemerhati visual VLM 512px dan penasihat keputusan LLM untuk automasi Backblaze V6."""

    def __init__(self) -> None:
        self.guard = get_mini_space_guard()
        self.llm = get_mini_llm_engine()
        self.vlm = get_command_a_plus_client()
        self.enabled = bool(self.vlm.token)

    def _capture_and_observe_vlm(
        self,
        page: Any,
        *,
        stage_tag: str,
        system_prompt: str,
        user_prompt: str,
    ) -> Dict[str, Any]:
        if not self.enabled:
            return {"ok": False, "error": "COHERE_HF_TOKEN tiada dalam .env.local"}

        t0 = time.perf_counter()
        print(
            f"[{_ts_myt()}] [👁️ COMMAND A+] Memerhati peringkat '{stage_tag}' "
            f"(detail={VLM_IMAGE_DETAIL}, thinking={VLM_THINKING_BUDGET}, max_tokens={VLM_MAX_TOKENS})..."
        )
        try:
            png_bytes = page.screenshot(type="png", full_page=False)
            vp = getattr(page, "viewport_size", None) or {}
            dim_label = f"{vp.get('width', '?')}x{vp.get('height', '?')}"
            size_kb = round(len(png_bytes) / 1024.0, 2)
            data_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

            cfg = CommandAPlusConfig(
                model=self.vlm.default_config.model,
                system_prompt=system_prompt,
                max_tokens=VLM_MAX_TOKENS,
                temperature=0.0,
                p=0.75,
                k=0,
                thinking_enabled=True,
                thinking_budget=VLM_THINKING_BUDGET,
                image_detail=VLM_IMAGE_DETAIL,
                timeout_sec=120,
            )
            res = self.vlm.chat(
                prompt=user_prompt,
                images=[data_url],
                config=cfg,
                response_format={"type": "json_object"},
            )
            elapsed = round(time.perf_counter() - t0, 2)

            raw_txt = str(res.get("text") or "").strip()
            if not raw_txt:
                msg_content = (res.get("message") or {}).get("content", [])
                if isinstance(msg_content, list):
                    raw_txt = "".join(
                        str(b.get("text", ""))
                        for b in msg_content
                        if isinstance(b, dict) and b.get("type") == "text"
                    ).strip()

            parsed = _extract_json_dict(raw_txt) or {}
            print(
                f"[{_ts_myt()}] [✓] [COMMAND A+ {dim_label}] Selesai dalam {elapsed}s -> "
                f"state={parsed.get('page_state', 'UNKNOWN')}"
            )
            return {
                "ok": True,
                "stage_tag": stage_tag,
                "dimensions": dim_label,
                "compressed_kb": size_kb,
                "elapsed_sec": elapsed,
                "data": parsed,
                "raw_text": raw_txt,
            }
        except Exception as exc:
            elapsed = round(time.perf_counter() - t0, 2)
            return {"ok": False, "elapsed_sec": elapsed, "error": str(exc)}

    def inspect_captcha_screen(self, page: Any, context_note: str = "") -> Dict[str, Any]:
        """Memerhati status pop-up Captcha (jenis cabaran, audio aktif, atau sudah hijau)."""
        sys_p = (
            "You are a precise browser UI visual observer for Google reCAPTCHA and Backblaze security checks. "
            "Inspect the screenshot carefully and respond ONLY with valid JSON containing keys: "
            "\"page_state\" (\"CAPTCHA_CHECKBOX_UNCHECKED\" | \"CAPTCHA_IMAGE_GRID_OPEN\" | "
            "\"CAPTCHA_AUDIO_OPEN\" | \"CAPTCHA_RATE_LIMITED\" | \"CAPTCHA_SOLVED_OR_CLEAR\" | \"UNKNOWN\"), "
            "\"captcha_visible\" (bool), "
            "\"challenge_mode\" (\"IMAGE_GRID\" | \"AUDIO\" | \"CHECKBOX\" | \"NONE\"), "
            "\"audio_rate_limited\" (bool), "
            "\"captcha_solved\" (bool), "
            "\"visible_message\" (string), "
            "\"recommended_action\" (string)."
        )
        usr_p = (
            f"Inspect this browser screen during CAPTCHA handling ({context_note}). "
            "Check if a reCAPTCHA checkbox is unchecked, if an image selection grid is open, "
            "if the audio challenge input box is active, if Google shows an automated queries limit message, "
            "or if the checkmark is green / challenge cleared. Return strict JSON only."
        )
        return self._capture_and_observe_vlm(page, stage_tag="CAPTCHA_OBSERVER", system_prompt=sys_p, user_prompt=usr_p)

    def inspect_email_and_submit_state(self, page: Any, target_email: str) -> Dict[str, Any]:
        """Memerhati selepas isi emel & klik 'Get Started Free' (kesan klik tak respon, ralat merah, atau thank-you)."""
        sys_p = (
            "You are a precise browser UI visual observer for Backblaze registration. "
            "Inspect the screenshot carefully and respond ONLY with valid JSON containing keys: "
            "\"page_state\" (\"SIGNUP_THANK_YOU_REACHED\" | \"CAPTCHA_BLOCKING_SUBMIT\" | "
            "\"EMAIL_VALIDATION_ERROR\" | \"SUBMIT_UNRESPONSIVE_FORM_STILL_OPEN\" | \"SECURITY_CHECK_GATE\" | \"UNKNOWN\"), "
            "\"thank_you_reached\" (bool), "
            "\"email_visible_in_box\" (bool), "
            "\"validation_error_visible\" (bool), "
            "\"captcha_blocking\" (bool), "
            "\"submit_button_unresponsive\" (bool), "
            "\"visible_message\" (string), "
            "\"recommended_action\" (string)."
        )
        usr_p = (
            f"Inspect this Backblaze sign-up screen for email '{target_email}'. "
            "Look closely at the main heading and URL/content: "
            "(1) If the page shows 'Thank You' or 'check your inbox' or 'sent an activation email', set page_state='SIGNUP_THANK_YOU_REACHED' and thank_you_reached=true (even if the email address is displayed on screen). "
            "(2) Only set EMAIL_VALIDATION_ERROR if an explicit red error message like 'Please enter a valid email address' is shown next to an input box. "
            "(3) Check if an unsolved reCAPTCHA popup or checkbox is blocking submission, or if clicking 'Get Started Free' had no effect. "
            "Return strict JSON only."
        )
        return self._capture_and_observe_vlm(page, stage_tag="EMAIL_SUBMIT_OBSERVER", system_prompt=sys_p, user_prompt=usr_p)

    def inspect_setup_or_2fa_screen(self, page: Any, stage_name: str = "SETUP_OR_2FA") -> Dict[str, Any]:
        """Memerhati halaman pautan pengaktifan (kesan Forbidden 403, borang kata laluan, atau kotak OTP 2FA)."""
        sys_p = (
            "You are a precise browser UI visual observer for Backblaze account activation and 2FA login. "
            "Inspect the screenshot carefully and respond ONLY with valid JSON containing keys: "
            "\"page_state\" (\"FORBIDDEN_403_BLOCK\" | \"ACCOUNT_SETUP_PASSWORD_FORM\" | "
            "\"SIGNIN_PASSWORD_FORM\" | \"TWO_FACTOR_OTP_PROMPT\" | \"B2_BUCKETS_DASHBOARD\" | \"UNKNOWN\"), "
            "\"is_forbidden\" (bool), "
            "\"form_ready\" (bool), "
            "\"visible_message\" (string), "
            "\"recommended_action\" (string)."
        )
        usr_p = (
            f"Inspect this Backblaze browser screen at stage '{stage_name}'. "
            "Check if the server returned a 'Forbidden' block page, if the password creation form is visible, "
            "if the 2FA verification code input box is waiting, or if the B2 Buckets dashboard has loaded. "
            "Return strict JSON only."
        )
        return self._capture_and_observe_vlm(page, stage_tag=stage_name, system_prompt=sys_p, user_prompt=usr_p)

    def detect_and_close_blocking_modal_with_vlm(
        self,
        page: Any,
        stage_name: str = "MODAL_X_OBSERVER",
        max_rounds: int = 2,
    ) -> Dict[str, Any]:
        """
        Menggunakan VLM 512px (sehingga max_rounds pusingan) untuk mengesan semua pop-up/modal
        yang menghalang pandangan (seperti 'Welcome to Backblaze B2 Cloud' atau 'Save your password?')
        dan mengklik butang 'X' dengan tepat sehingga skrin lapang.
        """
        closed_any = False
        last_rep: Dict[str, Any] = {}

        for rnd in range(1, max_rounds + 1):
            # 1. Semakan pantas DOM untuk butang X pada dialog/modal aktif
            dom_x_selectors = [
                'button._pendo-close-guide',
                '[id*="pendo" i] button[aria-label*="Close" i]',
                '[id*="pendo" i] button:has-text("×")',
                '[role="dialog"] button[aria-label*="close" i]',
                '[role="dialog"] .ant-modal-close',
                '.ant-modal-wrap:visible button.ant-modal-close',
                '.modal:visible button.close',
                'div[class*="modal" i]:visible button:has-text("×")',
                'div[class*="modal" i]:visible button:has-text("✕")',
            ]
            dom_closed = False
            for sel in dom_x_selectors:
                try:
                    btn = page.locator(sel).first
                    if btn.is_visible(timeout=350):
                        btn.click(force=True)
                        print(f"[✓] [MODAL GUARD #{rnd}] Butang 'X' modal ditutup melalui pemilih DOM ({sel}).")
                        time.sleep(0.6)
                        closed_any = True
                        dom_closed = True
                        break
                except Exception:
                    continue
            if dom_closed:
                continue

            # 2. Pemerhatian visual VLM 512px untuk mengesan koordinat 'X' yang menghalang pandangan
            sys_p = (
                "You are a precise browser UI visual observer. Inspect the entire screenshot carefully—including the center, "
                "bottom-right corner, and top—to see if ANY floating popup, 'Resource Center' widget card, welcome dialog "
                "('Welcome to Backblaze B2 Cloud'), tutorial tooltip, browser prompt ('Save your password?'), or modal box "
                "with an 'X' / '×' close button is visible on top of the page. "
                "Respond ONLY with valid JSON containing keys: "
                "\"page_state\" (\"BLOCKING_MODAL_PRESENT\" | \"SCREEN_CLEAR\"), "
                "\"has_blocking_popup\" (bool), "
                "\"popup_title\" (string), "
                "\"close_x_norm_xy\" (array of 2 floats [x_ratio, y_ratio] between 0.0 and 1.0 marking the exact center of the 'X' close button on that floating card/popup, or null if none), "
                "\"fallback_button_text\" (string, e.g. 'Not now', 'Close', 'Got it', 'Accept All Cookies', or '')."
            )
            usr_p = (
                f"Inspect this Backblaze browser screenshot at stage '{stage_name}' (pass {rnd}/{max_rounds}). "
                "Check if ANY floating white card or overlay (such as 'Resource Center', 'Welcome to Backblaze B2 Cloud', "
                "or 'Save your password?') is sitting over the dashboard. If yes, set has_blocking_popup=true and return the "
                "exact normalized [x_ratio, y_ratio] center of its top-right 'X' close button in close_x_norm_xy. "
                "Return strict JSON only."
            )
            rep = self._capture_and_observe_vlm(page, stage_tag=f"{stage_name}_R{rnd}", system_prompt=sys_p, user_prompt=usr_p)
            last_rep = rep
            if not rep.get("ok"):
                break

            data = rep.get("data") or {}
            if not data.get("has_blocking_popup"):
                if rnd == 1:
                    print(f"[✓] [VLM {stage_name}] Paparan skrin disahkan lapang (tiada pop-up menghalang).")
                break

            popup_title = str(data.get("popup_title") or "Blocking Popup")
            norm_xy = data.get("close_x_norm_xy")
            vp = page.viewport_size or {"width": 960, "height": 600}
            vw = float(vp.get("width") or 960)
            vh = float(vp.get("height") or 600)
            clicked_this_round = False

            if isinstance(norm_xy, (list, tuple)) and len(norm_xy) >= 2:
                try:
                    xr = float(norm_xy[0])
                    yr = float(norm_xy[1])
                    if 0.01 <= xr <= 0.99 and 0.01 <= yr <= 0.99:
                        cx = round(xr * vw, 1)
                        cy = round(yr * vh, 1)
                        print(f"[👁️ VLM X-CLICK #{rnd}] Mengesan '{popup_title}' -> Mengklik butang 'X' pada koordinat ({cx}, {cy})...")
                        page.mouse.move(cx - 25, cy + 18, steps=8)
                        time.sleep(0.15)
                        page.mouse.move(cx, cy, steps=6)
                        time.sleep(0.18)
                        page.mouse.click(cx, cy, delay=70)
                        time.sleep(0.85)
                        closed_any = True
                        clicked_this_round = True
                except Exception as click_err:
                    print(f"[!] Gagal klik koordinat X daripada VLM: {click_err}")

            if not clicked_this_round:
                fb_txt = str(data.get("fallback_button_text") or "").strip()
                if fb_txt:
                    try:
                        fb_btn = page.locator(f'button:visible:has-text("{fb_txt}")').first
                        if fb_btn.is_visible(timeout=800):
                            fb_btn.click(force=True)
                            print(f"[✓] [VLM FALLBACK #{rnd}] Menutup '{popup_title}' melalui butang '{fb_txt}'.")
                            time.sleep(0.75)
                            closed_any = True
                            clicked_this_round = True
                    except Exception:
                        pass

            if not clicked_this_round:
                break

        return {"ok": True, "closed": closed_any, "report": last_rep}

    def consult_llm_supervisor(
        self,
        *,
        stage_name: str,
        current_url: str,
        vlm_report: Dict[str, Any],
        extra_context: str = "",
        use_remote_llm: bool = False,
    ) -> Dict[str, Any]:
        """
        Memanggil LLM Supervisor (thinking=True, max_tokens=5000) apabila VLM mengesan
        sekatan atau situasi luar jangka untuk merangka tindakan pemulihan tepat.
        """
        if not self.enabled:
            return {"ok": False, "error": "HF_TOKEN tiada dalam .env.local"}

        if not use_remote_llm:
            v_data = (vlm_report.get("data") or {}) if isinstance(vlm_report, dict) else {}
            p_state = str(v_data.get("page_state") or "UNKNOWN")
            action_map = {
                "FORBIDDEN_403_BLOCK": ("WARMUP_AND_RETRY_URL", 6.0),
                "CAPTCHA_RATE_LIMITED": ("SOLVE_CAPTCHA_LAYER", 10.0),
                "EMAIL_VALIDATION_ERROR": ("RETYPE_EMAIL_AND_RESUBMIT", 3.0),
                "SUBMIT_UNRESPONSIVE_FORM_STILL_OPEN": ("RETYPE_EMAIL_AND_RESUBMIT", 3.0),
                "SIGNUP_THANK_YOU_REACHED": ("CONTINUE_NORMAL", 2.0),
            }
            rec_act, wait_s = action_map.get(p_state, ("WAIT_AND_REFRESH", 4.0))
            return {
                "ok": True,
                "elapsed_sec": 0.0,
                "mode": "VLM_DIRECT_POLICY",
                "decision": {
                    "diagnosis": f"Direct VLM visual state classification: {p_state}",
                    "recovery_action": rec_act,
                    "wait_seconds": wait_s,
                    "operator_note": str(v_data.get("recommended_action") or rec_act),
                },
            }

        t0 = time.perf_counter()
        print(f"[{_ts_myt()}] [🧠 LLM THINKING] Meminta keputusan pemulihan untuk '{stage_name}' (max_tokens={LLM_MAX_TOKENS})...")
        sys_p = (
            "You are the central Autonomous Browser Recovery Supervisor for Backblaze automation. "
            "Think carefully step-by-step about the VLM visual telemetry, current URL, and context, "
            "then output ONLY valid JSON with keys: "
            "\"diagnosis\" (concise English root cause), "
            "\"recovery_action\" (one of: \"WARMUP_AND_RETRY_URL\" | \"SOLVE_CAPTCHA_LAYER\" | "
            "\"RETYPE_EMAIL_AND_RESUBMIT\" | \"WAIT_AND_REFRESH\" | \"CONTINUE_NORMAL\" | \"ABORT_CRITICAL\"), "
            "\"wait_seconds\" (number between 2 and 15), "
            "\"operator_note\" (clear English instruction)."
        )
        usr_p = (
            f"Stage: {stage_name}\n"
            f"Current URL: {current_url}\n"
            f"Extra Context: {extra_context}\n"
            f"VLM Visual Report:\n{json.dumps(vlm_report, indent=2, ensure_ascii=False)}\n\n"
            "Provide the safest, human-paced recovery decision in strict JSON."
        )
        res = self.llm.generate_stateless(
            user_prompt=usr_p,
            system_prompt=sys_p,
            mood_code="M2_ANALISIS_TEPAT",
            max_tokens=LLM_MAX_TOKENS,
            enable_thinking=True,
            json_mode=True,
            task_tag=f"B2_V6_SUPERVISOR_{stage_name}",
        )
        elapsed = round(time.perf_counter() - t0, 2)
        if not res.get("ok"):
            print(f"[{_ts_myt()}] [!] [LLM] Gagal panggilan ({elapsed}s): {res.get('error')}")
            return {"ok": False, "elapsed_sec": elapsed, "error": res.get("error")}

        decision = _extract_json_dict(str(res.get("text") or "")) or {}
        print(
            f"[{_ts_myt()}] [✓] [LLM Supervisor] Keputusan dalam {elapsed}s -> "
            f"action={decision.get('recovery_action', 'CONTINUE_NORMAL')}"
        )
        return {
            "ok": True,
            "elapsed_sec": elapsed,
            "decision": decision,
            "raw_text": res.get("text", ""),
        }


_DEFAULT_OBSERVER: Optional[B2VlmLlmObserver] = None


def get_b2_observer() -> B2VlmLlmObserver:
    global _DEFAULT_OBSERVER
    if _DEFAULT_OBSERVER is None:
        _DEFAULT_OBSERVER = B2VlmLlmObserver()
    return _DEFAULT_OBSERVER


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 VLM (512px) & LLM (Thinking) Observer")
    parser.add_argument("--dry-run", action="store_true", help="Semak kesediaan HF_TOKEN & konfigurasi pemerhati.")
    args = parser.parse_args()

    obs = get_b2_observer()
    print(json.dumps({
        "ok": obs.enabled,
        "module": "A09_vlm_llm_advisor_a2",
        "mode": "DRY_RUN" if args.dry_run else "CHECK",
        "env_local_path": str(ENV_LOCAL_PATH),
        "hf_token_configured": obs.enabled,
        "space_id": obs.guard.space_id,
        "vlm_config": {"provider": "core_mini_engine.F05_hf_cohere_command_a_plus_client", "model": obs.vlm.default_config.model, "mode": "thinking", "thinking_budget": VLM_THINKING_BUDGET, "max_tokens": VLM_MAX_TOKENS, "image_detail": VLM_IMAGE_DETAIL, "cred_source": obs.vlm.cred_source},
        "llm_config": {"mode": "thinking", "max_tokens": LLM_MAX_TOKENS},
    }, indent=2, ensure_ascii=False))
