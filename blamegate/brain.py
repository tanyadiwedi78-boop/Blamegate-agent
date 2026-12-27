"""Two ways to get a diagnosis: a fixed stub, or any OpenAI-compatible endpoint."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

# Gemini's OpenAI-compatible endpoint. The default is the free-tier model checked on
# this key: the larger flash models queued past a 45 second timeout on the same key.
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
API_KEY_VAR = "GEMINI_API_KEY"
DEFAULT_TIMEOUT_S = 90
DEFAULT_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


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


def read_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE lines from a .env file, empty when the file is not there."""
    if not path.exists():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        name, value = text.split("=", 1)
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def api_key_from_env(env_path: Path) -> str:
    """The real environment wins, so a shell export can override the file."""
    from_process = os.environ.get(API_KEY_VAR, "")
    if from_process:
        return from_process
    return read_env_file(env_path).get(API_KEY_VAR, "")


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
    env_path: Path = DEFAULT_ENV_PATH,
) -> dict:
    """One function, two adapters, the same dict out."""
    if mode == "stub":
        if stub_path is None:
            raise ValueError("the stub brain needs a stub_path")
        return parse_answer(ask_stub(stub_path))
    if mode == "http":
        api_key = api_key_from_env(env_path)
        if not api_key:
            raise ValueError("set " + API_KEY_VAR + " in the environment or in .env before using the http brain")
        if not model:
            raise ValueError("pass a model id before using the http brain")
        return parse_answer(ask_http(prompt, base_url, model, api_key, timeout_s))
    raise ValueError("unknown brain mode: " + mode)
