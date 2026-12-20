#!/usr/bin/env python3
"""
Modul 06: Penulis Kredensial Tersusun ke upstash_acc.env
Menyimpan dan mengemas kini kunci Redis, Vector, dan QStash mengikut format blok
komen dan pemboleh ubah pintar tanpa mencipta duplikasi bagi akaun yang sama.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

cfg = importlib.import_module("00_upstash_config")


def format_account_env_block(acc_spec: Dict[str, Any], credentials: Dict[str, str]) -> str:
    """Membina blok teks .env tepat mengikut format penamaan pintar pengguna."""
    pfx = acc_spec.get("env_prefix") or acc_spec["index"]
    lines = [
        f"# {acc_spec['email']}",
        f"# {acc_spec['redis_name']}",
        f"# {acc_spec['vector_name']}",
        f"# {acc_spec['qstash_name']}",
        "",
        f"REDIS_{pfx}_REST_URL={credentials.get('REDIS_REST_URL', '').strip()}",
        f"REDIS_{pfx}_REST_TOKEN={credentials.get('REDIS_REST_TOKEN', '').strip()}",
        f"REDIS_{pfx}_TCP_URL={credentials.get('REDIS_TCP_URL', '').strip()}",
        f"VECTOR_{pfx}_REST_URL={credentials.get('VECTOR_REST_URL', '').strip()}",
        f"VECTOR_{pfx}_REST_TOKEN={credentials.get('VECTOR_REST_TOKEN', '').strip()}",
        f"QSTASH_{pfx}_URL={credentials.get('QSTASH_URL', '').strip()}",
        f"QSTASH_{pfx}_TOKEN={credentials.get('QSTASH_TOKEN', '').strip()}",
        f"QSTASH_{pfx}_CURRENT_SIGNING_KEY={credentials.get('QSTASH_CURRENT_SIGNING_KEY', '').strip()}",
        f"QSTASH_{pfx}_NEXT_SIGNING_KEY={credentials.get('QSTASH_NEXT_SIGNING_KEY', '').strip()}",
    ]
    return "\n".join(lines)


def upsert_account_to_env(
    acc_spec: Dict[str, Any],
    credentials: Dict[str, str],
    target_path: Path = cfg.OUTPUT_ENV_PATH,
) -> Path:
    """
    Menulis atau menggantikan blok akaun tertentu dalam upstash_acc.env
    supaya setiap akaun tersusun kemas tanpa baris berganda.
    """
    target_path.parent.mkdir(parents=True, exist_ok=True)
    pfx = acc_spec.get("env_prefix") or acc_spec["index"]

    # Gabungkan dengan nilai sedia ada dalam fail .env supaya kemas kini satu-persatu tidak memadam kunci lain
    merged_for_account: Dict[str, str] = {}
    if target_path.exists():
        existing_map = cfg.parse_env_file_clean(target_path)
        for logical_k, env_var_name in (acc_spec.get("env_keys") or {}).items():
            old_val = existing_map.get(env_var_name, "").strip()
            if old_val:
                merged_for_account[logical_k] = old_val
    for k, v in credentials.items():
        if str(v or "").strip():
            merged_for_account[k] = str(v).strip()

    new_block = format_account_env_block(acc_spec, merged_for_account)

    existing = target_path.read_text(encoding="utf-8") if target_path.exists() else ""

    block_pattern = re.compile(
        rf"(?ms)^#\s*{re.escape(acc_spec['email'])}\s*\n"
        rf"(?:#[^\n]*\n){{1,4}}\s*"
        rf"REDIS_{re.escape(pfx)}_REST_URL=.*?\n"
        rf"QSTASH_{re.escape(pfx)}_NEXT_SIGNING_KEY=[^\n]*"
    )

    if block_pattern.search(existing):
        updated = block_pattern.sub(new_block, existing, count=1)
    else:
        trimmed = existing.rstrip()
        updated = f"{trimmed}\n\n{new_block}\n" if trimmed else f"{new_block}\n"

    target_path.write_text(updated, encoding="utf-8")
    print(f"[✓] [ENV WRITER] Blok Akaun [{acc_spec['index']}] ({acc_spec['email']}) disimpan ke: {target_path}")
    return target_path


def is_account_completed_in_env(acc_spec: Dict[str, Any], target_path: Path = cfg.OUTPUT_ENV_PATH) -> bool:
    """Menyemak sama ada kesemua 9 kunci bagi spesifikasi akaun ini sudah lengkap dalam upstash_acc.env."""
    if not target_path.exists():
        return False
    env_map = cfg.parse_env_file_clean(target_path)
    env_keys = acc_spec.get("env_keys") or {}
    return bool(env_keys) and all(bool(env_map.get(k, "").strip()) for k in env_keys.values())


def get_completed_account_indices(target_path: Path = cfg.OUTPUT_ENV_PATH) -> List[str]:
    """Mengesan senarai indeks akaun dalam giliran yang telah lengkap kesemua 9 kunci."""
    if not target_path.exists():
        return []
    completed: List[str] = []
    for spec in cfg.get_accounts_queue():
        if is_account_completed_in_env(spec, target_path):
            completed.append(spec["index"])
    return completed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upstash .env Writer & Validator")
    parser.add_argument("--dry-run", action="store_true", help="Papar pratonton blok .env tanpa mengubah fail sebenar.")
    args = parser.parse_args()

    if args.dry_run:
        sample_spec = cfg.build_account_spec(1)
        sample_creds = {
            "REDIS_REST_URL": "https://sample-redis.upstash.io",
            "REDIS_REST_TOKEN": "AX_SAMPLE_REDIS_TOKEN",
            "REDIS_TCP_URL": "rediss://default:AX_SAMPLE@sample-redis.upstash.io:6379",
            "VECTOR_REST_URL": "https://sample-vector-us1-vector.upstash.io",
            "VECTOR_REST_TOKEN": "AB_SAMPLE_VECTOR_TOKEN",
            "QSTASH_URL": "https://qstash-us-east-1.upstash.io",
            "QSTASH_TOKEN": "eyJ_SAMPLE_QSTASH_TOKEN",
            "QSTASH_CURRENT_SIGNING_KEY": "sig_current_sample",
            "QSTASH_NEXT_SIGNING_KEY": "sig_next_sample",
        }
        print(json.dumps({
            "ok": True,
            "module": "06_upstash_env_writer",
            "target_env_file": str(cfg.OUTPUT_ENV_PATH),
            "completed_accounts": get_completed_account_indices(),
        }, indent=2, ensure_ascii=False))
