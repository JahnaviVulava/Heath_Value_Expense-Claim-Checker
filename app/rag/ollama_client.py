"""Minimal local Ollama client using its JSON-schema structured-output API."""

import json
from urllib.error import URLError
from urllib.request import Request, urlopen


class LocalModelUnavailable(RuntimeError):
    pass


def generate_json(*, base_url: str, model: str, timeout: int, output_schema: dict, system_prompt: str, user_data: dict) -> dict:
    body = json.dumps({
        "model": model,
        "stream": False,
        "format": output_schema,
        "options": {"temperature": 0.1},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_data, ensure_ascii=False)},
        ],
    }, ensure_ascii=False).encode("utf-8")
    request = Request(f"{base_url}/api/chat", data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(1_000_001)
    except (URLError, TimeoutError, OSError):
        raise LocalModelUnavailable("Local explanation model is unavailable.") from None
    if len(raw) > 1_000_000:
        raise LocalModelUnavailable("Local explanation model returned an oversized response.")
    try:
        envelope = json.loads(raw)
        content = envelope["message"]["content"]
        output = json.loads(content)
        if not isinstance(output, dict):
            raise ValueError
        return output
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        raise LocalModelUnavailable("Local explanation model returned malformed structured output.") from None
