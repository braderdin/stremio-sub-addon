#!/usr/bin/env python3
"""
X00_llm_client_a1.py — Smart LLM Client for B2 Automation
OpenAI-compatible HTTP client (httpx) with two modes:
  • AGENT (tool calling, reasoning)      → temp=0.6, top_p=0.95, max_tokens=32k
  • JSON_STRICT (extraction, validation) → temp=0.0, top_p=1.0, max_tokens=8k

All prompts loaded from TEST_A1/prompts/*.txt (English).
"""
import os
import json
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Literal

import httpx
from dotenv import load_dotenv

# ================= INTERNAL CONFIG =================
_ROOT = Path(__file__).resolve().parent           # .../TEST_A1
_PROMPT_DIR = _ROOT / "prompts"
_ENV_PATH = Path("/home/braderdin/stremio-sub-addon/.env.local")

# Load .env once
load_dotenv(dotenv_path=_ENV_PATH, override=True)

_BASE_URL = os.getenv("OPR_HF_BASE_URL")
_API_KEY = os.getenv("OPR_HF_TOKEN")
_MODEL_ID = os.getenv("OPR_MODEL_ID")

if not all([_BASE_URL, _API_KEY, _MODEL_ID]):
    raise RuntimeError("Missing OPR_HF_BASE_URL / OPR_HF_TOKEN / OPR_MODEL_ID in .env.local")

# Narrowed types for Pylance
assert _BASE_URL is not None
assert _API_KEY is not None
assert _MODEL_ID is not None


# ================= DOM ANALYSIS HELPER =================
async def capture_axtree(page, max_nodes: int = 200) -> dict:
    """Capture accessibility tree from Playwright page, truncated to max_nodes."""
    try:
        # Get root element (body)
        root = await page.query_selector("body")
        if not root:
            return {}
        ax_tree = await page.accessibility.snapshot(root=root, interesting_only=True)
        return _truncate_axtree(ax_tree, max_nodes)
    except Exception:
        return {}

def _truncate_axtree(node: dict, max_nodes: int, count: int = 0) -> dict:
    """Recursively truncate AXTree to max_nodes, keep interactive elements."""
    if count >= max_nodes:
        return {"role": "truncated", "name": f"... ({max_nodes} node limit)"}
    count += 1
    if not isinstance(node, dict):
        return node
    # Keep only relevant fields
    keep_keys = {"role", "name", "value", "description", "checked", "disabled", "editable", "required", "selected", "level", "children"}
    filtered = {k: v for k, v in node.items() if k in keep_keys}
    if "children" in filtered and isinstance(filtered["children"], list):
        new_children = []
        for child in filtered["children"]:
            if count >= max_nodes:
                break
            new_children.append(_truncate_axtree(child, max_nodes, count))
            count += 1
        filtered["children"] = new_children
    return filtered

async def llm_get_selector(
    page,
    objective: str,
    context: str = "",
    max_nodes: int = 150,
) -> tuple[str, float, str]:
    """
    Capture AXTree, call LLM (agent mode) to get resilient selector.
    Returns: (selector, confidence, reasoning)
    """
    ax_tree = await capture_axtree(page, max_nodes)
    if not ax_tree:
        return "", 0.0, "AXTree capture failed"

    try:
        result, _ = llm_agent("analyze_dom",
            objective=objective,
            ax_tree_json=json.dumps(ax_tree, ensure_ascii=False),
            context=context,
        )
        selector = result.get("selector", "")
        confidence = float(result.get("confidence", 0.0))
        reasoning = result.get("reasoning", "")
        return selector, confidence, reasoning
    except Exception as e:
        return "", 0.0, f"LLM error: {e}"

# Sync wrapper for non-async contexts (handles existing event loop)
def llm_get_selector_sync(
    page,
    objective: str,
    context: str = "",
    max_nodes: int = 150,
) -> tuple[str, float, str]:
    """Sync wrapper - run async in existing or new event loop."""
    import asyncio
    try:
        loop = asyncio.get_running_loop()
        # If loop is running, we can't use run_until_complete
        # Create a task and run it in a new thread with its own loop
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(asyncio.run, llm_get_selector(page, objective, context, max_nodes))
            return future.result(timeout=60)
    except RuntimeError:
        # No running loop, safe to create new one
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(llm_get_selector(page, objective, context, max_nodes))
        finally:
            loop.close()

# ================= PROMPT LOADER =================
def _load_prompt(name: str) -> str:
    """Load prompt from TEST_A1/prompts/{name}.txt"""
    path = _PROMPT_DIR / f"{name}.txt"
    if not path.is_file():
        raise FileNotFoundError(f"Prompt not found: {path}")
    return path.read_text(encoding="utf-8").strip()

# ================= CORE HTTP CALL =================
def _call_llm_http(
    messages: List[Dict[str, str]],
    temperature: float,
    top_p: float,
    max_tokens: int,
    reasoning_effort: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Raw HTTP call to /v1/chat/completions"""
    base = _BASE_URL.rstrip("/")  # type: ignore[union-attr]
    url = base + "/chat/completions" if base.endswith("/v1") else base + "/v1/chat/completions"

    headers = {
        "Authorization": f"Bearer {_API_KEY}",
        "Content-Type": "application/json",
    }
    payload: Dict[str, Any] = {
        "model": _MODEL_ID,
        "messages": messages,
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if reasoning_effort:
        payload["extra_body"] = {"reasoning_effort": reasoning_effort}

    with httpx.Client(timeout=120.0) as client:
        resp = client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()

    content = data["choices"][0]["message"]["content"] or ""
    usage = data.get("usage", {})
    return content, usage

# ================= PUBLIC API =================
Mode = Literal["agent", "json_strict"]

def llm_complete(
    prompt_name: str,
    mode: Mode = "agent",
    **format_kwargs: Any,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    High-level helper:
      1. Load prompt template from prompts/{prompt_name}.txt
      2. Format with format_kwargs (if any)
      3. Call LLM with mode-specific params
      4. Return (parsed_json, usage_dict)

    Raises:
        json.JSONDecodeError if response not valid JSON
        httpx.HTTPStatusError on API error
    """
    # Load & format system + user prompt
    raw = _load_prompt(prompt_name)
    # Expect prompt file to contain two sections separated by "===USER==="
    if "===USER===" in raw:
        sys_part, user_part = raw.split("===USER===", 1)
        system_prompt = sys_part.strip()
        user_prompt = user_part.strip().format(**format_kwargs)
    else:
        # Fallback: whole file as user prompt, default system
        system_prompt = "You are a precise automation assistant. Reply ONLY with valid JSON."
        user_prompt = raw.format(**format_kwargs)

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    if mode == "agent":
        content, usage = _call_llm_http(
            messages, temperature=0.6, top_p=0.95, max_tokens=32000, reasoning_effort="medium"
        )
    else:  # json_strict
        content, usage = _call_llm_http(
            messages, temperature=0.0, top_p=1.0, max_tokens=8000, reasoning_effort=None
        )

    parsed = json.loads(content)
    return parsed, usage

# ================= CONVENIENCE FUNCTIONS =================
def llm_agent(prompt_name: str, **kwargs: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Shortcut for AGENT mode (tool calling)."""
    return llm_complete(prompt_name, mode="agent", **kwargs)

def llm_json(prompt_name: str, **kwargs: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Shortcut for JSON_STRICT mode (extraction)."""
    return llm_complete(prompt_name, mode="json_strict", **kwargs)

# ================= CLI TEST =================
if __name__ == "__main__":
    # Quick self-test: python -m TEST_A1.X00_llm_client_a1
    print("🧪 Self-test: llm_json('extract_bucket_info')")
    try:
        result, usage = llm_json("extract_bucket_info", text="Bucket 'test-123' created 2024-12-31 10:00:00 UTC with CORS enabled.")
        print("✅ Parsed:", json.dumps(result, indent=2))
        print("📊 Usage:", usage)
    except Exception as e:
        print("❌ Error:", e)
        sys.exit(1)
