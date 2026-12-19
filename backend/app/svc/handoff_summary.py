# -*- coding: utf-8 -*-
"""SVC-HF 转交摘要 & 升级建议提示（T-HF-1）。

从 record_run 落库的 audit_logs.detail_json（POST /api/chat/query 时写入）
拼 handoff_summary 和 escalation_hint——**完全确定性**（查表 + 字符串拼接），
零模型依赖，零额外 API 费用，零额外延迟。

核心设计：
  ESCALATION_TABLE    reason_code → (level, target_role, reason) 查表驱动
  build_handoff_payload(detail_json)  拼完整 handoff_payload 结构
"""
from __future__ import annotations


# ---------- 升级建议查表（BR-HF-002，确定性） ----------
# level: L1=一线可跟进 / L2=需资深 / L3=需法规/临床/安全
ESCALATION_TABLE: dict[str, tuple[str, str, str]] = {
    "E-01": ("L2", "QA 知识治理", "知识库覆盖缺口，需补充相关资料"),
    "E-02": ("L3", "法规/临床工程师", "红线拦截（诊断/治疗/维修自动决策），需合规判定"),
    "E-03": ("L2", "设备管理", "版本不匹配，需核对设备适用资料版本"),
    "E-10": ("L3", "技术支持（系统）", "系统/模型故障，需技术排查"),
    "R-CITE-INCOMPLETE": ("L2", "QA 知识治理", "引用不完整，需补充/校验资料"),
    "R-VER-MISMATCH": ("L2", "设备管理", "版本不匹配，需核对设备适用资料版本"),
    # policy 层拒绝（红线/写操作）→ E-02 同口径
    "R-REDLINE": ("L3", "法规/临床工程师", "安全红线拦截，需合规判定"),
    "R-WRITE": ("L3", "法规/临床工程师", "涉及写操作/执行指令，需人工确认"),
}


# ---------- 拒答根因 → 摘要措辞（BR-HF-001） ----------
_REFUSAL_ROOT_CAUSE: dict[str, str] = {
    "E-01": "资料中未找到相关依据",
    "E-02": "安全红线拦截（诊断/治疗/维修自动决策/写操作）",
    "E-03": "资料版本与设备版本不匹配",
    "E-10": "系统/模型暂时无法生成回答",
    "R-CITE-INCOMPLETE": "引用不完整或格式不符",
    "R-VER-MISMATCH": "资料版本不匹配",
    "R-REDLINE": "安全红线拦截",
    "R-WRITE": "禁止写操作/执行指令",
}


# ---------- 主函数 ----------

def build_handoff_payload(detail_json: dict) -> dict:
    """从 record_run 落库的 detail_json 拼 handoff_summary + escalation_hint。

    Args:
        detail_json: audit_logs.detail_json（由 api/chat.py _find_msg 读取）

    Returns:
        {"handoff_summary": {...}, "escalation_hint": {...}}
    """
    question = detail_json.get("question") or "(问题未记录)"
    ok = bool(detail_json.get("ok"))
    refusal_code = detail_json.get("refusal_code")
    refusal_category = detail_json.get("refusal_category")
    refusal_reason = detail_json.get("refusal_reason")
    citations = detail_json.get("citations") or []
    retrieved = detail_json.get("retrieved") or []
    answer = detail_json.get("answer")

    # ---- 1. 拒答根因（拒答时） / 答案已给出（正常回答后转人工）----
    if ok:
        root_cause = "AI 已给出答案，但用户仍需人工跟进"
        header_kind = "正常回答后转人工"
    else:
        root_cause = _REFUSAL_ROOT_CAUSE.get(refusal_code) or \
                     _REFUSAL_ROOT_CAUSE.get(refusal_category) or \
                     refusal_reason or "拒答（根因未记录）"
        header_kind = f"拒答转人工 · {refusal_code or refusal_category or 'UNKNOWN'}"

    # ---- 2. 知识库状态 ----
    # retrieved 是 record_run 里写的检索排名（list[dict]）
    if retrieved:
        # 统计命中的 doc（去重 doc_title）
        hit_docs = sorted({(r.get("doc_title") or r.get("doc") or "?")
                          for r in retrieved})
        hit_revs = sorted({str(r.get("rev", "?")) for r in retrieved})
        kb_state = f"检索到 {len(hit_docs)} 份资料（版本 {', '.join(hit_revs)}），" \
                   f"{len(retrieved)} 个片段，未命中可直接回答的依据"
    else:
        kb_state = "检索阶段即拒答，无可用证据"

    # ---- 3. 已引用/命中的资料（citations 优先；无则用 retrieved 前 3 条）----
    if citations:
        hits = []
        for c in citations[:3]:
            hits.append({
                "doc": c.get("doc") or c.get("doc_title"),
                "rev": c.get("rev"),
                "page": c.get("page"),
                "clause_id": c.get("clause_id"),  # T-Clause：条款级追溯
            })
        if len(citations) > 3:
            pass  # hits 已经是前 3 条，summary 里不单独提示
    elif retrieved:
        hits = []
        for r in retrieved[:3]:
            hits.append({
                "doc": r.get("doc_title"),
                "rev": r.get("rev"),
                "page": r.get("page_no"),
                "clause_id": r.get("clause_id"),
            })
    else:
        hits = []

    # ---- 4. 组装 handoff_summary ----
    summary = {
        "header": header_kind,
        "question": question,
        "refusal_root_cause": root_cause,
        "kb_state": kb_state,
        "hits": hits,
        "citations_count": len(citations),
        "has_answer": bool(answer),
    }
    if ok and answer:
        # 摘要里附答案前 120 字（便于人工快速回看）
        summary["answer_preview"] = answer[:120] + ("…" if len(answer) > 120 else "")

    # ---- 5. escalation_hint ----
    escalation = _build_escalation(refusal_code, refusal_category, ok,
                                  refusal_reason)

    return {"handoff_summary": summary, "escalation_hint": escalation}


def _build_escalation(refusal_code: str | None, refusal_category: str | None,
                      ok: bool, refusal_reason: str | None) -> dict:
    """确定性升级建议（BR-HF-002 + BR-HF-003）。"""
    if ok:
        # 正常回答后用户仍转人工 → L1
        return {
            "level": "L1",
            "target_role": "一线技术支持",
            "reason": "AI 已给出答案，但用户仍需人工跟进",
            "auto_routed": False,
        }

    # 拒答：先查 refusal_code，再查 refusal_category
    key = refusal_code or refusal_category
    if key and key in ESCALATION_TABLE:
        level, target, reason = ESCALATION_TABLE[key]
    elif refusal_category and refusal_category in ESCALATION_TABLE:
        level, target, reason = ESCALATION_TABLE[refusal_category]
    else:
        # 降级：不知道什么错
        level, target, reason = "L2", "QA 知识治理", \
                                f"拒答根因未映射（refusal_code={key}），建议人工排查"

    return {
        "level": level,
        "target_role": target,
        "reason": reason,
        "auto_routed": False,
    }
