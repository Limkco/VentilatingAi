"""Pluggable local model adapters. Ollama is optional and never receives work remotely."""
from __future__ import annotations

import json
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class OllamaAdapter:
    def __init__(self, model: str, base_url: str = "http://127.0.0.1:11434", timeout: float = 120):
        self.model = model
        parsed = urlsplit(base_url)
        if parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Ollama endpoint must use plain HTTP on loopback only")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def generate(self, prompt: str) -> dict:
        body = json.dumps({
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0, "seed": 42},
        }).encode("utf-8")
        request = Request(
            self.base_url + "/api/generate",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        with urlopen(request, timeout=self.timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
        answer = result.get("response")
        if not isinstance(answer, str):
            raise ValueError("Ollama response did not include text")
        return {"answer": answer, "model": self.model, "backend": "ollama", "fallback": False}


def run_local_model(payload: dict, ollama_model: str | None = None,
                    ollama_url: str = "http://127.0.0.1:11434", timeout: float = 120) -> dict:
    prompt = payload.get("prompt")
    if not isinstance(prompt, str):
        raise ValueError("task payload must contain a string 'prompt'")
    if ollama_model:
        try:
            return OllamaAdapter(ollama_model, ollama_url, timeout).generate(prompt)
        except Exception as exc:
            # Deliberately do not echo URL, prompt, response bodies or exception data.
            reason = "ollama_unavailable_or_model_error"
    else:
        reason = "ollama_model_not_configured"
    return {
        "answer": f"占位推理结果：{prompt}",
        "model": "placeholder-v1",
        "backend": "placeholder",
        "fallback": True,
        "fallback_reason": reason,
    }
