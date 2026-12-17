"""The ONLY file that knows about a specific model. Everything else calls LLM.chat()/LLM.stream().
Swap models by editing config.yaml:  llm.provider = ollama | openai_compat | extractive."""
from __future__ import annotations
import json
import os
import re
from typing import Iterator
import requests


class LLMError(RuntimeError):
    pass


class LLM:
    name = "base"
    def chat(self, messages: list[dict], max_tokens: int | None = None) -> str:
        return "".join(self.stream(messages, max_tokens))
    def stream(self, messages: list[dict], max_tokens: int | None = None) -> Iterator[str]:
        raise NotImplementedError


class OllamaLLM(LLM):
    def __init__(self, c: dict):
        self.c = c
        self.name = f"ollama:{c['model']}"

    def stream(self, messages, max_tokens=None):
        c = self.c
        body = {"model": c["model"], "messages": messages, "stream": True, "keep_alive": "30m",
                "options": {"temperature": c.get("temperature", 0.0), "num_ctx": c.get("num_ctx", 4096),
                            "num_predict": max_tokens or c.get("max_tokens", 500)}}
        try:
            with requests.post(c["base_url"].rstrip("/") + "/api/chat", json=body, stream=True, timeout=c.get("timeout_s", 120)) as r:
                if r.status_code == 404:
                    raise LLMError(f"Model '{c['model']}' not found in Ollama. Run:  ollama pull {c['model']}")
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue
                    j = json.loads(line)
                    if "error" in j:
                        raise LLMError(j["error"])
                    yield j.get("message", {}).get("content", "")
                    if j.get("done"):
                        break
        except requests.ConnectionError as e:
            raise LLMError(f"Cannot reach Ollama at {c['base_url']}. Start it with `ollama serve` "
                           f"and pull the model with `ollama pull {c['model']}`.") from e


class OpenAICompatLLM(LLM):
    """Any OpenAI-compatible server: Groq, Gemini (OpenAI endpoint), LM Studio, vLLM, llama.cpp server ..."""
    def __init__(self, c: dict):
        self.c = c
        self.name = f"openai_compat:{c['model']}"

    def stream(self, messages, max_tokens=None):
        c = self.c
        headers = {"Authorization": f"Bearer {os.environ.get(c.get('api_key_env', 'LLM_API_KEY'), '')}"}
        body = {"model": c["model"], "messages": messages, "stream": True, "temperature": c.get("temperature", 0.0),
                "max_tokens": max_tokens or c.get("max_tokens", 500)}
        try:
            with requests.post(c["base_url"].rstrip("/") + "/chat/completions", json=body, headers=headers, stream=True,
                               timeout=c.get("timeout_s", 120)) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line or not line.startswith(b"data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == b"[DONE]":
                        break
                    delta = json.loads(payload)["choices"][0]["delta"].get("content")
                    if delta:
                        yield delta
        except requests.RequestException as e:
            raise LLMError(f"OpenAI-compatible endpoint failed: {e}") from e


class ExtractiveLLM(LLM):
    """Offline, deterministic, NOT a language model. Used for tests and as a no-GPU demo fallback:
    it restates the computed facts and the top sources with their citation markers. Its output is never
    to be presented as model output."""
    name = "extractive (no LLM)"

    def stream(self, messages, max_tokens=None):
        sys_msg, user = messages[0]["content"], messages[-1]["content"]
        if sys_msg.startswith("REWRITE"):
            fu = re.search(r"FOLLOW-UP: (.*)", user).group(1).strip()
            prev = [q for q in re.findall(r"^User: (.*)$", user, re.M) if len(q.split()) >= 4]   # last topic-bearing question
            yield (f"{prev[-1]} - {fu}" if prev else fu)
            return
        out = ["(offline extractive mode - no language model was used)"]
        comp = re.search(r"COMPUTED FACTS.*?\n(.*?)\nSOURCES", user, re.S)
        if comp:
            for blk in re.split(r"\n(?=\[C\d+\])", comp.group(1).strip()):
                lines = [l for l in blk.splitlines() if not l.strip().startswith(("NOTE", "BASIS NOTE", "WARNING"))]
                label = re.match(r"\[(C\d+)\]", lines[0]).group(0) if lines else ""
                out += [re.sub(r"^\[C\d+\]\s*", "", l) + f" {label}" if i == 0 else l for i, l in enumerate(lines)]
        srcs = re.findall(r'<source id="(\d+)"[^>]*>\n(.*?)\n</source>', user, re.S)
        for sid, body in srcs[:3]:
            flat = re.sub(r"\s+", " ", body)[:220]
            out.append(f"- {flat} [{sid}]")
        yield "\n".join(out)


def get_llm(cfg) -> LLM:
    c = cfg["llm"]
    p = c["provider"]
    if p == "ollama":
        return OllamaLLM(c)
    if p == "openai_compat":
        return OpenAICompatLLM(c)
    if p == "extractive":
        return ExtractiveLLM()
    raise ValueError(f"Unknown llm.provider: {p}")
