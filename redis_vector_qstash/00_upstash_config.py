#!/usr/bin/env python3
"""
Modul 00: Konfigurasi Teras & Penjana Penamaan Pintar Upstash
Membaca kredensial Gmail daripada key_output/email.env dan menyediakan spesifikasi
akaun (001..N) beserta nama servis Redis, Vector, dan QStash.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path("/home/braderdin/stremio-sub-addon/redis_vector_qstash")
KEY_OUTPUT_DIR = BASE_DIR / "key_output"
EMAIL_ENV_PATH = KEY_OUTPUT_DIR / "email.env"
OUTPUT_ENV_PATH = KEY_OUTPUT_DIR / "upstash_acc.env"
TEMP_DIR = BASE_DIR / "temp"
B2_ENV_FALLBACK = Path("/home/braderdin/stremio-sub-addon/B2-ACC-SCRIPT/.env")


def parse_env_file_clean(env_path: Path) -> Dict[str, str]:
    """Membaca fail .env secara selamat tanpa ralat baris komen atau aksara khas."""
    parsed: Dict[str, str] = {}
    if not env_path.exists():
        return parsed
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            continue
        val = val.strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1]
        parsed[key] = val
    return parsed


def load_project_env() -> Dict[str, str]:
    """Memuatkan key_output/email.env secara mutlak serta membaca UPSTASH_PASSWORD."""
    env_data = parse_env_file_clean(EMAIL_ENV_PATH)
    for k, v in env_data.items():
        if k and v:
            os.environ[k] = v

    # Utamakan UPSTASH_PASSWORD terus dari key_output/email.env
    upstash_pass = (
        env_data.get("UPSTASH_PASSWORD")
        or env_data.get("ACCOUNT_PASSWORD")
        or os.getenv("UPSTASH_PASSWORD")
        or ""
    ).strip()

    if not upstash_pass and B2_ENV_FALLBACK.exists():
        b2_data = parse_env_file_clean(B2_ENV_FALLBACK)
        upstash_pass = (b2_data.get("B2_PASSWORD") or "").strip()

    if not upstash_pass:
        raise ValueError(f"UPSTASH_PASSWORD tiada dalam {EMAIL_ENV_PATH}. Sila tetapkan UPSTASH_PASSWORD=...")

    env_data["UPSTASH_PASSWORD"] = upstash_pass
    os.environ["UPSTASH_PASSWORD"] = upstash_pass
    return env_data


_LOADED_ENV = load_project_env()

GMAIL_USER: str = str(_LOADED_ENV.get("GMAIL_USER") or os.getenv("GMAIL_USER") or "").strip()
GMAIL_APP_PASS: str = str(_LOADED_ENV.get("GMAIL_APP_PASS") or os.getenv("GMAIL_APP_PASS") or "").strip()
UPSTASH_PASSWORD: str = str(_LOADED_ENV.get("UPSTASH_PASSWORD") or "").strip()
DEFAULT_BROWSER_ENGINE: str = str(_LOADED_ENV.get("UPSTASH_BROWSER_ENGINE") or "camoufox").strip().lower()

# Templat Emel & Penamaan Pintar
EMAIL_PREFIX: str = str(_LOADED_ENV.get("UPSTASH_EMAIL_PREFIX") or "braderdinphoto002+neocities").strip()
EMAIL_DOMAIN: str = str(_LOADED_ENV.get("UPSTASH_EMAIL_DOMAIN") or "gmail.com").strip()
SERVICE_SUFFIX: str = str(_LOADED_ENV.get("UPSTASH_SERVICE_SUFFIX") or "neocities-bot-din").strip()
DEFAULT_START_INDEX: int = int(_LOADED_ENV.get("UPSTASH_START_INDEX") or "1")
DEFAULT_TOTAL_ACCOUNTS: int = int(_LOADED_ENV.get("UPSTASH_TOTAL_ACCOUNTS") or "9")


def _sanitize_env_prefix(raw_prefix: str, fallback_idx: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(raw_prefix or "").strip()).strip("_").upper()
    return cleaned or fallback_idx


def build_account_spec(
    index: int,
    *,
    email_override: str = "",
    redis_name_override: str = "",
    vector_name_override: str = "",
    qstash_name_override: str = "",
    env_prefix_override: str = "",
) -> Dict[str, Any]:
    """Menjana spesifikasi lengkap akaun dengan sokongan lajur tersuai per baris."""
    idx_str = f"{int(index):03d}"
    env_prefix = _sanitize_env_prefix(env_prefix_override, idx_str)
    email = email_override.strip() or f"{EMAIL_PREFIX}{idx_str}@{EMAIL_DOMAIN}"
    redis_name = redis_name_override.strip() or f"redis-{idx_str}-{SERVICE_SUFFIX}"
    vector_name = vector_name_override.strip() or f"vector-{idx_str}-{SERVICE_SUFFIX}"
    qstash_name = qstash_name_override.strip() or f"qstash-{idx_str}-{SERVICE_SUFFIX}"

    return {
        "index_num": int(index),
        "index": idx_str,
        "env_prefix": env_prefix,
        "email": email,
        "password": UPSTASH_PASSWORD,
        "redis_name": redis_name,
        "redis_region": "ap-southeast-1",       # Singapore (ap-southeast-1)
        "vector_name": vector_name,
        "vector_region": "us-east-1",           # N. Virginia, USA (us-east-1)
        "vector_model": "openai/text-embedding-3-small",
        "qstash_name": qstash_name,
        "qstash_region": "US Region",           # AWS US-EAST-1
        "env_keys": {
            "REDIS_REST_URL": f"REDIS_{env_prefix}_REST_URL",
            "REDIS_REST_TOKEN": f"REDIS_{env_prefix}_REST_TOKEN",
            "REDIS_TCP_URL": f"REDIS_{env_prefix}_TCP_URL",
            "VECTOR_REST_URL": f"VECTOR_{env_prefix}_REST_URL",
            "VECTOR_REST_TOKEN": f"VECTOR_{env_prefix}_REST_TOKEN",
            "QSTASH_URL": f"QSTASH_{env_prefix}_URL",
            "QSTASH_TOKEN": f"QSTASH_{env_prefix}_TOKEN",
            "QSTASH_CURRENT_SIGNING_KEY": f"QSTASH_{env_prefix}_CURRENT_SIGNING_KEY",
            "QSTASH_NEXT_SIGNING_KEY": f"QSTASH_{env_prefix}_NEXT_SIGNING_KEY",
        },
    }


LOCAL_B2_CONFIG_COPY = BASE_DIR / "00_b2_config.py"


def load_custom_accounts_from_b2_copy() -> List[Dict[str, Any]]:
    """Membaca senarai ACCOUNTS_QUEUE (beserta lajur nama servis tersuai) dari 00_b2_config.py."""
    if not LOCAL_B2_CONFIG_COPY.exists():
        return []
    try:
        ns: Dict[str, Any] = {}
        code_txt = LOCAL_B2_CONFIG_COPY.read_text(encoding="utf-8")
        exec(compile(code_txt, str(LOCAL_B2_CONFIG_COPY), "exec"), ns)
        raw_q = ns.get("ACCOUNTS_QUEUE") or []
        specs: List[Dict[str, Any]] = []
        for pos, item in enumerate(raw_q, 1):
            raw_idx = str(item.get("index") or item.get("acc_num") or pos).strip()
            raw_email = str(item.get("email") or "").strip()
            if not raw_email:
                continue
            idx_num = int(raw_idx) if raw_idx.isdigit() else pos
            spec = build_account_spec(
                idx_num,
                email_override=raw_email,
                redis_name_override=str(item.get("redis_name") or ""),
                vector_name_override=str(item.get("vector_name") or ""),
                qstash_name_override=str(item.get("qstash_name") or ""),
                env_prefix_override=str(item.get("env_prefix") or raw_idx),
            )
            specs.append(spec)
        return specs
    except Exception as exc:
        print(f"[!] Amaran bacaan ACCOUNTS_QUEUE dari 00_b2_config.py: {exc}")
        return []


def get_accounts_queue(start_idx: int = DEFAULT_START_INDEX, count: int = DEFAULT_TOTAL_ACCOUNTS) -> List[Dict[str, Any]]:
    """
    Mengutamakan senarai ACCOUNTS_QUEUE dalam redis_vector_qstash/00_b2_config.py
    supaya pengguna mudah menambah/mengubah emel; jatuh balik ke janaan automatik jika kosong.
    """
    custom_specs = load_custom_accounts_from_b2_copy()
    if custom_specs:
        return custom_specs
    return [build_account_spec(i) for i in range(start_idx, start_idx + count)]


def mask_secret(val: str, visible: int = 4) -> str:
    if not val:
        return ""
    if len(val) <= visible * 2:
        return "*" * len(val)
    return f"{val[:visible]}...{val[-visible:]}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upstash Config & Naming Generator")
    parser.add_argument("--dry-run", action="store_true", help="Semak bacaan email.env & janaan spesifikasi akaun.")
    parser.add_argument("--index", type=int, default=1, help="Indeks akaun contoh (lalai: 1).")
    args = parser.parse_args()

    if args.dry_run:
        sample = build_account_spec(args.index)
        print(json.dumps({
            "ok": True,
            "module": "00_upstash_config",
            "email_env_exists": EMAIL_ENV_PATH.exists(),
            "gmail_user_configured": bool(GMAIL_USER),
            "gmail_user_masked": mask_secret(GMAIL_USER, 5),
            "gmail_app_pass_configured": bool(GMAIL_APP_PASS),
            "upstash_password_from_email_env": bool(_LOADED_ENV.get("UPSTASH_PASSWORD")),
            "upstash_password_masked": mask_secret(UPSTASH_PASSWORD, 3),
            "default_browser_engine": DEFAULT_BROWSER_ENGINE,
            "output_env_path": str(OUTPUT_ENV_PATH),
            "local_b2_config_copy_exists": LOCAL_B2_CONFIG_COPY.exists(),
            "accounts_in_queue_count": len(get_accounts_queue()),
            "accounts_emails_preview": [a["email"] for a in get_accounts_queue()],
            "sample_account": {k: v for k, v in sample.items() if k != "password"},
        }, indent=2, ensure_ascii=False))
