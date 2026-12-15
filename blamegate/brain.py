"""Two ways to get a diagnosis: a fixed stub, or any OpenAI-compatible endpoint."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_TIMEOUT_S = 90


def strip_code_fence(text: str) -> str:
    cleaned = text.strip()
    if not cleaned.startswith("```"):
        return cleaned
    lines = cleaned.splitlines()
    body = lines[1:]
    if body and body[-1].strip().startswith("```"):
        body = body[:-1]
    return "\n".join(body).strip()


def parse_answer(text: str) -> dict:
    cleaned = strip_code_fence(text)
    try:
        answer = json.loads(cleaned)
    except json.JSONDecodeError as error:
        raise ValueError("the answer was not JSON: " + str(error)) from error
    if not isinstance(answer, dict):
        raise ValueError("the answer was not a JSON object")
    return answer


def ask_stub(stub_path: Path) -> str:
    return stub_path.read_text(encoding="utf-8")


def ask_http(prompt: str, base_url: str, model: str, api_key: str, timeout_s: int) -> str:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as error:
        raise RuntimeError("the brain call failed: " + str(error)) from error
    choices = payload.get("choices")
    if not choices:
        raise RuntimeError("the brain returned no choices")
    return choices[0]["message"]["content"]


def get_diagnosis(
    prompt: str,
    mode: str,
    stub_path: Path | None,
    base_url: str,
    model: str,
    timeout_s: int,
) -> dict:
    """One function, two adapters, the same dict out."""
    if mode == "stub":
        if stub_path is None:
            raise ValueError("the stub brain needs a stub_path")
        return parse_answer(ask_stub(stub_path))
    if mode == "http":
        api_key = os.environ.get("BLAMEGATE_API_KEY", "")
        if not api_key:
            raise ValueError("set BLAMEGATE_API_KEY before using the http brain")
        if not model:
            raise ValueError("pass a model id before using the http brain")
        return parse_answer(ask_http(prompt, base_url, model, api_key, timeout_s))
    raise ValueError("unknown brain mode: " + mode)
