#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ==============================================================================
# PEMBERITAHUAN (PROJEK: STREMIO-SUB-ADDON — MODUL VISION UTAMA)
# ------------------------------------------------------------------------------
# Lokasi      : /home/braderdin/stremio-sub-addon/core/aya_vision_client.py
# Model       : c4ai-aya-vision-32b (Cohere Aya Vision 32B)
# Endpoint    : POST /cohere/chat (melalui proksi HF Space mini-engine)
# Fungsi      : Modul Vision utama menggantikan F03_hf_qwen35_vlm_auditor.py.
#               - Semua imej asal (Path / str / bytes / PIL / data URL) akan
#                 dikompress automatik ke 512px PNG lossless kualiti tinggi
#                 (LANCZOS + autocontrast + UnsharpMask + compress_level=0).
#               - Menyokong prompt & system_prompt bebas dari mana-mana fail
#                 Python pengimport.
#               - Medan `thinking` sengaja tidak dihantar (elak HTTP 400).
# Kredensial  : Auto-baca mengikut urutan (tiada token di-hardcode):
#               1. os.environ (COHERE_HF_BASE_URL / COHERE_HF_TOKEN)
#               2. /home/braderdin/stremio-sub-addon/.env.local
#               3. /home/braderdin/playground-canvas/.env.local
# ==============================================================================

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from PIL import Image, ImageFilter, ImageOps

# [PENANDA FUNGSI: AYA_VISION_CONSTANTS]
DEFAULT_MODEL = "c4ai-aya-vision-32b"
DEFAULT_HF_BASE_URL = "https://braderdin007-mini-engine.hf.space"
CONTEXT_WINDOW = 16_384
MAX_OUTPUT_CEILING = 4_096
DEFAULT_MAX_TOKENS = 1_024
DEFAULT_IMAGE_DIM_PX = 512
MAX_IMAGES_PER_REQ = 20
MAX_TOTAL_IMAGE_BYTES = 20 * 1024 * 1024
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILES: Tuple[Path, ...] = (
    PROJECT_ROOT / ".env.local",
    Path("/home/braderdin/playground-canvas/.env.local"),
)

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", flags=re.IGNORECASE | re.MULTILINE)


# [PENANDA FUNGSI: AYA_VISION_ENV_RESOLVER]
def _load_env_file(path: Path) -> Dict[str, str]:
    vals: Dict[str, str] = {}
    if not path.is_file():
        return vals
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and v:
            vals[k] = v
    return vals


def resolve_credentials(
    env_files: Tuple[Path, ...] = DEFAULT_ENV_FILES,
) -> Tuple[str, str, str]:
    base_url = (os.environ.get("COHERE_HF_BASE_URL") or "").strip()
    token = (os.environ.get("COHERE_HF_TOKEN") or "").strip()
    source = "os.environ" if (base_url and token) else ""

    if not base_url or not token:
        for env_path in env_files:
            if not env_path.is_file():
                continue
            env_vals = _load_env_file(env_path)
            if not base_url and env_vals.get("COHERE_HF_BASE_URL"):
                base_url = env_vals["COHERE_HF_BASE_URL"].strip()
                source = source or f"file:{env_path}"
            if not token and env_vals.get("COHERE_HF_TOKEN"):
                token = env_vals["COHERE_HF_TOKEN"].strip()
                source = f"file:{env_path}"
            if base_url and token:
                break

    if not token:
        token = (os.environ.get("SSE_HF_TOKEN") or os.environ.get("HF_TOKEN") or "").strip()
        if token and not source:
            source = "os.environ:fallback_hf_token"

    if not base_url:
        base_url = DEFAULT_HF_BASE_URL
    if not token:
        raise RuntimeError(
            "COHERE_HF_TOKEN tidak ditemui dalam os.environ, "
            "stremio-sub-addon/.env.local, atau playground-canvas/.env.local."
        )

    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3].rstrip("/")
    return root, token, source or "default"


# [PENANDA FUNGSI: AYA_VISION_IMAGE_COMPRESS_512_PNG]
def prepare_png_512_data_url(
    image_source: Union[str, Path, bytes, Image.Image],
    max_dim_px: int = DEFAULT_IMAGE_DIM_PX,
    enhance_text: bool = False,
) -> Dict[str, Any]:
    """
    Kompress sebarang imej asal ke PNG lossless kualiti tinggi dengan sisi
    terpanjang maksimum `max_dim_px` (lalai 512px) untuk dihantar ke Aya Vision.
    """
    cap_dim = max(128, min(1024, int(max_dim_px)))

    if isinstance(image_source, Image.Image):
        im_orig = image_source.copy()
    elif isinstance(image_source, bytes):
        im_orig = Image.open(io.BytesIO(image_source))
    else:
        src_str = str(image_source).strip()
        if src_str.startswith(("http://", "https://")):
            return {
                "data_url": src_str,
                "orig_dimensions": "remote",
                "dimensions": "remote",
                "compressed_kb": 0.0,
                "byte_size": 0,
            }
        if src_str.startswith("data:image/") and "," in src_str[:120]:
            raw = base64.b64decode(src_str.split(",", 1)[1])
            im_orig = Image.open(io.BytesIO(raw))
        else:
            p = Path(src_str)
            if not p.is_file():
                raise FileNotFoundError(f"Fail imej tidak dijumpai: {p}")
            if p.suffix.lower() not in ALLOWED_IMAGE_EXTS:
                raise ValueError(f"Format imej tidak disokong ({p.suffix}). Guna: {sorted(ALLOWED_IMAGE_EXTS)}")
            im_orig = Image.open(p)

    with im_orig:
        rgb = im_orig.convert("RGB")
        orig_w, orig_h = rgb.size
        if max(orig_w, orig_h) > cap_dim:
            rgb.thumbnail((cap_dim, cap_dim), Image.Resampling.LANCZOS)
        if enhance_text:
            rgb = ImageOps.autocontrast(rgb, cutoff=1)
            rgb = rgb.filter(ImageFilter.UnsharpMask(radius=1.0, percent=120, threshold=2))
        new_w, new_h = rgb.size
        buf = io.BytesIO()
        rgb.save(buf, format="PNG", compress_level=0, optimize=True)
        raw_png = buf.getvalue()

    b64 = base64.b64encode(raw_png).decode("ascii")
    return {
        "data_url": f"data:image/png;base64,{b64}",
        "orig_dimensions": f"{orig_w}x{orig_h}",
        "dimensions": f"{new_w}x{new_h}",
        "compressed_kb": round(len(raw_png) / 1024.0, 2),
        "byte_size": len(raw_png),
    }


def _extract_text_from_response(data: Dict[str, Any]) -> str:
    if isinstance(data.get("text"), str) and data["text"].strip():
        return data["text"].strip()
    msg_content = (data.get("message") or {}).get("content", [])
    if isinstance(msg_content, list):
        parts = [
            str(b.get("text", ""))
            for b in msg_content
            if isinstance(b, dict) and b.get("type") == "text"
        ]
        return "".join(parts).strip()
    return str(msg_content or "").strip()


def _parse_json_safe(raw_text: str) -> Optional[Dict[str, Any]]:
    cleaned = _CODE_FENCE_RE.sub("", str(raw_text or "")).strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    i0 = cleaned.find("{")
    i1 = cleaned.rfind("}")
    if i0 != -1 and i1 > i0:
        try:
            obj = json.loads(cleaned[i0 : i1 + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


# [PENANDA FUNGSI: AYA_VISION_CONFIG]
@dataclass
class AyaVisionConfig:
    model: str = DEFAULT_MODEL
    system_prompt: Optional[str] = None
    max_tokens: int = DEFAULT_MAX_TOKENS
    temperature: float = 0.3
    p: Optional[float] = None
    k: Optional[int] = None
    frequency_penalty: Optional[float] = None
    presence_penalty: Optional[float] = None
    seed: Optional[int] = None
    stop_sequences: List[str] = field(default_factory=list)
    image_max_dim: int = DEFAULT_IMAGE_DIM_PX
    image_detail: str = "auto"  # "low" | "high" | "auto"
    enhance_text: bool = False
    session_id: Optional[str] = None
    timeout_sec: int = 90


# [PENANDA FUNGSI: AYA_VISION_MAIN_CLIENT]
class AyaVisionClient:
    """Klien Vision utama Cohere Aya Vision 32B (auto 512px PNG lossless)."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        default_config: Optional[AyaVisionConfig] = None,
    ) -> None:
        if base_url and token:
            root = base_url.rstrip("/")
            if root.endswith("/v1"):
                root = root[:-3].rstrip("/")
            self.root_url, self.token, self.cred_source = root, token.strip(), "explicit"
        else:
            self.root_url, self.token, self.cred_source = resolve_credentials()
        self.default_config = default_config or AyaVisionConfig()

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "stremio-sub-addon-aya-vision/1.0",
        }

    def _post_json(self, path: str, payload: Dict[str, Any], timeout_sec: int) -> Dict[str, Any]:
        req = urllib.request.Request(
            f"{self.root_url}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HF Proxy HTTP {e.code} ({path}): {raw[:400]}") from e

    def chat(
        self,
        prompt: str,
        images: Optional[List[Union[str, Path, bytes, Image.Image]]] = None,
        system_prompt: Optional[str] = None,
        config: Optional[AyaVisionConfig] = None,
        response_format: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        cfg = config or self.default_config
        max_tok = max(1, min(int(cfg.max_tokens), MAX_OUTPUT_CEILING))
        detail_val = cfg.image_detail if cfg.image_detail in ("low", "high", "auto") else "auto"

        sys_p = system_prompt if system_prompt is not None else cfg.system_prompt
        messages: List[Dict[str, Any]] = []
        if sys_p:
            messages.append({"role": "system", "content": str(sys_p).strip()})

        prep_meta: List[Dict[str, Any]] = []
        img_blocks: List[Dict[str, Any]] = []
        if images:
            if len(images) > MAX_IMAGES_PER_REQ:
                raise ValueError(f"Maksimum {MAX_IMAGES_PER_REQ} imej setiap panggilan.")
            total_bytes = 0
            for img in images:
                prep = prepare_png_512_data_url(
                    img,
                    max_dim_px=cfg.image_max_dim,
                    enhance_text=cfg.enhance_text,
                )
                total_bytes += int(prep["byte_size"])
                if total_bytes > MAX_TOTAL_IMAGE_BYTES:
                    raise ValueError("Jumlah saiz imej melebihi had rasmi 20 MB Cohere.")
                prep_meta.append(
                    {
                        "orig_dimensions": prep["orig_dimensions"],
                        "dimensions": prep["dimensions"],
                        "compressed_kb": prep["compressed_kb"],
                    }
                )
                img_blocks.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": prep["data_url"], "detail": detail_val},
                    }
                )

        if img_blocks:
            user_content: Any = [{"type": "text", "text": str(prompt)}, *img_blocks]
        else:
            user_content = str(prompt)
        messages.append({"role": "user", "content": user_content})

        payload: Dict[str, Any] = {
            "model": cfg.model,
            "messages": messages,
            "max_tokens": max_tok,
            "temperature": float(cfg.temperature),
        }
        if cfg.p is not None:
            payload["p"] = float(cfg.p)
        if cfg.k is not None:
            payload["k"] = int(cfg.k)
        if cfg.frequency_penalty is not None:
            payload["frequency_penalty"] = float(cfg.frequency_penalty)
        if cfg.presence_penalty is not None:
            payload["presence_penalty"] = float(cfg.presence_penalty)
        if cfg.seed is not None:
            payload["seed"] = int(cfg.seed)
        if cfg.stop_sequences:
            payload["stop_sequences"] = list(cfg.stop_sequences)
        if cfg.session_id:
            payload["session_id"] = cfg.session_id
        if response_format and not str(cfg.model).lower().startswith(("c4ai-aya-vision", "aya-vision")):
            payload["response_format"] = response_format

        data = self._post_json("/cohere/chat", payload, timeout_sec=cfg.timeout_sec)
        data["_image_prep"] = prep_meta
        return data

    def describe_image(
        self,
        images: List[Union[str, Path, bytes, Image.Image]],
        prompt: str = "Describe this image clearly and concisely.",
        system_prompt: Optional[str] = None,
        config: Optional[AyaVisionConfig] = None,
    ) -> str:
        data = self.chat(prompt=prompt, images=images, system_prompt=system_prompt, config=config)
        return _extract_text_from_response(data)

    def generate_json(
        self,
        prompt: str,
        images: Optional[List[Union[str, Path, bytes, Image.Image]]] = None,
        schema: Optional[Dict[str, Any]] = None,
        system_prompt: Optional[str] = None,
        config: Optional[AyaVisionConfig] = None,
    ) -> Any:
        rf: Dict[str, Any] = {"type": "json_object"}
        if schema:
            rf["json_schema"] = schema
        data = self.chat(
            prompt=prompt,
            images=images,
            system_prompt=system_prompt,
            config=config,
            response_format=rf,
        )
        text = _extract_text_from_response(data)
        parsed = _parse_json_safe(text)
        return parsed if parsed is not None else json.loads(text)

    # [PENANDA FUNGSI: AYA_VISION_COMPAT_F03]
    def analyze_single_image(
        self,
        *,
        image_source: Union[str, Path, bytes, Image.Image],
        image_index: int = 1,
        total_images: int = 1,
        image_max_dim: int = DEFAULT_IMAGE_DIM_PX,
        topic_hint: str = "",
        custom_prompt: str = "",
        custom_system_prompt: str = "",
        temperature: float = 0.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        image_detail: str = "auto",
        json_mode: bool = False,
    ) -> Dict[str, Any]:
        """Antaramuka serasi F03 dengan auto-kompress 512px PNG & prompt bebas."""
        t0 = time.perf_counter()
        is_custom = bool(str(custom_prompt or "").strip())
        if is_custom:
            sys_p = str(custom_system_prompt or "").strip() or None
            usr_p = str(custom_prompt).strip()
        else:
            sys_p = (
                "You are a precise English visual OCR and scene inspector. "
                "Extract all visible text accurately, list main objects, and describe "
                "the background colors, lighting, and setting clearly."
            )
            hint_line = f" Context hint: {topic_hint.strip()}." if topic_hint.strip() else ""
            usr_p = f"Inspect image [{image_index}/{total_images}].{hint_line}"

        cfg = AyaVisionConfig(
            model=self.default_config.model,
            system_prompt=sys_p,
            max_tokens=max_tokens,
            temperature=temperature,
            image_max_dim=image_max_dim,
            image_detail=image_detail,
            enhance_text=self.default_config.enhance_text,
            timeout_sec=self.default_config.timeout_sec,
        )
        try:
            rf = {"type": "json_object"} if json_mode else None
            data = self.chat(prompt=usr_p, images=[image_source], system_prompt=sys_p, config=cfg, response_format=rf)
            clean_txt = _extract_text_from_response(data)
            prep_info = (data.get("_image_prep") or [{}])[0]
            return {
                "ok": True,
                "model": cfg.model,
                "image_index": image_index,
                "total_images": total_images,
                "orig_dimensions": prep_info.get("orig_dimensions", ""),
                "dimensions": prep_info.get("dimensions", ""),
                "compressed_kb": prep_info.get("compressed_kb", 0.0),
                "text": clean_txt,
                "ocr_report": clean_txt,
                "raw_text": clean_txt,
                "word_count": len(clean_txt.split()),
                "elapsed_sec": round(time.perf_counter() - t0, 2),
                "key_index": data.get("key_index"),
                "space_metrics": data.get("usage") or {},
                "error": None,
            }
        except Exception as exc:
            return {
                "ok": False,
                "model": cfg.model,
                "dimensions": "",
                "compressed_kb": 0.0,
                "text": "",
                "ocr_report": "",
                "elapsed_sec": round(time.perf_counter() - t0, 2),
                "space_metrics": {},
                "error": str(exc),
            }

    def get_status(self) -> Dict[str, Any]:
        req = urllib.request.Request(
            f"{self.root_url}/cohere/status",
            headers=self._headers(),
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    def get_settings_summary(self) -> Dict[str, Any]:
        return {
            "module": "core.aya_vision_client",
            "model": self.default_config.model,
            "context_window": CONTEXT_WINDOW,
            "max_output_ceiling": MAX_OUTPUT_CEILING,
            "default_image_dim_px": self.default_config.image_max_dim,
            "image_format": "PNG lossless (compress_level=0)",
            "enhance_text": self.default_config.enhance_text,
            "thinking_enabled": False,
            "cred_source": self.cred_source,
            "cohere_token_configured": bool(self.token),
        }


# [PENANDA FUNGSI: AYA_VISION_SINGLETON_AND_ALIAS]
_DEFAULT_CLIENT: Optional[AyaVisionClient] = None


def get_aya_vision_client(default_config: Optional[AyaVisionConfig] = None) -> AyaVisionClient:
    global _DEFAULT_CLIENT
    if default_config is not None:
        return AyaVisionClient(default_config=default_config)
    if _DEFAULT_CLIENT is None:
        _DEFAULT_CLIENT = AyaVisionClient()
    return _DEFAULT_CLIENT


def get_mini_vlm_auditor() -> AyaVisionClient:
    """Alias serasi supaya mana-mana skrip gaya F03 boleh terus import."""
    return get_aya_vision_client()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Modul Utama Aya Vision 32B (512px PNG lossless)")
    parser.add_argument("--dry-run", action="store_true", help="Papar ringkasan tetapan tanpa panggil API.")
    args = parser.parse_args()
    print(json.dumps(get_aya_vision_client().get_settings_summary(), indent=2, ensure_ascii=False))
