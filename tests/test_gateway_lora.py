# -*- coding: utf-8 -*-
"""P0/D22 网关适配测试（TDD 先行）。

覆盖：
- 非 qwen3 模型（LoRA Qwen2.5）请求体不携带 enable_thinking（否则 400 invalid_request）；
- qwen3 模型仍携带 enable_thinking（保持现有行为，无回归）；
- 空 API key 时不抛 config 错误、不发 Authorization 头（LLaMA-Factory 本地端点免鉴权）；
- 默认 require_api_key=True 时空 key 仍抛 config（保持现有安全护栏，无回归）。
"""
import pytest

from app import db
from app.ai.gateway import Gateway, GatewayError, _RunLogCtx

OK_RESPONSE = {
    "id": "chatcmpl-mock",
    "model": "Qwen2.5-7B-Instruct",
    "choices": [{"message": {"role": "assistant", "content": "ok"},
                 "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
}


@pytest.fixture
def tmp_db(tmp_path):
    path = tmp_path / "gw_lora_test.db"
    conn = db.init_db(path)
    conn.close()
    return path


def _capture_post(gw, captured):
    def fake_post(url, body, timeout):
        captured.update(url=url, body=body, timeout=timeout)
        return OK_RESPONSE
    gw._post_json = fake_post


# ---------- enable_thinking 条件发送 ----------

def test_non_qwen3_model_omits_enable_thinking(tmp_db):
    gw = Gateway(db_path=tmp_db, env={
        "DASHSCOPE_API_KEY": "",
        "DASHSCOPE_BASE_URL": "http://127.0.0.1:18000/v1",
        "LLM_MODEL_NAME": "Qwen2.5-7B-Instruct-LoRA",
    }, retry_backoff=0.01, require_api_key=False)
    captured = {}
    _capture_post(gw, captured)
    gw.chat([{"role": "user", "content": "hi"}],
            run_ctx=_RunLogCtx(trace_id="t", prompt_id="P-WOSFT-001",
                               prompt_version="v1", prompt_sha256="s"))
    assert "enable_thinking" not in captured["body"], \
        "LoRA(Qwen2.5) 端点请求体不得携带 enable_thinking"


def test_qwen3_model_still_sends_enable_thinking(tmp_db):
    gw = Gateway(db_path=tmp_db, env={
        "DASHSCOPE_API_KEY": "sk-fake",
        "DASHSCOPE_BASE_URL": "https://fake.example.com/v1",
        "LLM_MODEL_NAME": "qwen3.8-flash",
    }, retry_backoff=0.01)
    captured = {}
    _capture_post(gw, captured)
    gw.chat([{"role": "user", "content": "hi"}],
            run_ctx=_RunLogCtx(trace_id="t", prompt_id="P-TEST",
                               prompt_version="v1", prompt_sha256="s"))
    assert captured["body"]["enable_thinking"] is False


# ---------- 空 key 免鉴权 ----------

def test_empty_api_key_skips_authorization_header(tmp_db):
    gw = Gateway(db_path=tmp_db, env={
        "DASHSCOPE_API_KEY": "",
        "DASHSCOPE_BASE_URL": "http://127.0.0.1:18000/v1",
        "LLM_MODEL_NAME": "Qwen2.5-7B-Instruct-LoRA",
    }, retry_backoff=0.01, require_api_key=False)
    headers = gw._headers()
    assert "Authorization" not in headers, "空 key 时不得发送 Authorization 头"
    assert headers["Content-Type"] == "application/json"


def test_empty_api_key_does_not_raise_config(tmp_db):
    gw = Gateway(db_path=tmp_db, env={
        "DASHSCOPE_API_KEY": "",
        "DASHSCOPE_BASE_URL": "http://127.0.0.1:18000/v1",
        "LLM_MODEL_NAME": "Qwen2.5-7B-Instruct-LoRA",
    }, retry_backoff=0.01, require_api_key=False)
    captured = {}
    _capture_post(gw, captured)
    res = gw.chat([{"role": "user", "content": "hi"}],
                  run_ctx=_RunLogCtx(trace_id="t", prompt_id="P-WOSFT-001",
                                     prompt_version="v1", prompt_sha256="s"))
    assert res.text == "ok"


# ---------- 回归护栏：默认仍要求 key ----------

def test_default_require_api_key_still_raises_on_empty(tmp_db):
    with pytest.raises(GatewayError) as ei:
        Gateway(db_path=tmp_db, env={"DASHSCOPE_API_KEY": ""}, retry_backoff=0.01) \
            .chat([{"role": "user", "content": "hi"}],
                  run_ctx=_RunLogCtx(trace_id="t", prompt_id="P", prompt_version="v1", prompt_sha256="s"))
    assert ei.value.kind == "config"


# ---------- 真实 HTTP：端点不可达的错误分类（回退链路前提）----------

def test_unreachable_endpoint_raises_retryable_network_error(tmp_db):
    """真实网络（非 Mock）：LoRA 端点不可达 → 可重试错误，触发自动回退。
    用 127.0.0.1:9（无服务监听）制造不可达；Windows 下可能表现为 connection
    refused（network）或超时（timeout），二者均 retryable=True，正是回退判据。"""
    gw = Gateway(db_path=tmp_db, env={
        "DASHSCOPE_API_KEY": "",
        "DASHSCOPE_BASE_URL": "http://127.0.0.1:9/v1",
        "LLM_MODEL_NAME": "Qwen2.5-7B-Instruct-LoRA",
    }, timeout=2.0, max_retries=0, retry_backoff=0.0, require_api_key=False)
    with pytest.raises(GatewayError) as ei:
        gw.chat([{"role": "user", "content": "hi"}],
                run_ctx=_RunLogCtx(trace_id="t", prompt_id="P", prompt_version="v1", prompt_sha256="s"))
    assert ei.value.kind in ("network", "timeout"), ei.value.kind
    assert ei.value.retryable is True
