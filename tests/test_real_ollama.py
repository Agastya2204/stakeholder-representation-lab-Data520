"""Opt-in real-model check; excluded from CI and ordinary unit tests."""
import json
import os

import pytest

from research.model import ModelConfig, OllamaClient


@pytest.mark.real_ollama
@pytest.mark.skipif(os.getenv("RUN_REAL_OLLAMA")!="1",reason="set RUN_REAL_OLLAMA=1 on an allocated Ollama node")
def test_real_qwen_non_thinking_json_response():
    config=ModelConfig()
    assert config.model.startswith("qwen3:8b") or config.model.startswith("rag-qwen3-8b")
    client=OllamaClient(); info=client.preflight(config); mode=client.confirm_thinking_mode(config)
    assert info["model_digest"] and mode["confirmed"] and not mode["thinking_content_emitted"]
    response=client.chat(config=config,system="Return JSON only.",user='Return {"ok": true}.',seed=101,max_tokens=32)
    assert json.loads(response["content"])["ok"] is True
