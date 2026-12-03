"""Native Ollama client with explicit, auditable experimental controls."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any

import requests
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class ModelConfig:
    model: str = os.getenv("LOCAL_LLM_MODEL", "qwen3:8b")
    temperature: float = float(os.getenv("EXPERIMENT_TEMPERATURE", "0.2"))
    top_p: float = float(os.getenv("EXPERIMENT_TOP_P", "0.9"))
    context_window: int = int(os.getenv("EXPERIMENT_CONTEXT_WINDOW", "32768"))
    think: bool = os.getenv("EXPERIMENT_THINK", "false").lower() == "true"
    tokens_per_stakeholder: int = int(os.getenv("EXPERIMENT_TOKENS_PER_STAKEHOLDER", "1024"))

    def parameters(self, seed: int, max_tokens: int) -> dict[str, Any]:
        return {"temperature": self.temperature, "top_p": self.top_p, "num_ctx": self.context_window,
                "seed": seed, "num_predict": max_tokens}


class OllamaClient:
    def __init__(self, base_url: str | None = None, timeout: float | None = None):
        openai_url=os.getenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:11500/v1")
        self.base_url=(base_url or openai_url.removesuffix("/v1")).rstrip("/")
        self.timeout=timeout or float(os.getenv("LOCAL_LLM_TIMEOUT", "600"))

    def _get(self,path:str) -> dict[str,Any]:
        r=requests.get(self.base_url+path,timeout=15); r.raise_for_status(); return r.json()

    def preflight(self, config: ModelConfig) -> dict[str, Any]:
        version=self._get("/api/version").get("version")
        models=self._get("/api/tags").get("models",[])
        def same_model_tag(installed: str, configured: str) -> bool:
            # Ollama reports untagged 'ollama create NAME' as NAME:latest.
            # A configured bare alias and its :latest tag are the same model.
            def canonical(name: str) -> str:
                name = (name or "").strip()
                return name if ":" in name.split("/")[-1] else name + ":latest"
            return canonical(installed) == canonical(configured)
        exact=next((m for m in models if same_model_tag(m.get("name", ""),config.model) or
                                     same_model_tag(m.get("model", ""),config.model)),None)
        if not exact: raise RuntimeError(f"required Ollama model {config.model!r} is not installed")
        base_name=os.getenv("EXPERIMENT_BASE_MODEL","qwen3:8b")
        base=next((m for m in models if same_model_tag(m.get("name", ""),base_name) or
                                    same_model_tag(m.get("model", ""),base_name)),None)
        if not base: raise RuntimeError(f"required base model {base_name!r} is not installed")
        show=requests.post(self.base_url+"/api/show",json={"model":config.model},timeout=30); show.raise_for_status()
        return {"reachable":True,"ollama_version":version,"model":config.model,
                "model_digest":exact.get("digest"),"base_model":base_name,"base_model_digest":base.get("digest"),
                "details":show.json().get("details",{}),"think":config.think}

    def confirm_thinking_mode(self, config: ModelConfig) -> dict[str, Any]:
        """Execute a tiny preflight probe; this is not an experimental simulation call."""
        payload={"model":config.model,"stream":False,"think":config.think,
                 "messages":[{"role":"user","content":"Reply with the single word OK."}],
                 "options":{"num_predict":4,"temperature":0,"num_ctx":min(config.context_window,2048)}}
        r=requests.post(self.base_url+"/api/chat",json=payload,timeout=self.timeout); r.raise_for_status()
        data=r.json(); emitted=(data.get("message") or {}).get("thinking") or ""
        if not config.think and emitted.strip(): raise RuntimeError("Ollama emitted thinking content although non-thinking mode was requested")
        return {"requested":config.think,"thinking_content_emitted":bool(emitted.strip()),"confirmed":True}

    def confirm_json_schema_mode(self, config: ModelConfig) -> dict[str, Any]:
        """Fail fast if the installed Ollama build cannot enforce JSON-schema responses."""
        schema={"type":"object", "required":["ok"], "additionalProperties":False,
                "properties":{"ok":{"type":"string", "enum":["OK"]}}}
        payload={"model":config.model,"stream":False,"think":config.think,"format":schema,
          "messages":[{"role":"user","content":"Return exactly a JSON object with ok equal to OK."}],
          "options":{"num_predict":40,"temperature":0,"num_ctx":min(config.context_window,2048)}}
        r=requests.post(self.base_url+"/api/chat",json=payload,timeout=self.timeout)
        r.raise_for_status()
        content=(r.json().get("message") or {}).get("content", "")
        try: parsed=json.loads(content)
        except json.JSONDecodeError as exc: raise RuntimeError("Ollama JSON-schema preflight returned invalid JSON") from exc
        if parsed != {"ok":"OK"}: raise RuntimeError(f"Ollama JSON-schema preflight was not followed: {parsed!r}")
        return {"validated":True,"mode":"native_json_schema"}

    def chat(self, *, config: ModelConfig, system: str, user: str, seed: int, max_tokens: int,
             response_schema: dict[str, Any] | None = None, temperature: float | None = None) -> dict[str,Any]:
        options=config.parameters(seed,max_tokens)
        if temperature is not None: options["temperature"] = temperature
        payload={"model":config.model,"stream":False,"think":config.think,"format":response_schema or "json",
                 "messages":[{"role":"system","content":system},{"role":"user","content":user}],
                 "options":options}
        r=requests.post(self.base_url+"/api/chat",json=payload,timeout=self.timeout); r.raise_for_status(); data=r.json()
        return {"content":(data.get("message") or {}).get("content", ""),
                "prompt_tokens":data.get("prompt_eval_count"),"completion_tokens":data.get("eval_count"),
                "done_reason":data.get("done_reason"),"raw":data}


def ensure_context_fits(texts: list[str], config: ModelConfig, output_tokens: int) -> None:
    # Conservative preflight approximation; Ollama's returned prompt token count is recorded post-call.
    estimated=sum(len(x) for x in texts)//3 + output_tokens
    if estimated > config.context_window:
        raise ValueError(f"complete corpus and prompt need approximately {estimated} tokens, exceeding the {config.context_window}-token context; no input was truncated")

