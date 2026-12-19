# -*- coding: utf-8 -*-
"""T-43 新 schema 的 woexp 共享口径 TDD（FR-B-005 数据源切换）。

覆盖：normalize_prediction（确定性规范化）、提示词渲染（P-WOSFT-001/002）、
build_messages（system+user 双消息，与训练分布对齐）。
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

try:
    from experiments.finetune import woexp
    from experiments.finetune import run_infer
    from experiments.finetune.testset import load_test_gold
except ImportError as _e:
    pytestmark = pytest.mark.skip(reason=f"experiments/ removed: {_e}")


def _ok(**over):
    base = {
        "model": "A300", "serial_number": "MOCK-1", "occurrence_time": "周一",
        "symptom": "屏幕闪烁", "fault_category": "显示异常",
        "missing_fields": [], "uncertain_fields": [],
        "risk_signal": "未提及风险影响", "risk_evidence": None,
        "risk_review_required": False,
    }
    base.update(over)
    return json.dumps(base, ensure_ascii=False)


# ---------- normalize_prediction：正常 ----------

def test_normalize_valid_json_parses_all_fields():
    rec = woexp.normalize_prediction(_ok())
    assert rec["parse_ok"] is True
    assert rec["errors"] == []
    assert rec["model"] == "A300"
    assert rec["serial_number"] == "MOCK-1"
    assert rec["occurrence_time"] == "周一"
    assert rec["symptom"] == "屏幕闪烁"
    assert rec["fault_category"] == "显示异常"
    assert rec["missing_fields"] == []
    assert rec["uncertain_fields"] == []
    assert rec["risk_signal"] == "未提及风险影响"
    assert rec["risk_evidence"] is None
    assert rec["risk_review_required"] is False


def test_normalize_fenced_json_with_backticks():
    text = "```json\n" + _ok() + "\n```"
    rec = woexp.normalize_prediction(text)
    assert rec["parse_ok"] is True
    assert rec["model"] == "A300"


def test_normalize_null_fields_preserved():
    rec = woexp.normalize_prediction(_ok(model=None, serial_number=None))
    assert rec["model"] is None and rec["serial_number"] is None


def test_normalize_lists_preserved_and_deduped():
    rec = woexp.normalize_prediction(_ok(
        missing_fields=["model", "model", "serial_number"],
        uncertain_fields=["occurrence_time"]))
    assert rec["missing_fields"] == ["model", "serial_number"]
    assert rec["uncertain_fields"] == ["occurrence_time"]


def test_normalize_empty_string_treated_as_null():
    rec = woexp.normalize_prediction(_ok(model="", risk_evidence=""))
    assert rec["model"] is None
    assert rec["risk_evidence"] is None


# ---------- normalize_prediction：异常/边界 ----------

def test_normalize_garbage_text_parse_fails():
    rec = woexp.normalize_prediction("我不会输出JSON")
    assert rec["parse_ok"] is False
    assert rec["errors"]
    assert rec["model"] is None and rec["fault_category"] is None
    assert rec["missing_fields"] == [] and rec["uncertain_fields"] == []
    assert rec["risk_review_required"] is False


def test_normalize_bad_fault_category_becomes_none():
    rec = woexp.normalize_prediction(_ok(fault_category="屏幕坏"))
    assert rec["parse_ok"] is True          # JSON 解析成功，但值非法
    assert rec["fault_category"] is None
    assert any("fault_category" in e for e in rec["errors"])


def test_normalize_bad_risk_signal_becomes_none():
    rec = woexp.normalize_prediction(_ok(risk_signal="有风险"))
    assert rec["risk_signal"] is None
    assert any("risk_signal" in e for e in rec["errors"])


def test_normalize_rr_not_bool_becomes_none():
    rec = woexp.normalize_prediction(_ok(risk_review_required="true"))
    assert rec["risk_review_required"] is None
    assert any("risk_review_required" in e for e in rec["errors"])


def test_normalize_missing_key_parse_not_ok():
    obj = json.loads(_ok())
    del obj["symptom"]
    rec = woexp.normalize_prediction(json.dumps(obj, ensure_ascii=False))
    assert rec["parse_ok"] is False
    assert any("symptom" in e for e in rec["errors"])


def test_normalize_extra_key_ignored():
    obj = json.loads(_ok())
    obj["debug"] = "extra"
    rec = woexp.normalize_prediction(json.dumps(obj, ensure_ascii=False))
    assert rec["parse_ok"] is True   # 多余键不影响解析


def test_normalize_invalid_field_names_in_lists_dropped():
    rec = woexp.normalize_prediction(_ok(
        missing_fields=["model", "garbage"], uncertain_fields=["risk_signal"]))
    assert rec["missing_fields"] == ["model"]          # garbage 被丢弃
    assert rec["uncertain_fields"] == []               # risk_signal 不在合法论域


# ---------- 提示词渲染 ----------

def test_render_system_prompt_is_training_system():
    art = woexp.render_system_prompt()
    assert "只输出一个合法JSON对象" in art.text
    assert "与missing_fields互斥" in art.text
    assert art.sha256


def test_render_user_message_default_context_is_placeholder():
    art = woexp.render_user_message("通话转写", "A300 花屏")
    assert "报修渠道：通话转写" in art.text
    assert "A300 花屏" in art.text
    assert woexp.NO_CONTEXT in art.text          # 无 RAG 组用占位


def test_render_user_message_explicit_context():
    art = woexp.render_user_message("邮件", "报错", context="知识库片段X")
    assert "知识库片段X" in art.text
    assert woexp.NO_CONTEXT not in art.text


def test_render_user_message_deterministic():
    a = woexp.render_user_message("邮件", "报错")
    b = woexp.render_user_message("邮件", "报错")
    assert a.text == b.text and a.sha256 == b.sha256


# ---------- build_messages ----------

def test_build_messages_two_roles_system_then_user():
    msgs = woexp.build_messages("通话转写", "原文")
    assert len(msgs) == 2
    assert msgs[0]["role"] == "system"
    assert msgs[1]["role"] == "user"
    assert "原文" in msgs[1]["content"]
    assert "只输出一个合法JSON对象" in msgs[0]["content"]


def test_build_messages_injects_context_for_rag():
    msgs = woexp.build_messages("邮件", "原文", context="片段A")
    assert "片段A" in msgs[1]["content"]


# ========== run_group：四组推理运行器 ==========

_VALID_OUT = json.dumps({
    "model": "A300", "serial_number": "SN-1", "occurrence_time": "周一",
    "symptom": "花屏", "fault_category": "显示异常",
    "missing_fields": [], "uncertain_fields": [],
    "risk_signal": "未提及风险影响", "risk_evidence": None,
    "risk_review_required": False,
}, ensure_ascii=False)


def _gold():
    return load_test_gold()[:1]


def _spy():
    calls = []
    def f(messages):
        calls.append(messages)
        return _VALID_OUT
    return f, calls


def test_run_group_non_rag_placeholder_and_double_prompt_trace():
    gold = _gold()
    spy, calls = _spy()
    recs = run_infer.run_group("G1", gold, chat_fn=spy)
    assert len(recs) == 1
    assert recs[0]["group"] == "G1"
    assert recs[0]["prediction"] == _VALID_OUT
    assert recs[0]["normalized"]["parse_ok"] is True
    # trace 记录 system + user 两个提示词三元组
    trace = recs[0]["prompt_trace"]
    assert {t["prompt_id"] for t in trace} == {"P-WOSFT-001", "P-WOSFT-002"}
    assert all(t["version"] and t["sha256"] for t in trace)
    # 发给模型：两条消息（system→user），非 RAG 走占位
    assert len(calls[0]) == 2
    assert calls[0][0]["role"] == "system"
    assert woexp.NO_CONTEXT in calls[0][1]["content"]


def test_run_group_rag_injects_context_not_placeholder():
    gold = _gold()
    ctx = {gold[0]["id"]: "维修手册片段A"}
    spy, calls = _spy()
    run_infer.run_group("G2", gold, chat_fn=spy, contexts=ctx)
    assert "维修手册片段A" in calls[0][1]["content"]
    assert woexp.NO_CONTEXT not in calls[0][1]["content"]


def test_run_group_rag_missing_context_raises():
    gold = _gold()
    with pytest.raises(ValueError):
        run_infer.run_group("G2", gold, chat_fn=lambda m: _VALID_OUT,
                            contexts={})   # 该 id 缺失


def test_run_group_writes_jsonl_scorable(tmp_path):
    gold = _gold()
    out = tmp_path / "pred.jsonl"
    run_infer.run_group("G1", gold, chat_fn=lambda m: _VALID_OUT, out_path=str(out))
    lines = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(lines) == 1
    assert {"id", "group", "prediction"} <= set(lines[0])


# ---------- 回环 HTTP：验证 LLaMA-Factory /chat/completions 响应解析 ----------

class _FakeHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        self.rfile.read(n)
        body = json.dumps({"choices": [{"message": {"content": _VALID_OUT}}]},
                          ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_http_chat_fn_parses_llamafactory_response():
    srv = HTTPServer(("127.0.0.1", 0), _FakeHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        content = run_infer.http_chat_fn(
            [{"role": "user", "content": "hi"}],
            api_url=f"http://127.0.0.1:{port}/v1/chat/completions")
    finally:
        srv.shutdown()
    assert content == _VALID_OUT
