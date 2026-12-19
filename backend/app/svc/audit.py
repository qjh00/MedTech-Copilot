# -*- coding: utf-8 -*-
"""SVC-AUDIT 运行记录与审计（T-23，可复现证据链）。

职责（05 §218 运行记录、BR-009 留痕、提示词规范第 6 条）：
- kb_snapshot：知识库状态快照（生效版本清单 + 16 位摘要），锁住"当时语料口径"；
- record_run：把一次问答的完整链路证据写入 audit_logs（谁/何时/问了什么/结论与引用/
  prompt 三元组（提示词编号+版本号+内容指纹）/kb_state/模型参数与用量/检索排名/规则命中码）；
- load_run：凭消息标识（run_id）回查审计记录；
- replay_config：从审计记录重建"复现包"——同输入 + 同检索状态 + 同 prompt 版本 +
  同模型参数（temperature=0 确定性口径），支持复跑验证。

安全边界（NFR-006）：detail_json 落库前统一脱敏（scrub），密钥形态文本一律替换为 ***，
审计记录不含 API 密钥（API Key）等敏感信息。

设计取舍（PDCA 偏差记录）：原计划"异步批量写不阻塞回答"，实测响应契约（05 §8）要求
消息标识（run_id）先落库才能返回，故实现为"链路埋点收集 + 末尾一次事务写入"——
本地 SQLite（单机文件数据库）单条写入 <1ms，相对模型调用 ~1.5s 可忽略；异步化反而引入
丢记录/乱序风险，收益不成立。
"""
import hashlib
import json
import re
from datetime import date

MASK = "***"

# 密钥形态：sk- 前缀 + 至少 8 位密文（OpenAI/DashScope 兼容接口常见形态）
_SECRET_RE = re.compile(r"sk-[A-Za-z0-9\-_]{8,}")


def scrub(text: str) -> str:
    """脱敏（NFR-006）：密钥形态文本统一替换为 ***。写库前调用。"""
    return _SECRET_RE.sub(MASK, text)


def kb_snapshot(conn) -> dict:
    """知识库状态快照（D8 补偿②）：生效（active）版本清单 + 摘要。

    - digest = sha256(版本主键:文档主键:版本号:文件指纹 串联)[:16]：
      同库状态同摘要，任一生效版本增删改都会改变摘要 → 复现包以 digest 锁定语料口径；
    - obsolete（作废）版本不计入（RULE-VERSION 只认 active 口径）；
    - governed：治理冻结标记，MVP 固定 False（治理动作 T-50 接入后更新）。
    """
    rows = conn.execute(
        "SELECT version_id, doc_id, rev, sha256 FROM document_versions"
        " WHERE status = 'active' ORDER BY version_id").fetchall()
    versions = [{"version_id": r["version_id"], "doc_id": r["doc_id"],
                 "rev": r["rev"], "sha256": r["sha256"]} for r in rows]
    src = "|".join(f"{v['version_id']}:{v['doc_id']}:{v['rev']}:{v['sha256']}"
                   for v in versions)
    digest = hashlib.sha256(src.encode("utf-8")).hexdigest()[:16]
    return {"governed": False, "active_versions": versions, "digest": digest,
            "count": len(versions)}


def _ux_state(result) -> str:
    """链路结果 → UX 状态机状态（04 §6）：S-06 回答 / S-07 失败 / S-08 拒答。"""
    if result.ok:
        return "S-06"
    return "S-07" if result.refusal_category == "E-10" else "S-08"


def record_run(conn, *, question, result, actor: str = "user") -> str:
    """把一次问答的完整链路证据写入 audit_logs，返回消息标识（run_id）。

    detail_json 字段（handoff 依赖 question/answer/refusal_reason）：
      question / ok / state / answer / citations / refusal_code / refusal_category /
      refusal_reason / ae_notice / run_id_gateway（run_logs 行号）/ prompt（三元组）/
      kb_state（快照）/ model（版本/参数/用量/延迟/原始文本）/ retrieved（检索排名）/
      rule（policy/safety/schema 规则命中码）。
    落库前统一脱敏；返回 run_id 形如 r-2026-12-09-0001（audit_logs 行号为序）。
    """
    ev = result.evidence or {}
    kb = ev.get("kb_state") or kb_snapshot(conn)
    model_ev = dict(ev.get("model") or {})
    detail = {
        "question": question,
        "ok": bool(result.ok),
        "state": _ux_state(result),
        "answer": result.answer,
        "citations": result.citations,
        "refusal_code": result.refusal_code,
        "refusal_category": result.refusal_category,
        "refusal_reason": result.refusal_reason,
        "ae_notice": bool(result.ae_notice),
        "run_id_gateway": result.run_id,
        "prompt": ev.get("prompt"),
        "kb_state": kb,
        # 模型证据：版本/延迟/用量/缓存命中/生成参数/失败分型/原始文本（审计复现取材）
        "model": {k: model_ev[k] for k in
                  ("model", "latency_ms", "usage", "cached_tokens", "params",
                   "error", "text") if k in model_ev},
        "retrieved": ev.get("retrieved"),
        "timings_ms": ev.get("timings_ms"),
        "citation_resolution": ev.get("citation_resolution"),
        "rule": {"policy": ev.get("policy"), "safety": ev.get("safety"),
                 "schema": ev.get("schema")},
    }
    cur = conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES ('chat_message', 0, 'query', ?, ?)",
        (actor, scrub(json.dumps(detail, ensure_ascii=False))))
    conn.commit()
    return f"r-{date.today()}-{cur.lastrowid:04d}"


def load_run(conn, run_id: str) -> dict | None:
    """凭消息标识（run_id）回查审计记录（detail 字典）；不存在/非法返回 None。"""
    try:
        audit_id = int(str(run_id).rsplit("-", 1)[1])
    except (ValueError, IndexError):
        return None
    row = conn.execute(
        "SELECT detail_json FROM audit_logs"
        " WHERE audit_id = ? AND entity_type = 'chat_message' AND action = 'query'",
        (audit_id,)).fetchone()
    if row is None:
        return None
    return json.loads(row["detail_json"] or "{}")


def replay_config(record: dict) -> dict:
    """从审计记录重建"复现包"：同输入 + 同检索状态 + 同 prompt 版本 + 同模型参数。

    temperature=0（温度 0，贪心解码）为确定性口径；模型输出是否逐字一致还受厂商
    服务端影响（见 tests/test_audit.py 真实复现演练的诚实声明）。
    """
    prompt = record.get("prompt") or {}
    params = (record.get("model") or {}).get("params") or {}
    kb = record.get("kb_state") or {}
    return {
        "question": record.get("question"),
        "prompt": {"id": prompt.get("prompt_id"), "version": prompt.get("version"),
                   "sha256": prompt.get("sha256")},
        "params": {"temperature": params.get("temperature", 0.0),
                   "max_tokens": params.get("max_tokens")},
        "kb_state": {"digest": kb.get("digest")},
        "retrieved": [{"chunk_id": c.get("chunk_id"), "score": c.get("score")}
                      for c in (record.get("retrieved") or [])],
        "gateway_run_id": record.get("run_id_gateway"),
    }
