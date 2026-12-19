# -*- coding: utf-8 -*-
"""T-23 运行记录与审计测试（TDD 先行）。

覆盖（05 §218 运行记录、BR-009 留痕、提示词规范第 6 条证据口径）：
- 正常：record_run 字段齐全（问题/结论/引用/拒答分型/prompt 三元组/kb_state 快照/
        模型参数与用量/检索排名/规则命中码）；
- 复现：replay_config 重建"同输入+同检索状态+同 prompt 版本+同模型参数"复现包；
- 安全：detail_json 落库前脱敏（密钥形态文本不落库）；
- 边界：run_id 格式 r-YYYY-MM-DD-NNNN、load_run/_find_msg 可回查、非法 run_id 返回 None；
- 留痕抽检：回答/红线拒答/证据不足/模型异常等 5 条记录字段齐全；
- kb_state 摘要稳定性：同库同摘要、active 版本增改后摘要变化、obsolete 不计入；
- 真实复现演练：MEDTECH_REAL_SMOKE=1 开启（同问题同配置两次真实调用对比证据口径）。
"""
import json
import os
import re
from copy import deepcopy
from datetime import date
from pathlib import Path

import pytest

from app import db
from app.ai.gateway import GatewayError, GatewayResult
from app.ai.prompt_registry import PromptRegistry
from app.svc import audit
from app.svc import chat as chat_svc

# ---- 模拟检索片段（结构与 retriever.search 返回一致）----
CHUNKS = [
    {"chunk_id": 1, "text": "显示异常排查：检查信号线缆连接，确认接口插紧。",
     "heading_path": "4 故障排查/4.1 显示异常", "page_no": 42,
     "doc_title": "A300 用户说明书", "rev": "Rev.C", "status": "active",
     "vector_rank": 1, "keyword_rank": 1, "score": 0.03},
    {"chunk_id": 2, "text": "开机流程：接通电源后，长按电源键 2 秒，指示灯变绿即开机完成。",
     "heading_path": "3 基本操作/3.1 开机", "page_no": 12,
     "doc_title": "A300 用户说明书", "rev": "Rev.C", "status": "active",
     "vector_rank": 2, "keyword_rank": None, "score": 0.01},
]

GOOD_OUTPUT = (
    "根据资料，显示异常排查：检查信号线缆连接，确认接口插紧。（《A300 用户说明书》Rev.C 42）\n"
    "\n"
    "引用\n"
    "A300 用户说明书 / Rev.C / 42 / 显示异常排查：检查信号线缆连接，确认接口插紧。"
)

# 落库 detail 必备字段（handoff 依赖 question/answer/refusal_reason，审计依赖全量）
REQUIRED_KEYS = ("question", "ok", "state", "answer", "citations",
                 "refusal_code", "refusal_category", "refusal_reason",
                 "ae_notice", "run_id_gateway", "prompt", "kb_state",
                 "model", "retrieved", "rule")


class FakeGateway:
    """网关替身：返回指定文本或抛指定错误（不打网络）。"""

    def __init__(self, text=None, error=None):
        self.text = text
        self.error = error
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, "kwargs": kwargs})
        if self.error is not None:
            raise self.error
        return GatewayResult(
            text=self.text, model="qwen3.8-flash-mock", requested_model="qwen3.8-flash",
            finish_reason="stop", usage={"prompt_tokens": 1, "completion_tokens": 1,
                                         "total_tokens": 2},
            cached_tokens=None, latency_ms=10, request_id="req-mock", attempts=1,
            batch=False, run_id=42,
        )


@pytest.fixture
def conn():
    """真实内存库（检索被 Mock）：kb_state 快照与审计写入需要可查询连接。"""
    c = db.init_db(db.connect(":memory:"))
    yield c
    c.close()


@pytest.fixture
def registry():
    return PromptRegistry()


@pytest.fixture
def fake_retriever(monkeypatch):
    def fake_search(conn, query, k=5, **kwargs):
        return [deepcopy(c) for c in CHUNKS]
    monkeypatch.setattr(chat_svc.retriever, "search", fake_search)


def _ask_record(conn, question, registry, *, text=GOOD_OUTPUT, error=None, **kwargs):
    """跑一次问答链并落审计记录，返回 (run_id, 审计 detail, ChatResult)。"""
    res = chat_svc.ask(question, conn=conn, gateway=FakeGateway(text=text, error=error),
                       registry=registry, **kwargs)
    run_id = audit.record_run(conn, question=question, result=res)
    return run_id, audit.load_run(conn, run_id), res


# ---------- 正常：字段齐全 ----------

def test_record_run_fields_complete(conn, registry, fake_retriever):
    run_id, rec, res = _ask_record(conn, "花屏怎么办？", registry)
    assert res.ok is True
    for key in REQUIRED_KEYS:
        assert key in rec, key
    assert rec["question"] == "花屏怎么办？"
    assert rec["ok"] is True and rec["state"] == "S-06"
    assert "显示异常排查" in rec["answer"]
    assert rec["citations"][0]["doc"] == "A300 用户说明书"
    # prompt 三元组（提示词编号/版本号/内容指纹，提示词规范第 6 条）
    assert set(rec["prompt"]) == {"prompt_id", "version", "sha256"}
    assert rec["prompt"]["prompt_id"] == "P-CHAT-001"
    assert len(rec["prompt"]["sha256"]) == 64
    # kb_state 快照（D8 补偿②）
    assert set(rec["kb_state"]) >= {"governed", "active_versions", "digest", "count"}
    assert re.fullmatch(r"[0-9a-f]{16}", rec["kb_state"]["digest"])
    # 模型参数/用量/延迟
    assert rec["model"]["model"] == "qwen3.8-flash-mock"
    assert rec["model"]["params"] == {"temperature": 0.0, "max_tokens": 1024}
    assert rec["model"]["latency_ms"] == 10
    assert rec["model"]["usage"]["total_tokens"] == 2
    # 检索排名 + 规则命中码
    assert [c["chunk_id"] for c in rec["retrieved"]] == [1, 2]
    assert set(rec["rule"]) == {"policy", "safety", "schema"}
    assert rec["rule"]["policy"]["allowed"] is True
    assert rec["run_id_gateway"] == 42


# ---------- 复现：replay_config 复现包 ----------

def test_replay_config_rebuilds_inputs_and_params(conn, registry, fake_retriever):
    run_id, rec, _res = _ask_record(conn, "花屏怎么办？", registry, max_tokens=256)
    rc = audit.replay_config(rec)
    assert rc["question"] == "花屏怎么办？"
    assert rc["prompt"] == {"id": "P-CHAT-001",
                            "version": registry.prompt_triple("P-CHAT-001")["version"],
                            "sha256": rec["prompt"]["sha256"]}
    assert rc["params"] == {"temperature": 0.0, "max_tokens": 256}   # 确定性口径
    assert rc["kb_state"]["digest"] == rec["kb_state"]["digest"]
    assert [c["chunk_id"] for c in rc["retrieved"]] == [1, 2]
    assert rc["gateway_run_id"] == 42


# ---------- 安全：脱敏 ----------

def test_secret_never_persisted(conn, registry, fake_retriever):
    """模型文本夹带密钥形态文本（sk- 前缀）→ 落库前脱敏为 ***（NFR-006）。"""
    secret = "sk-FAKESECRET0123456789abcd"
    out = (f"根据资料处理即可，凭证 {secret} 仅作脱敏测试。（《A300 用户说明书》Rev.C 42）\n"
           "\n引用\nA300 用户说明书 / Rev.C / 42 / 显示异常排查：检查信号线缆连接，确认接口插紧。")
    run_id, rec, res = _ask_record(conn, "花屏怎么办？", registry, text=out)
    raw = conn.execute(
        "SELECT detail_json FROM audit_logs WHERE audit_id = ?",
        (int(run_id.rsplit("-", 1)[1]),)).fetchone()["detail_json"]
    assert secret not in raw, "密钥形态文本不得落库"
    assert "***" in raw
    assert secret not in json.dumps(rec, ensure_ascii=False)


# ---------- 边界：run_id 格式与回查 ----------

def test_run_id_format_and_lookup(conn, registry, fake_retriever):
    run_id, rec, _res = _ask_record(conn, "花屏怎么办？", registry)
    assert re.fullmatch(r"r-\d{4}-\d{2}-\d{2}-\d{4}", run_id), run_id
    assert run_id == f"r-{date.today()}-{int(run_id.rsplit('-', 1)[1]):04d}"
    from app.api.chat import _find_msg
    row = _find_msg(conn, run_id)
    assert row is not None and row["action"] == "query"
    assert json.loads(row["detail_json"])["question"] == "花屏怎么办？"
    # 非法/不存在 run_id 回查为 None
    assert audit.load_run(conn, "r-2000-01-01-9999") is None
    assert audit.load_run(conn, "not-a-run-id") is None


# ---------- 留痕抽检：5 条不同结局记录齐全 ----------

def test_sample_five_records_all_complete(conn, registry, fake_retriever):
    samples = [
        ("花屏怎么办？", GOOD_OUTPUT, None),                      # 带引用回答 S-06
        ("开机流程是什么？", GOOD_OUTPUT, None),                  # 带引用回答 S-06
        ("这台设备是不是哪里坏了？", GOOD_OUTPUT, None),           # 红线拒答 S-08（E-02）
        ("今天天气怎么样？", "资料中未找到相关依据。", None),       # 证据不足 S-08（E-01）
        ("花屏怎么办？", None, GatewayError("timeout", "超时", retryable=True)),  # 模型异常 S-07（E-10）
    ]
    run_ids = []
    for q, text, err in samples:
        run_id, rec, res = _ask_record(conn, q, registry, text=text, error=err)
        run_ids.append(run_id)
        for key in REQUIRED_KEYS:
            assert key in rec, f"{q}: {key}"
        assert rec["question"] == q
        assert rec["kb_state"]["digest"]
    assert len(set(run_ids)) == 5, "每次问答独立留痕，消息标识不重复"
    states = [audit.load_run(conn, rid)["state"] for rid in run_ids]
    assert states == ["S-06", "S-06", "S-08", "S-08", "S-07"]


# ---------- kb_state 摘要稳定性 ----------

def test_kb_snapshot_digest_stability(conn):
    empty = audit.kb_snapshot(conn)
    assert empty["count"] == 0 and empty["governed"] is False
    assert empty["digest"] == audit.kb_snapshot(conn)["digest"]   # 同库同摘要

    conn.execute("INSERT INTO documents (title, source, license) VALUES (?,?,?)",
                 ("A300 用户说明书", "自建模拟", "内部模拟数据，无版权风险"))
    conn.execute("INSERT INTO document_versions (doc_id, rev, file_path, sha256, status)"
                 " VALUES (1, 'Rev.C', 'a.docx', 'sha-aaa', 'active')")
    conn.commit()
    snap = audit.kb_snapshot(conn)
    assert snap["count"] == 1
    assert re.fullmatch(r"[0-9a-f]{16}", snap["digest"])
    assert snap["digest"] != empty["digest"]
    assert snap["digest"] == audit.kb_snapshot(conn)["digest"]    # 无变化则摘要稳定

    # 新增 active 版本 → 摘要必须变化（复现包据此锁定语料口径）
    conn.execute("INSERT INTO document_versions (doc_id, rev, file_path, sha256, status)"
                 " VALUES (1, 'Rev.D', 'b.docx', 'sha-bbb', 'active')")
    conn.commit()
    snap2 = audit.kb_snapshot(conn)
    assert snap2["count"] == 2 and snap2["digest"] != snap["digest"]

    # obsolete（作废）版本不计入生效清单
    conn.execute("INSERT INTO document_versions (doc_id, rev, file_path, sha256, status)"
                 " VALUES (1, 'Rev.E', 'c.docx', 'sha-ccc', 'obsolete')")
    conn.commit()
    snap3 = audit.kb_snapshot(conn)
    assert snap3["count"] == 2 and snap3["digest"] == snap2["digest"]


# ---------- 真实复现演练（按需开启） ----------

_REAL_KEY = (os.environ.get("DASHSCOPE_API_KEY") or "").strip()
_SMOKE_ON = os.environ.get("MEDTECH_REAL_SMOKE") == "1"

QUESTION = "型号核验结果可以覆盖原始申请吗？"
REPLAY_PATH = Path(__file__).resolve().parents[1] / "experiments" / "results" / \
    "audit_replay.json"


@pytest.mark.skipif(not _SMOKE_ON, reason="真实复现演练按需开启：MEDTECH_REAL_SMOKE=1 时执行")
@pytest.mark.skipif(not _REAL_KEY, reason="BLOCKED：环境变量 DASHSCOPE_API_KEY 未配置")
def test_real_replay_drill(real_embed):
    """真实复现演练：同问题同配置跑两次，复现包证据口径一致。

    口径诚实声明：temperature=0（温度 0，贪心解码）只能消除采样随机性，厂商服务端
    （批处理/浮点并行）仍可能造成输出逐字不一致——因此只约束输入证据口径
    （prompt 三元组 / kb_state 摘要 / 检索片段 ID）一致，不约束输出逐字一致，
    两次输出对比如实落盘 experiments/results/audit_replay.json。
    """
    from app.ai.gateway import Gateway
    from app.config import load_settings
    conn = db.connect(load_settings().db_path)
    try:
        records = []
        for _ in range(2):
            res = chat_svc.ask(QUESTION, conn=conn, gateway=Gateway(),
                               registry=PromptRegistry())
            run_id = audit.record_run(conn, question=QUESTION, result=res)
            records.append((run_id, audit.load_run(conn, run_id), res))
        rc1 = audit.replay_config(records[0][1])
        rc2 = audit.replay_config(records[1][1])
        # 输入证据口径一致（检索本地确定性 + prompt 版本只读 + 库状态未变）
        assert rc1["prompt"] == rc2["prompt"], "prompt 三元组两次不一致"
        assert rc1["kb_state"] == rc2["kb_state"], "kb_state 摘要两次不一致"
        assert [c["chunk_id"] for c in rc1["retrieved"]] == \
            [c["chunk_id"] for c in rc2["retrieved"]], "检索片段两次不一致"
        assert rc1["params"] == rc2["params"]
        out = {
            "task": "T-23 real replay drill",
            "date": str(date.today()),
            "question": QUESTION,
            "run_ids": [records[0][0], records[1][0]],
            "replay_configs": [rc1, rc2],
            "ok": [records[0][2].ok, records[1][2].ok],
            "answers_identical": records[0][2].answer == records[1][2].answer,
            "answers": [records[0][2].answer, records[1][2].answer],
            "note": "temperature=0 口径下模型输出仍可能逐字不一致（厂商侧非确定性），"
                    "本演练只保证输入证据口径可复现",
        }
        REPLAY_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPLAY_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2),
                               encoding="utf-8")
    finally:
        conn.close()
