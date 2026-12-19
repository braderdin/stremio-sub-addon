#!/usr/bin/env python3
# ==============================================================================
# PROJEK: STREMIO-SUB-ADDON (B2-ACC-SCRIPT / EXP01)
# MODUL : exp01_b2_llm_vlm_observer_benchmark.py
# FUNGSI:
#   1. Membaca HF_TOKEN daripada /home/braderdin/stremio-sub-addon/.env.local.
#   2. Menanda aras VLM Qwen3.5-4B (mod no_thinking, max_tokens=2500) dengan
#      input gambar snapshot pelayar resolusi penuh 1366x768 yang dimampatkan
#      secara automatik kepada 512px untuk pemerhatian UI Backblaze:
#      - Kesan kemunculan Captcha & mod cabaran (gambar vs audio)
#      - Sahkan status penyelesaian Captcha
#      - Kesan ralat pengisian emel / klik butang 'Get Started Free' tidak respon
#      - Sahkan ketibaan di halaman 'sign-up-thank-you'
#   3. Menanda aras LLM Qwen3.5-4B (mod thinking=True, max_tokens=5000) bagi
#      membuat keputusan tindakan pemulihan automatik berdasarkan laporan VLM.
#   4. Memaparkan timestamp, tempoh proses setiap langkah & jadual Rich.
# ==============================================================================

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv
from PIL import Image, ImageDraw
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

# -------------------------------------------------------------
# Penyelarasan Jalur Direktori & Pemuatan .env.local
# -------------------------------------------------------------
EXP_DIR = Path(__file__).resolve().parent                 # .../B2-ACC-SCRIPT/exp
B2_DIR = EXP_DIR.parent                                   # .../B2-ACC-SCRIPT
PROJECT_ROOT = B2_DIR.parent                              # .../stremio-sub-addon
ENV_LOCAL_PATH = PROJECT_ROOT / ".env.local"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

load_dotenv(ENV_LOCAL_PATH, override=False)

# Selaraskan SSE_HF_TOKEN dengan HF_TOKEN daripada .env.local jika belum ditetapkan
_hf_tok = str(os.getenv("HF_TOKEN") or os.getenv("SSE_HF_TOKEN") or "").strip()
if _hf_tok:
    os.environ.setdefault("HF_TOKEN", _hf_tok)
    os.environ.setdefault("SSE_HF_TOKEN", _hf_tok)

from core_mini_engine.F01_hf_mini_space_guard import get_mini_space_guard
from core_mini_engine.F02_hf_qwen35_llm_engine import get_mini_llm_engine
from core_mini_engine.F03_hf_qwen35_vlm_auditor import get_mini_vlm_auditor

console = Console()
MYT = timezone(timedelta(hours=8))

VLM_MAX_TOKENS = 2500
VLM_TARGET_DIM_PX = 512
LLM_MAX_TOKENS = 5000


def _ts_now() -> str:
    return datetime.now(tz=MYT).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] + " MYT"


def log_step(step_no: str, title: str, detail: str = "", elapsed_sec: float | None = None) -> None:
    dur_str = f" [bold green]({elapsed_sec:.2f}s)[/bold green]" if elapsed_sec is not None else ""
    extra = f" — {detail}" if detail else ""
    console.print(f"[dim][{_ts_now()}][/dim] [bold cyan][{step_no}][/bold cyan] [bold white]{title}[/bold white]{extra}{dur_str}")


# -------------------------------------------------------------
# Penjana Snapshot Pelayar Resolusi Penuh (1366x768) untuk Ujian VLM
# -------------------------------------------------------------
def build_browser_resolution_snapshots(out_dir: Path) -> List[Dict[str, Any]]:
    """
    Membina 4 snapshot skrin pelayar resolusi penuh 1366x768 (16:9) yang mewakili
    peringkat kritikal pendaftaran Backblaze untuk dimampatkan sendiri oleh VLM ke 512px.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    w, h = 1366, 768
    scenarios: List[Dict[str, Any]] = []

    # Senario 1: Gerbang Security Check dengan Pop-Up Cabaran reCAPTCHA Terbuka
    img1 = Image.new("RGB", (w, h), (245, 247, 250))
    d1 = ImageDraw.Draw(img1)
    d1.rectangle([0, 0, w, 56], fill=(32, 35, 42))
    d1.text((24, 20), "https://www.backblaze.com/sign-up/cloud-storage?referrer=getstarted", fill=(220, 225, 232))
    d1.rectangle([380, 110, 986, 650], fill=(255, 255, 255), outline=(210, 215, 222), width=2)
    d1.text((430, 145), "Backblaze Security Check - Not so fast!", fill=(200, 35, 45))
    d1.text((430, 180), "Please verify you are human before continuing to Cloud Storage sign up.", fill=(60, 65, 75))
    d1.rectangle([490, 220, 876, 610], fill=(250, 250, 250), outline=(66, 133, 244), width=3)
    d1.rectangle([490, 220, 876, 295], fill=(66, 133, 244))
    d1.text((515, 245), "Select all squares with crosswalks (reCAPTCHA Challenge)", fill=(255, 255, 255))
    for r in range(3):
        for c in range(3):
            x0, y0 = 510 + c * 116, 310 + r * 78
            d1.rectangle([x0, y0, x0 + 108, y0 + 70], fill=(185, 200, 215), outline=(120, 130, 145), width=2)
            d1.text((x0 + 34, y0 + 28), f"TILE {r*3+c+1}", fill=(40, 45, 55))
    d1.rectangle([510, 556, 575, 596], fill=(235, 238, 242), outline=(150, 155, 165))
    d1.text((520, 570), "AUDIO", fill=(30, 30, 30))
    d1.rectangle([765, 556, 860, 596], fill=(66, 133, 244))
    d1.text((790, 570), "VERIFY", fill=(255, 255, 255))
    p1 = out_dir / "snap_01_captcha_gate_1366x768.png"
    img1.save(p1, format="PNG")
    scenarios.append({
        "stage_id": "STAGE_01_CAPTCHA_GATE",
        "expected_state": "CAPTCHA_CHALLENGE_OPEN",
        "image_path": p1,
        "orig_resolution": f"{w}x{h}",
    })

    # Senario 2: Borang Emel Diisi + Butang 'Get Started Free' Tidak Respon / Ralat Validasi
    img2 = Image.new("RGB", (w, h), (248, 249, 252))
    d2 = ImageDraw.Draw(img2)
    d2.rectangle([0, 0, w, 56], fill=(32, 35, 42))
    d2.text((24, 20), "https://www.backblaze.com/sign-up/cloud-storage?referrer=getstarted", fill=(220, 225, 232))
    d2.rectangle([410, 120, 956, 630], fill=(255, 255, 255), outline=(210, 215, 222), width=2)
    d2.text((455, 155), "Create Your Free Backblaze B2 Cloud Storage Account", fill=(25, 30, 40))
    d2.text((455, 215), "Email Address:", fill=(50, 55, 65))
    d2.rectangle([455, 242, 910, 292], fill=(255, 255, 255), outline=(220, 53, 69), width=3)
    d2.text((470, 260), "braderdinphoto002+neocities001@gmail.com", fill=(25, 25, 25))
    d2.text((455, 302), "Please enter a valid email address or complete captcha verification.", fill=(220, 53, 69))
    d2.rectangle([455, 345, 760, 420], fill=(246, 246, 246), outline=(180, 180, 180), width=2)
    d2.rectangle([475, 368, 505, 398], fill=(255, 255, 255), outline=(220, 53, 69), width=2)
    d2.text((520, 376), "I'm not a robot (Unchecked)", fill=(40, 40, 40))
    d2.rectangle([455, 455, 910, 512], fill=(215, 55, 55))
    d2.text((615, 476), "Get Started Free", fill=(255, 255, 255))
    d2.text((455, 532), "Status: Submit button clicked but form did not navigate (blocked by unchecked reCAPTCHA).", fill=(120, 40, 40))
    p2 = out_dir / "snap_02_email_click_unresponsive_1366x768.png"
    img2.save(p2, format="PNG")
    scenarios.append({
        "stage_id": "STAGE_02_EMAIL_FORM_STUCK",
        "expected_state": "EMAIL_SUBMIT_BLOCKED_BY_CAPTCHA",
        "image_path": p2,
        "orig_resolution": f"{w}x{h}",
    })

    # Senario 3: Halaman Pengesahan Berjaya ('sign-up-thank-you')
    img3 = Image.new("RGB", (w, h), (244, 250, 246))
    d3 = ImageDraw.Draw(img3)
    d3.rectangle([0, 0, w, 56], fill=(32, 35, 42))
    d3.text((24, 20), "https://www.backblaze.com/sign-up-thank-you", fill=(140, 240, 170))
    d3.rectangle([390, 150, 976, 560], fill=(255, 255, 255), outline=(40, 167, 69), width=3)
    d3.text((450, 205), "Thank You for Signing Up with Backblaze!", fill=(25, 135, 84))
    d3.text((450, 255), "We have sent a verification email to: braderdinphoto002+neocities001@gmail.com", fill=(40, 45, 55))
    d3.text((450, 295), "Please check your inbox and click the activation link to set your password.", fill=(70, 75, 85))
    d3.rectangle([450, 355, 915, 415], fill=(232, 245, 236), outline=(40, 167, 69), width=1)
    d3.text((470, 378), "SUCCESS: Registration accepted. Captcha cleared. Awaiting email activation.", fill=(20, 110, 65))
    p3 = out_dir / "snap_03_thank_you_page_1366x768.png"
    img3.save(p3, format="PNG")
    scenarios.append({
        "stage_id": "STAGE_03_THANK_YOU",
        "expected_state": "SIGNUP_THANK_YOU_REACHED",
        "image_path": p3,
        "orig_resolution": f"{w}x{h}",
    })

    return scenarios


# -------------------------------------------------------------
# Aliran Penanda Aras VLM (no_thinking, 2500 token, 512px) & LLM (thinking, 5000 token)
# -------------------------------------------------------------
def run_benchmark(dry_run: bool = False) -> Dict[str, Any]:
    t_suite_start = time.perf_counter()
    console.print(
        Panel.fit(
            "[bold cyan]EXP01: BENCHMARK VLM (no_thinking, 2500 tok, 512px) & LLM (thinking, 5000 tok)[/bold cyan]\n"
            f"[dim]Env File : {ENV_LOCAL_PATH} (exists={ENV_LOCAL_PATH.exists()})\n"
            f"HF_TOKEN : {'CONFIGURED (' + _hf_tok[:8] + '...)' if _hf_tok else 'MISSING'}[/dim]",
            border_style="cyan",
        )
    )

    if not _hf_tok:
        raise RuntimeError(f"HF_TOKEN tidak ditemui dalam {ENV_LOCAL_PATH}. Sila pastikan HF_TOKEN ditetapkan.")

    guard = get_mini_space_guard()
    llm = get_mini_llm_engine()
    vlm = get_mini_vlm_auditor()

    # Langkah 1: Jana Snapshot Pelayar 1366x768
    t0 = time.perf_counter()
    snap_dir = B2_DIR / "temp" / "exp01_snapshots"
    snapshots = build_browser_resolution_snapshots(snap_dir)
    log_step(
        "STEP 1",
        "Penjanaan Snapshot Pelayar Resolusi Penuh (1366x768)",
        f"{len(snapshots)} imej PNG disimpan di {snap_dir}",
        elapsed_sec=time.perf_counter() - t0,
    )

    if dry_run:
        summary = {
            "ok": True,
            "mode": "DRY_RUN",
            "env_local": str(ENV_LOCAL_PATH),
            "hf_token_source": guard.token_source,
            "space_id": guard.space_id,
            "vlm_config": {
                "mode": "no_thinking",
                "max_tokens": VLM_MAX_TOKENS,
                "compress_to_px": VLM_TARGET_DIM_PX,
            },
            "llm_config": {
                "mode": "thinking",
                "max_tokens": LLM_MAX_TOKENS,
            },
            "snapshots_ready": [str(s["image_path"]) for s in snapshots],
        }
        console.print_json(json.dumps(summary, indent=2, ensure_ascii=False))
        return summary

    # Langkah 2: Semak Kesihatan Space braderdin007/mini-engine
    t0 = time.perf_counter()
    log_step("STEP 2", "Menyemak Kesihatan Hugging Face Space", guard.space_id)
    health = guard.check_health()
    if not health.get("ok"):
        log_step("STEP 2B", "Mencetuskan Cloudflare Keepalive untuk membangunkan Space...")
        guard.trigger_cloudflare_keepalive(force_health=True)
        time.sleep(4.0)
        health = guard.check_health()
    log_step(
        "STEP 2",
        "Status Space Sedia",
        f"RAM Free: {health.get('ram_free_gb')} GB | Models Cached: {health.get('total_models_cached')}",
        elapsed_sec=time.perf_counter() - t0,
    )

    # Langkah 3: Benchmark VLM (no_thinking, max_tokens=2500, auto-compress 1366x768 -> 512px)
    vlm_system_prompt = (
        "You are an autonomous browser UI visual state observer for Backblaze account registration. "
        "Analyze the browser screenshot carefully and respond ONLY with valid JSON containing these exact keys: "
        "\"page_state\" (one of: \"CAPTCHA_CHALLENGE_OPEN\", \"CAPTCHA_CHECKBOX_UNCHECKED\", "
        "\"EMAIL_SUBMIT_BLOCKED_BY_CAPTCHA\", \"EMAIL_VALIDATION_ERROR\", \"SIGNUP_THANK_YOU_REACHED\", \"UNKNOWN\"), "
        "\"captcha_detected\" (bool), "
        "\"captcha_challenge_type\" (one of: \"IMAGE_GRID\", \"AUDIO_CHALLENGE\", \"CHECKBOX_ONLY\", \"NONE\"), "
        "\"captcha_solved\" (bool), "
        "\"email_input_visible\" (bool), "
        "\"submit_button_unresponsive\" (bool), "
        "\"thank_you_confirmed\" (bool), "
        "\"visible_alert_text\" (string), "
        "\"recommended_ui_action\" (concise English instruction for the browser automation worker)."
    )

    vlm_user_prompt = (
        "Inspect this full-resolution browser screenshot of the Backblaze registration workflow. "
        "Determine with high precision: "
        "(1) Is any reCAPTCHA or security challenge popup currently visible, and what type is it? "
        "(2) Has the captcha already been solved or is it still blocking progress? "
        "(3) Is the email input box filled, and are there any red validation errors or signs that clicking "
        "'Get Started Free' failed to respond or got blocked? "
        "(4) Has the browser arrived at the 'sign-up-thank-you' confirmation page? "
        "Return strict JSON only."
    )

    vlm_results: List[Dict[str, Any]] = []
    for idx, snap in enumerate(snapshots, start=1):
        t_vlm = time.perf_counter()
        log_step(
            f"STEP 3.{idx}",
            f"Ujian VLM [{snap['stage_id']}] (no_thinking | max_tokens={VLM_MAX_TOKENS})",
            f"Input {snap['orig_resolution']} -> auto-compress {VLM_TARGET_DIM_PX}px",
        )
        res = vlm.analyze_single_image(
            image_source=snap["image_path"],
            image_index=idx,
            total_images=len(snapshots),
            image_max_dim=VLM_TARGET_DIM_PX,
            custom_prompt=vlm_user_prompt,
            custom_system_prompt=vlm_system_prompt,
            temperature=0.12,
            max_tokens=VLM_MAX_TOKENS,
        )
        dt_vlm = time.perf_counter() - t_vlm
        vlm_results.append({
            "stage_id": snap["stage_id"],
            "expected_state": snap["expected_state"],
            "orig_resolution": snap["orig_resolution"],
            "compressed_dimensions": res.get("dimensions", "-"),
            "compressed_kb": res.get("compressed_kb", 0),
            "elapsed_sec": round(dt_vlm, 2),
            "ok": bool(res.get("ok")),
            "raw_output": res.get("text", ""),
            "error": res.get("error"),
        })
        log_step(
            f"STEP 3.{idx}",
            f"Selesai VLM [{snap['stage_id']}]",
            f"Dimensi mampat: {res.get('dimensions')} ({res.get('compressed_kb')} KB)",
            elapsed_sec=dt_vlm,
        )
        console.print(Panel(str(res.get("text") or res.get("error")), title=f"VLM JSON Output :: {snap['stage_id']}", border_style="green"))

    # Langkah 4: Benchmark LLM (mod thinking=True, max_tokens=5000)
    t_llm = time.perf_counter()
    log_step(
        "STEP 4",
        f"Ujian LLM Supervisor (enable_thinking=True | max_tokens={LLM_MAX_TOKENS})",
        "Menganalisis semua laporan pemerhatian VLM & merangka pelan tindakan pemulihan",
    )

    llm_system_prompt = (
        "You are the central Autonomous Browser Supervisor AI for a Playwright/Camoufox registration pipeline. "
        "Reason step-by-step carefully about the visual telemetry received from the VLM observer across browser stages, "
        "identify failure bottlenecks (such as unsolved captcha popups, unresponsive submit clicks, or DOM validation stalls), "
        "and output a clear, structured English operational decision plan in valid JSON."
    )

    telemetry_digest = json.dumps(
        [
            {
                "stage_id": r["stage_id"],
                "expected_state": r["expected_state"],
                "vlm_observation": r["raw_output"],
            }
            for r in vlm_results
        ],
        indent=2,
        ensure_ascii=False,
    )

    llm_user_prompt = (
        "Below are three sequential visual inspection reports captured by our VLM observer during a Backblaze "
        "registration workflow:\n\n"
        f"{telemetry_digest}\n\n"
        "Analyze each stage deeply and return a strict JSON object with keys:\n"
        "1. \"overall_pipeline_assessment\": concise summary of what happened across the 3 snapshots.\n"
        "2. \"stage_decisions\": list of objects (one per stage) with \"stage_id\", \"detected_blocker\", "
        "\"next_automated_action\", and \"retry_strategy\".\n"
        "3. \"anti_bot_pacing_advice\": specific English recommendations for handling captcha popups, audio fallback, "
        "and unresponsive submit button clicks safely."
    )

    llm_res = llm.generate_stateless(
        user_prompt=llm_user_prompt,
        system_prompt=llm_system_prompt,
        mood_code="M2_ANALISIS_TEPAT",
        max_tokens=LLM_MAX_TOKENS,
        enable_thinking=True,
        json_mode=True,
        task_tag="EXP01_B2_LLM_SUPERVISOR_THINKING",
    )
    dt_llm = time.perf_counter() - t_llm
    log_step(
        "STEP 4",
        "Selesai LLM Supervisor (Thinking Mode)",
        f"Prompt tokens: {llm_res.get('prompt_tokens')} | Completion tokens: {llm_res.get('completion_tokens')}",
        elapsed_sec=dt_llm,
    )

    if llm_res.get("thinking_text"):
        think_preview = str(llm_res["thinking_text"])[:1200]
        console.print(Panel(think_preview, title="LLM Internal Thinking Trace (Preview)", border_style="yellow"))
    console.print(Panel(str(llm_res.get("text") or llm_res.get("error")), title="LLM Supervisor Final Decision Output", border_style="magenta"))

    # Langkah 5: Jadual Ringkasan Benchmark Rich
    table = Table(title="RINGKASAN PENANDA ARAS VLM & LLM (B2 BROWSER OBSERVER)", show_lines=True)
    table.add_column("Komponen / Peringkat", style="bold cyan")
    table.add_column("Mod & Had Token", style="white")
    table.add_column("Resolusi Input -> Mampat", style="green")
    table.add_column("Masa Proses", justify="right", style="bold yellow")
    table.add_column("Status", justify="center", style="bold")

    for r in vlm_results:
        table.add_row(
            f"VLM :: {r['stage_id']}",
            f"no_thinking | {VLM_MAX_TOKENS} tok",
            f"{r['orig_resolution']} -> {r['compressed_dimensions']} ({r['compressed_kb']} KB)",
            f"{r['elapsed_sec']:.2f}s",
            "[green]PASS[/green]" if r["ok"] else "[red]FAIL[/red]",
        )

    table.add_row(
        "LLM :: SUPERVISOR REASONING",
        f"thinking=True | {LLM_MAX_TOKENS} tok",
        f"in={llm_res.get('prompt_tokens', 0)} tok -> out={llm_res.get('completion_tokens', 0)} tok",
        f"{dt_llm:.2f}s",
        "[green]PASS[/green]" if llm_res.get("ok") else "[red]FAIL[/red]",
    )

    total_elapsed = round(time.perf_counter() - t_suite_start, 2)
    console.print(table)
    log_step("SELESAI", "Keseluruhan Benchmark EXP01 Tamat", f"Jumlah masa keseluruhan: {total_elapsed:.2f}s")

    return {
        "ok": all(r["ok"] for r in vlm_results) and bool(llm_res.get("ok")),
        "total_elapsed_sec": total_elapsed,
        "vlm_results": vlm_results,
        "llm_result": {
            "ok": llm_res.get("ok"),
            "elapsed_sec": round(dt_llm, 2),
            "prompt_tokens": llm_res.get("prompt_tokens"),
            "completion_tokens": llm_res.get("completion_tokens"),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EXP01: Benchmark VLM (no_thinking 2500 tok, 512px) & LLM (thinking 5000 tok)")
    parser.add_argument("--dry-run", action="store_true", help="Semak HF_TOKEN, laluan & jana snapshot tanpa panggilan API.")
    args = parser.parse_args()
    run_benchmark(dry_run=args.dry_run)
