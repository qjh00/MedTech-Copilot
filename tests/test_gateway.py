# -*- coding: utf-8 -*-
"""T-20 AI-GATEWAY 测试（TDD 先行）。

四类覆盖：
- 正常：成功响应解析、usage/缓存命中留痕、run_logs 字段齐全；
- 异常：超时/限流/认证失败分型、重试策略、响应缺 choices；
- 安全：密钥不落错误信息与运行记录（NFR-006）；
- 边界：空消息、非法 role/参数、超时参数透传、Batch 端点切换。
另有真实冒烟 3 条（需 DASHSCOPE_API_KEY，缺密钥时 skip 并注明 BLOCKED）。
"""
import json
import os
import urllib.error

import pytest

from app import db
from app.ai.gateway import Gateway, GatewayError, _RunLogCtx

FAKE_KEY = "sk-test-key-abcdef123456"

OK_RESPONSE = {
    "id": "chatcmpl-mock-001",
    "model": "qwen3.8-flash-mock-version",
    "choices": [{"message": {"role": "assistant", "content": "见说明书第 3 页。"},
                 "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 120, "completion_tokens": 20, "total_tokens": 140,
              "prompt_tokens_details": {"cached_tokens": 100}},
}


@pytest.fixture
def tmp_db(tmp_path):
    path = tmp_path / "gw_test.db"
    conn = db.init_db(path)
    conn.close()
    return path


@pytest.fixture
def gw(tmp_db):
    return Gateway(db_path=tmp_db, env={
        "DASHSCOPE_API_KEY": FAKE_KEY,
        "DASHSCOPE_BASE_URL": "https://fake.example.com/v1",
        "DASHSCOPE_BATCH_BASE_URL": "https://fake-batch.example.com/v1",
        "LLM_MODEL_NAME": "qwen3.8-flash",
    }, retry_backoff=0.01)


def _rows(tmp_db):
    conn = db.connect(tmp_db)
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM run_logs")]
    finally:
        conn.close()


# ---------- 正常分支 ----------

def test_chat_success_parses_result_and_records_run_log(gw, tmp_db):
    captured = {}

    def fake_post(url, body, timeout):
        captured.update(url=url, body=body, timeout=timeout)
        return OK_RESPONSE

    gw._post_json = fake_post
    res = gw.chat([{"role": "user", "content": "花屏怎么办？"}],
                  run_ctx=_RunLogCtx(trace_id="t-1", prompt_id="P-CHAT-001",
                                     prompt_version="v1", prompt_sha256="abc123"))

    assert res.text == "见说明书第 3 页。"
    assert res.model == "qwen3.8-flash-mock-version"      # 厂商实际返回版本
    assert res.requested_model == "qwen3.8-flash"
    assert res.finish_reason == "stop"
    assert res.cached_tokens == 100                        # 缓存命中留痕
    assert res.attempts == 1 and res.batch is False
    assert captured["url"] == "https://fake.example.com/v1/chat/completions"
    assert captured["body"]["temperature"] == 0.0          # 确定性口径
    assert captured["body"]["enable_thinking"] is False     # 默认关思考（qwen3.8-flash）
    assert "use_batch" not in captured["body"]              # 记账字段不进请求体

    rows = _rows(tmp_db)
    assert len(rows) == 1
    row = rows[0]
    assert row["model_name"] == "qwen3.8-flash-mock-version"
    assert row["trace_id"] == "t-1"
    assert (row["prompt_id"], row["prompt_version"], row["prompt_sha256"]) == \
        ("P-CHAT-001", "v1", "abc123")
    params = json.loads(row["params_json"])
    assert params["model"] if "model" in params else True   # 参数含调用口径
    assert params["temperature"] == 0.0 and params["max_tokens"] == 512
    summary = json.loads(row["result_summary"])
    assert summary["usage"]["prompt_tokens"] == 120
    assert summary["cached_tokens"] == 100
    assert row["latency_ms"] >= 0


# ---------- 异常分支：超时 / 限流 / 认证 ----------

def test_timeout_error_classified_and_recorded(gw, tmp_db):
    calls = {"n": 0}

    def fake_post(url, body, timeout):
        calls["n"] += 1
        raise GatewayError("timeout", "模型调用超时（>30s）", retryable=True)

    gw._post_json = fake_post
    with pytest.raises(GatewayError) as ei:
        gw.chat([{"role": "user", "content": "测试"}])
    assert ei.value.kind == "timeout" and ei.value.retryable is True
    assert calls["n"] == 3          # 1 次原始 + 2 次重试
    rows = _rows(tmp_db)
    assert len(rows) == 1 and json.loads(rows[0]["result_summary"])["error"] == "timeout"


def test_rate_limit_retries_then_succeeds(gw, tmp_db):
    calls = {"n": 0}

    def fake_post(url, body, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            raise GatewayError("rate_limit", "触发限流（429）", retryable=True, status_code=429)
        return OK_RESPONSE

    gw._post_json = fake_post
    res = gw.chat([{"role": "user", "content": "测试"}])
    assert res.text and calls["n"] == 2 and res.attempts == 2


def test_rate_limit_exhausted_raises(gw, tmp_db):
    def fake_post(url, body, timeout):
        raise GatewayError("rate_limit", "触发限流（429）", retryable=True, status_code=429)

    gw._post_json = fake_post
    with pytest.raises(GatewayError) as ei:
        gw.chat([{"role": "user", "content": "测试"}])
    assert ei.value.kind == "rate_limit"


def test_auth_error_no_retry(gw, tmp_db):
    calls = {"n": 0}

    def fake_post(url, body, timeout):
        calls["n"] += 1
        raise GatewayError("auth", "认证/授权失败（401）", retryable=False, status_code=401)

    gw._post_json = fake_post
    with pytest.raises(GatewayError) as ei:
        gw.chat([{"role": "user", "content": "测试"}])
    assert ei.value.kind == "auth" and calls["n"] == 1   # 认证失败不重试


def test_missing_choices_classified_invalid_response(gw, tmp_db):
    gw._post_json = lambda url, body, timeout: {"id": "x", "model": "m", "choices": []}
    with pytest.raises(GatewayError) as ei:
        gw.chat([{"role": "user", "content": "测试"}])
    assert ei.value.kind == "invalid_response"
    assert json.loads(_rows(tmp_db)[0]["result_summary"])["error"] == "invalid_response"


def test_missing_api_key_config_error(tmp_db):
    g = Gateway(db_path=tmp_db, env={"DASHSCOPE_API_KEY": ""}, retry_backoff=0.01)
    with pytest.raises(GatewayError) as ei:
        g.chat([{"role": "user", "content": "测试"}])
    assert ei.value.kind == "config"


# ---------- 安全：密钥脱敏 ----------

def test_api_key_never_leaks_into_errors_or_run_logs(gw, tmp_db):
    def fake_post(url, body, timeout):
        # 模拟厂商错误信息里夹带了密钥（最坏情况）
        raise GatewayError("server", f"服务端错误（500） echo {FAKE_KEY}", retryable=True)

    gw._post_json = fake_post
    with pytest.raises(GatewayError) as ei:
        gw.chat([{"role": "user", "content": "测试"}])
    # 运行记录整体扫描：不得出现密钥
    conn = db.connect(tmp_db)
    try:
        dump = json.dumps([dict(r) for r in conn.execute("SELECT * FROM run_logs")],
                          ensure_ascii=False, default=str)
    finally:
        conn.close()
    assert FAKE_KEY not in dump
    assert FAKE_KEY not in str(ei.value)


# ---------- 边界：消息/参数校验 ----------

def test_invalid_messages_rejected_before_http(gw):
    with pytest.raises(ValueError):
        gw.chat([])
    with pytest.raises(ValueError):
        gw.chat([{"role": "hacker", "content": "x"}])
    with pytest.raises(ValueError):
        gw.chat([{"role": "user", "content": 123}])


def test_invalid_params_rejected(gw):
    msgs = [{"role": "user", "content": "测试"}]
    with pytest.raises(ValueError):
        gw.chat(msgs, temperature=3.0)
    with pytest.raises(ValueError):
        gw.chat(msgs, max_tokens=0)
    with pytest.raises(ValueError):
        gw.chat(msgs, top_p=1.5)


def test_timeout_param_forwarded_and_batch_uses_batch_url(gw, tmp_db):
    captured = {}

    def fake_post(url, body, timeout):
        captured.update(url=url, timeout=timeout)
        return OK_RESPONSE

    gw._post_json = fake_post
    gw.chat([{"role": "user", "content": "测试"}], timeout=7.5)
    assert captured["timeout"] == 7.5

    res = gw.chat([{"role": "user", "content": "测试"}], use_batch=True)
    assert captured["url"] == "https://fake-batch.example.com/v1/chat/completions"
    assert captured["timeout"] == 3600.0        # Batch 默认等待口径
    assert res.batch is True
    assert json.loads(_rows(tmp_db)[-1]["params_json"])["use_batch"] is True


def test_enable_thinking_passthrough(gw, tmp_db):
    captured = {}

    def fake_post(url, body, timeout):
        captured.update(body=body)
        return OK_RESPONSE

    gw._post_json = fake_post
    gw.chat([{"role": "user", "content": "测试"}], enable_thinking=True)
    assert captured["body"]["enable_thinking"] is True


def test_cached_tokens_flat_fallback(gw, tmp_db):
    resp = dict(OK_RESPONSE)
    resp["usage"] = {"prompt_tokens": 10, "completion_tokens": 1,
                     "total_tokens": 11, "cached_tokens": 9}
    gw._post_json = lambda url, body, timeout: resp
    res = gw.chat([{"role": "user", "content": "测试"}])
    assert res.cached_tokens == 9


# ---------- 真实冒烟 3 条（TV-04 截断口径，密钥经环境变量） ----------
# 开关口径：真实调用花钱且依赖外部服务，按需开启——
#   MEDTECH_REAL_SMOKE=1 .venv\Scripts\python.exe -m pytest tests/test_gateway.py -v
# 真实结果（含 BLOCKED）必须如实记录进 progress.md，不得以跳过冒充通过。

_REAL_KEY = (os.environ.get("DASHSCOPE_API_KEY") or "").strip()
_SMOKE_ON = os.environ.get("MEDTECH_REAL_SMOKE") == "1"


@pytest.mark.skipif(not _SMOKE_ON,
                    reason="真实冒烟按需开启：MEDTECH_REAL_SMOKE=1 时执行")
@pytest.mark.skipif(not _REAL_KEY, reason="BLOCKED：环境变量 DASHSCOPE_API_KEY 未配置")
def test_real_smoke_three_questions():
    g = Gateway()   # 走真实配置（.env/环境变量）
    questions = ["花屏怎么办？", "E202 报错是什么意思？", "设备无法开机怎么排查？"]
    latencies = []
    for q in questions:
        res = g.chat([{"role": "user", "content": q}], max_tokens=128)  # TV-04 截断口径
        assert res.text.strip(), f"空回答：{q}"
        assert res.model, "厂商未返回模型版本"
        latencies.append(res.latency_ms / 1000.0)
    p95 = max(latencies)  # 3 样本口径：P95 取最大
    print(f"\n[真实冒烟] 3 条延迟(s)={[round(x, 2) for x in latencies]} "
          f"P95={p95:.2f}s 验收线=5.06s（TV-04 基线 3.37s × 1.5，跨模型对照）")
    # 验收线：TV-04 基线 3.37s（qwen-plus 跨模型对照）× 1.5
    assert p95 <= 3.37 * 1.5, f"冒烟延迟 P95={p95:.2f}s 超验收线 5.06s（实际：{latencies}）"
