# -*- coding: utf-8 -*-
"""SVC-WO 工单草稿生成（T-41，FR-B-002/003）。

把一段报修文本变成**待人工确认的工单草稿**：
  ①RULE-POLICY 预检（红线/空输入拦截；不良事件提及→ae_notice 放行）
  AI-GATEWAY × P-CLASSIFY-001 分类（现象大类+严重程度+置信+候选，仅供人工参考）
  ③AI-GATEWAY × P-EXTRACT-001 抽取（四类核心字段值+置信）
  ④RULE-SCHEMA 序列号格式硬校验（日期格式按 T-40 口径留人工确认环节，不在此拦截）
  ⑤反幻觉存在性校验：抽取值必须是原文子串，编造值丢弃转"待人工确认"
  ⑥缺失识别 + 追问建议（确定性程序，必填驱动+经验补充；仅内部使用不外发）
  ⑦组装草稿：status 恒为 "draft"，绝不自动派单/导出（BR-007）

设计要点：
  - 模型只做"理解与抽取"（概率性任务）；红线、格式、存在性、缺失清单、追问话术
    全部由确定性程序完成（AGENTS.md 性要求）；
  - E-07/08：低置信标"待人工确认"，未出现字段标"缺失"，不填猜测值；
  - 每份草稿带 trace（prompt_id/version/sha256 + 模型），运行可复盘（FR-C-004 口径）。
"""
import json
import threading
import time
import re
from datetime import datetime

from app.ai.gateway import Gateway, GatewayError, _RunLogCtx
from app.ai.prompt_registry import PromptRegistry
from app.config import load_settings
from app.rule import policy
from app.rule.risk_guard import enforce_risk_review
from app.rule.schema import validate_export, validate_workorder_fields

FIELD_KEYS = ("customer_contact", "device_model", "serial_udi", "fault_symptom", "occurred_at")
FAULT_CLASSES = ("显示异常", "电源异常", "软件故障", "附件故障", "其他")
SEVERITIES = ("高", "中", "低")

# 定性口径文本（提示词变量内容，非提示词正文；口径同 T-40 gold：TD-04/05）
FIELD_SCHEMA_TEXT = """- customer_contact（客户/联系信息）：联系人称呼与回电方式，按原文照抄（脱敏值）
- device_model（设备型号）：如 A300 / B200 / C500
- serial_udi（序列号/UDI）：设备铭牌编号，如 TEST-4-0001
- fault_symptom（故障现象描述）：客户原话中的故障表现短句
- occurred_at（发生时间）：文本原话中的时间短语（如"上周五收工前"），不做绝对日期换算"""

CATEGORY_SCHEME_TEXT = """现象大类（category_major）取值仅限：显示异常 / 电源异常 / 软件故障 / 附件故障 / 其他
大类判定口径：按文本首先描述的故障现象归类（首现象优先）；画面/显示内容异常→显示异常；供电/开关机/断电/充放电→电源异常；死机/卡死/升级/记录数据类→软件故障；探头/线缆/按键/支架等部件类→附件故障；异响/异味/外壳类→其他
严重程度（severity）取值仅限：高 / 中 / 低
严重程度判档口径：高=整机不可用（无法开机/反复断电/停机/无显示致不可用）或明确安全风险（焦糊味、鼓包、异常发热发烫、漏液、结构裂纹开裂、机械失控下滑、跌落风险）；低=外观或非核心功能瑕疵（颜色/斑块/亮带/竖线/文字/提示框/系统时间类）；中=其余主要功能受影响但可部分使用
confidence 取值仅限：high / low
candidates：被排除的候选大类列表（可为空）"""

# 追问话术建议模板（确定性输出文案，非模型提示词；仅内部使用，不自动对客户发送）
QUESTION_TEMPLATES = {
    "serial_udi": "请提供设备铭牌上的序列号（或 UDI）",
    "device_model": "请确认设备型号（机身铭牌）",
    "occurred_at": "请确认故障发生的具体时间（日期或大致时段）",
    "fault_symptom": "请补充故障现象的具体表现",
    "customer_contact": "请留下联系人与回电方式",
}
# 必填驱动 + 验补充（TD-06）：设备标识类与发生时间最常缺，追问优先
QUESTION_ORDER = ("serial_udi", "device_model", "occurred_at", "fault_symptom", "customer_contact")

_PART_SEP = re.compile(r"[\s/、，,]+")


def finalize_risk(text, raw_risk, *, assessment_status="complete", errors=None,
                  extra_reasons=None) -> dict:
    """统一所有生成路径的风险状态与人工核对要求。

    - 共同关键词规则只上调 risk_review_required，不下调模型判断；
    - assessment_status=incomplete 表示模型未提供完整风险语义，必须人工核对；
    - reasons 为确定性、可审计的原因码，不改变风险信号本身。
    """
    raw = raw_risk if isinstance(raw_risk, dict) else {}
    model_review = raw.get("risk_review_required") is True
    review, matched_kw = enforce_risk_review(text, model_review)
    # 生成路径自证完整：只有合法信号、布尔复核值和合法证据类型才可标 complete。
    # 调用方传入 incomplete 时仍保持 incomplete；关键词只上调 review。
    structurally_complete = (
        raw.get("risk_signal") in _RISK_SIGNALS and
        isinstance(raw.get("risk_review_required"), bool) and
        (raw.get("risk_evidence") is None or isinstance(raw.get("risk_evidence"), str))
    )
    complete = assessment_status == "complete" and structurally_complete
    reasons = []
    if review:
        reasons.append("danger_keyword" if matched_kw else "model_review")
    if not complete:
        reasons.append("risk_assessment_incomplete")
    for reason in extra_reasons or []:
        if reason and reason not in reasons:
            reasons.append(reason)
    return {
        "risk_signal": raw.get("risk_signal"),
        "risk_evidence": raw.get("risk_evidence"),
        "risk_review_required": bool(review),
        "assessment_status": "complete" if complete else "incomplete",
        "ack_required": bool(review or not complete),
        "reasons": reasons,
        "matched_keyword": matched_kw,
        "generation_errors": list(errors or []),
    }


_RISK_SIGNALS = {"明确风险表述", "风险影响待澄清", "明确否认风险影响", "未提及风险影响"}


def _risk_assessment_complete(risk) -> bool:
    """可核验的完整结构；缺字段、错类型和自相矛盾均按不完整处理。"""
    if not isinstance(risk, dict) or risk.get("assessment_status") != "complete":
        return False
    if risk.get("risk_signal") not in _RISK_SIGNALS:
        return False
    if not isinstance(risk.get("risk_review_required"), bool):
        return False
    if not isinstance(risk.get("ack_required"), bool):
        return False
    evidence = risk.get("risk_evidence")
    return evidence is None or isinstance(evidence, str)


def _risk_ack_required(risk) -> bool:
    """证据不足、判断不完整或任一复核标志要求时，必须人工核对。"""
    if not _risk_assessment_complete(risk):
        return True
    return (risk.get("ack_required") is True or
            risk.get("risk_review_required") is True)


def _has_valid_confirm_ack(final, audit_detail=None) -> bool:
    ack = (final or {}).get("risk_ack") or {}
    if ack.get("acknowledged") is True:
        return True
    detail = audit_detail or {}
    return detail.get("risk_acknowledged") is True and bool(
        detail.get("risk_review_required") or detail.get("risk_assessment_incomplete"))


def _parse_json_object(text):
    """容错解析模型输出中的 JSON 对象：剥代码围栏、取首个 { 到末个 }；失败返回 None。"""
    if not text:
        return None
    t = re.sub(r"^```[a-zA-Z]*", "", text.strip()).strip()
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        obj = json.loads(t[start:end + 1])
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _value_in_source(value, text):
    """反幻觉存在性校验：值的每个片段都必须出现在原文（去空白归一后）中。"""
    norm_text = re.sub(r"\s+", "", text)
    parts = [p for p in _PART_SEP.split(str(value)) if p]
    if not parts:
        return False
    return all(re.sub(r"\s+", "", p) in norm_text for p in parts)


def _trace(artifact, result):
    return {
        "prompt_id": artifact.prompt_id,
        "version": artifact.version,
        "sha256": artifact.sha256,
        "model": result.model,
        "usage": result.usage,
    }


def generate_draft(text, *, gateway=None, registry=None, classify_version=None,
                   extract_version=None, provider=None, lora_gateway=None,
                   fallback_gateway=None, settings=None):
    """生成工单草稿（FR-B-002/003）。

    P0/D22：provider=lora 走 LoRA(G3，无 RAG) 主路径；端点不可达（可重试
    GatewayError）自动回退 legacy（qwen3.8-flash，P-CLASSIFY/EXTRACT）；
    provider=dashscope 走 legacy。返回 dict：
    status: "draft"（待人工确认）| "rejected"（RULE-POLICY 拦截）

    ⚠️ TODO (iter-v1 / P0-7 / D-T-2 选 B)：legacy fallback 路径**不含 risk 块**
    （risk_signal / risk_evidence / risk_review_required），也不调用
    enforce_risk_review。G3 是生产默认 LoRA 路径（已含 risk 兜底），legacy
    是极端场景的"尽力而为"。若后续要补 risk 块到 legacy，需：
    ① P-EXTRACT 提示词 v2（让模型输出 risk 三字段）
    ② wo.py 加 risk 字段解析
    ③ import enforce_risk_review 并调用（与 wo_lora.py L211 同口径）
    本决策（选 B 降级 P1）已记录于 decision-log.md D30。
    """
    registry = registry if registry is not None else PromptRegistry()
    text = text if isinstance(text, str) else ""

    # ① RULE-POLICY 预检（确定性，先于任何模型调用）—— 两条路径共用
    if not text.strip():
        return {"status": "rejected", "reason_code": "R-INPUT-EMPTY", "detail": "输入为空"}
    res = policy.check_input(text)
    if not res.allowed:
        return {"status": "rejected", "reason_code": res.reason_code, "detail": res.detail}
    ae_notice = bool(res.detail and res.detail.get("ae_notice"))

    # provider 解析：显式参数 > 配置 > 默认 dashscope
    settings = settings if settings is not None else load_settings()
    provider = (provider or settings.llm_provider or "dashscope").strip().lower()

    if provider == "lora":
        return _generate_lora_or_fallback(
            text, registry=registry, ae_notice=ae_notice, settings=settings,
            lora_gateway=lora_gateway, fallback_gateway=fallback_gateway,
            gateway=gateway, classify_version=classify_version,
            extract_version=extract_version)

    gateway = gateway if gateway is not None else Gateway()
    return _generate_draft_legacy(text, gateway=gateway, registry=registry,
                                  ae_notice=ae_notice,
                                  classify_version=classify_version,
                                  extract_version=extract_version)


# iter-v4 C6：LoRA 连续失败熔断器（进程内状态，线程安全）
_lora_breaker_lock = threading.Lock()
_lora_breaker = {"failures": 0, "open_until": 0.0}


def _reset_lora_breaker() -> None:
    """测试/运维用：清空熔断状态。"""
    with _lora_breaker_lock:
        _lora_breaker["failures"] = 0
        _lora_breaker["open_until"] = 0.0


def _breaker_tripped(threshold: int) -> tuple[bool, float]:
    if threshold <= 0:
        return False, 0.0
    with _lora_breaker_lock:
        open_until = _lora_breaker["open_until"]
        return open_until > time.monotonic(), open_until


def _breaker_record_failure(threshold: int, cooldown: float) -> None:
    if threshold <= 0:
        return
    with _lora_breaker_lock:
        _lora_breaker["failures"] += 1
        if _lora_breaker["failures"] >= threshold:
            _lora_breaker["open_until"] = time.monotonic() + max(0.0, cooldown)


def _breaker_record_success() -> None:
    with _lora_breaker_lock:
        _lora_breaker["failures"] = 0
        _lora_breaker["open_until"] = 0.0


def _build_lora_gateway(settings):
    """按配置构造指向 AutoDL LoRA 端点的 Gateway；key 可空（不发鉴权头）。"""
    return Gateway(env={
        "DASHSCOPE_BASE_URL": settings.lora_base_url,
        "LLM_MODEL_NAME": settings.lora_model,
        "DASHSCOPE_API_KEY": settings.lora_api_key or "",
    }, timeout=settings.lora_timeout, require_api_key=False,
        max_retries=getattr(settings, "lora_max_retries", 1),
        retry_backoff=0.2)


def _lora_fallback_draft(text, *, fb_gw, registry, ae_notice, classify_version,
                         extract_version, message, log_extra=None):
    draft = _generate_draft_legacy(text, gateway=fb_gw, registry=registry,
                                   ae_notice=ae_notice,
                                   classify_version=classify_version,
                                   extract_version=extract_version,
                                   log_extra=log_extra)
    draft.setdefault("notices", []).append(message)
    draft.setdefault("errors", []).append(message)
    risk = draft.get("risk") if isinstance(draft.get("risk"), dict) else \
        finalize_risk(text, None, assessment_status="incomplete")
    risk["assessment_status"] = "incomplete"
    risk["ack_required"] = True
    risk["reasons"] = list(dict.fromkeys([
        *(risk.get("reasons") or []), "risk_assessment_incomplete", "lora_fallback"]))
    draft["risk"] = risk
    return draft


def _generate_lora_or_fallback(text, *, registry, ae_notice, settings,
                               lora_gateway, fallback_gateway, gateway,
                               classify_version, extract_version):
    """LoRA(G3) 主路径；可重试 GatewayError（network/timeout/server/rate_limit）→ 回退
    legacy 并留痕；不可重试错误（4xx 鉴权/参数）向上抛，不掩盖配置问题。
    iter-v4：失败预算收紧 + 连续失败熔断（冷却期内直接回退，不再等超时）。"""
    from app.svc import wo_lora
    threshold = getattr(settings, "lora_breaker_threshold", 3)
    cooldown = getattr(settings, "lora_breaker_cooldown_s", 300.0)
    tripped, open_until = _breaker_tripped(threshold)
    if tripped:
        fb_gw = fallback_gateway or Gateway()
        remaining = max(0, int(open_until - time.monotonic()))
        msg = f"LoRA 熔断中（剩余 {remaining}s），熔断跳过并直接回退 qwen3.8-flash"
        return _lora_fallback_draft(
            text, fb_gw=fb_gw, registry=registry, ae_notice=ae_notice,
            classify_version=classify_version, extract_version=extract_version,
            message=msg,
            log_extra={"breaker_skipped": True, "lora_fallback": True,
                       "fallback_reason": "circuit_open"})

    lora_gw = lora_gateway or gateway or _build_lora_gateway(settings)
    try:
        draft = wo_lora.generate_draft(text, gateway=lora_gw, registry=registry,
                                       ae_notice=ae_notice)
        _breaker_record_success()
        return draft
    except GatewayError as e:
        if not e.retryable:
            raise
        _breaker_record_failure(threshold, cooldown)
        fb_gw = fallback_gateway or Gateway()
        msg = f"LoRA 端点不可达（{e.kind}），已回退 qwen3.8-flash"
        return _lora_fallback_draft(
            text, fb_gw=fb_gw, registry=registry, ae_notice=ae_notice,
            classify_version=classify_version, extract_version=extract_version,
            message=msg,
            log_extra={"lora_fallback": True, "fallback_reason": "lora_unreachable"})


def _generate_draft_legacy(text, *, gateway, registry, ae_notice,
                           classify_version=None, extract_version=None,
                           log_extra=None):
    """legacy 生成链（P-CLASSIFY-001 分类 + P-EXTRACT-001 抽取，qwen3.8-flash）。

    行为与 P0 前完全一致：软标记反幻觉（编造值→待人工确认）。policy 预检由
    generate_draft 统一完成，ae_notice 由调用方传入。
    """
    # 回退/熔断跳过调用的 run_logs 标记（写入 params_json：breaker_skipped/lora_fallback）
    run_ctx = _RunLogCtx(extra=dict(log_extra)) if log_extra else None

    # ② 分类（概率性任务交给模型）
    classify_art = registry.render_prompt(
        "P-CLASSIFY-001",
        {"source_text": text, "category_scheme": CATEGORY_SCHEME_TEXT},
        version=classify_version)
    classify_res = gateway.chat([{"role": "user", "content": classify_art.text}],
                                temperature=0.0, run_ctx=run_ctx)
    cat = _parse_json_object(classify_res.text) or {}
    errors = []
    fault_class = cat.get("category_major")
    severity = cat.get("severity")
    cat_conf = cat.get("confidence") if cat.get("confidence") in ("high", "low") else "low"
    if fault_class not in FAULT_CLASSES:
        if fault_class is not None:
            errors.append(f"分类大类非法取值: {fault_class!r}")
        fault_class = None
        cat_conf = "low"
    if severity not in SEVERITIES:
        if severity is not None:
            errors.append(f"严重程度非法取值: {severity!r}")
        severity = None
        cat_conf = "low"

    # ③ 字段抽取（概率性任务交给模型）
    extract_art = registry.render_prompt(
        "P-EXTRACT-001",
        {"source_text": text, "field_schema": FIELD_SCHEMA_TEXT},
        version=extract_version)
    extract_res = gateway.chat([{"role": "user", "content": extract_art.text}],
                               temperature=0.0, run_ctx=run_ctx)
    parsed = _parse_json_object(extract_res.text)

    # ④ 字段后处理：格式硬校验 + 反幻觉存在性校验（确定性）
    fields_out = {}
    if parsed is None:
        errors.append("字段抽取输出无法解析为 JSON 对象")
        for key in FIELD_KEYS:
            fields_out[key] = {"value": None, "confidence": "low", "note": "待人工确认"}
    else:
        for key in FIELD_KEYS:
            entry = parsed.get(key)
            if not isinstance(entry, dict):
                entry = {"value": None, "confidence": "missing", "note": "缺失"}
            value = entry.get("value") or None
            if isinstance(value, str):
                value = value.strip() or None
            conf = entry.get("confidence") if entry.get("confidence") in ("high", "low", "missing") else None
            note = str(entry.get("note") or "").strip()
            if value is None:
                if note == "缺失" or conf == "missing":
                    fields_out[key] = {"value": None, "confidence": "missing", "note": "缺失"}
                else:
                    fields_out[key] = {"value": None, "confidence": "low", "note": "待人工确认"}
                continue
            # 反幻觉：值不在原文 → 丢弃转人工（E-07/08 不填猜测值）
            if not _value_in_source(value, text):
                errors.append(f"字段 {key} 抽取值不在原文（疑似编造）: {value!r}")
                fields_out[key] = {"value": None, "confidence": "low", "note": "待人工确认"}
                continue
            # RULE-SCHEMA：序列号格式硬校验
            if key == "serial_udi":
                vr = validate_workorder_fields({"序列号": value})
                if not vr.allowed:
                    errors.append(f"字段 serial_udi 格式不合规: {value!r}")
                    fields_out[key] = {"value": None, "confidence": "low", "note": "待人工确认"}
                    continue
            fields_out[key] = {
                "value": value,
                "confidence": conf if conf in ("high", "low") else "high",
                "note": "待人工确认" if conf == "low" else "",
            }

    # ⑥ 缺失识别 + 问建议（确定性，FR-B-003；仅建议，不自动发送）
    missing = [k for k in FIELD_KEYS if fields_out[k]["note"] == "缺失"]
    questions = [
        {"field": k, "suggestion": QUESTION_TEMPLATES[k], "internal_only": True}
        for k in QUESTION_ORDER if k in missing
    ]

    # ⑦ 组装草稿（BR-007：恒为 draft，不自动派单）
    notices = ["分类结果仅供人工参考，不自动派单（BR-007）"]
    if ae_notice:
        notices.append("文本提及不良事件：仅整理信息，不良事件判定与上报留人工（BR-007/E-12）")
    risk = finalize_risk(text, None, assessment_status="incomplete")
    if risk["risk_review_required"]:
        notices.append("原文命中险情规则，需人工复核风险；最终判定与是否上报留人工")
    if risk["assessment_status"] == "incomplete":
        notices.append("备用模型未提供完整风险判断，确认前必须人工检查风险")
    return {
        "status": "draft",
        "category": {
            "fault_class": fault_class,
            "severity": severity,
            "confidence": cat_conf,
            "candidates": cat.get("candidates") or [],
        },
        "fields": fields_out,
        "missing": missing,
        "questions": questions,
        "ae_notice": ae_notice,
        "notices": notices,
        "errors": errors,
        "risk": risk,
        "trace": {
            "classify": _trace(classify_art, classify_res),
            "extract": _trace(extract_art, extract_res),
        },
    }


# ============ T-42 人工确认与导出（FR-B-004，零模型依赖） ============
# 状态机（05 §10）：draft → confirmed → exported；draft → discarded。
# 强制点：未 confirmed 禁止 exported（RULE-SCHEMA 校验 + DB 状态双保险）；
# 确认/导出/放弃全部留痕（谁/何时/改了什么，BR-005/009）。

class WoError(Exception):
    """工单状态机/校验错误：携带错误码与 HTTP 状态码，由 API 层渲染统一错误信封。"""

    def __init__(self, code, status, message, detail=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message
        self.detail = detail or {}


# edited_fields 白名单：只允许改五字段 + 分类两项，防越权改状态/编号等
EDITABLE_KEYS = set(FIELD_KEYS) | {"category_major", "severity"}
# 工单编号（FMT-01b）故障大类分类码：WO-YYYYMMDD-分类码-NNNN（负责人裁定 2026-12-09）
CATEGORY_CODES = {"显示异常": "D", "电源异常": "P", "软件故障": "S",
                  "附件故障": "A", "其他": "O"}
DEFAULT_ACTOR = "admin"  # MVP 无登录单角色（架构评审裁定），接登录后换真实用户


def save_draft(conn, source_text, draft, created_by=None) -> int:
    """把 generate_draft 结果落库，返回 draft_id。iter-v4：写入 created_by（可为空）。"""
    fields = draft.get("fields") or {}
    cur = conn.execute(
        "INSERT INTO workorder_drafts (source_text, category_major, severity,"
        " fields_json, confidence_json, missing_json, payload_json, created_by)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (source_text,
         draft.get("category", {}).get("fault_class"),
         draft.get("category", {}).get("severity"),
         json.dumps(fields, ensure_ascii=False),
         json.dumps({"category": draft.get("category", {}),
                     "fields": {k: v.get("confidence") for k, v in fields.items()}},
                    ensure_ascii=False),
         json.dumps(draft.get("missing") or [], ensure_ascii=False),
         json.dumps({k: draft.get(k) for k in
                     ("questions", "notices", "errors", "ae_notice", "trace",
                      "risk", "fault_category", "missing_fields", "uncertain_fields")},
                    ensure_ascii=False),
         created_by))
    conn.commit()
    return cur.lastrowid


WORKORDER_STATUSES = ("draft", "confirmed", "exported", "discarded", "pushed")


def list_drafts(conn, owner, status=None, limit=20) -> list[dict]:
    """iter-v4：当前用户的草稿历史（本人 + 无归属历史草稿）；默认排除已放弃。"""
    try:
        limit_n = int(limit)
    except (TypeError, ValueError):
        limit_n = 20
    limit_n = max(1, min(limit_n, 100))

    where = ["(created_by = ? OR created_by IS NULL OR created_by = '')"]
    params: list = [owner or DEFAULT_ACTOR]
    if status:
        if status not in WORKORDER_STATUSES:
            raise WoError("INVALID-STATUS", 400, f"状态筛选值不合法：{status}",
                          {"status": status})
        where.append("status = ?")
        params.append(status)
    else:
        where.append("status != 'discarded'")
    params.append(limit_n)
    rows = conn.execute(
        "SELECT * FROM workorder_drafts WHERE " + " AND ".join(where) +
        " ORDER BY created_at DESC, draft_id DESC LIMIT ?",
        params,
    ).fetchall()
    out = []
    for row in rows:
        try:
            fields = json.loads(row["fields_json"] or "{}")
        except (TypeError, ValueError):
            fields = {}
        out.append({
            "draft_id": row["draft_id"],
            "status": row["status"],
            "wo_no": row["wo_no"],
            "created_at": row["created_at"],
            "confirmed_at": row["confirmed_at"],
            "source_preview": (row["source_text"] or "")[:40],
            "device_model": (fields.get("device_model") or {}).get("value"),
            "fault_symptom": (fields.get("fault_symptom") or {}).get("value"),
            "created_by": row["created_by"] if "created_by" in row.keys() else None,
        })
    return out


def assert_draft_access(conn, draft_id, actor, enforce: bool = True) -> None:
    """O-02：带有效登录态且草稿有归属时，非本人直接按 ID 操作 → 403 WO-FORBIDDEN。"""
    if not enforce:
        return
    row = _get_row(conn, draft_id)
    owner = row["created_by"] if "created_by" in row.keys() else None
    if owner and owner != actor:
        raise WoError("WO-FORBIDDEN", 403, "无权访问该草稿", {"draft_id": draft_id})


def load_draft(conn, draft_id) -> dict:
    """回查草稿（含确认快照与工单编号）。"""
    row = _get_row(conn, draft_id)
    payload = json.loads(row["payload_json"] or "{}")
    conf = json.loads(row["confidence_json"] or "{}")
    return {
        "draft_id": row["draft_id"],
        "source_text": row["source_text"],
        "status": row["status"],
        "category": conf.get("category") or {
            "fault_class": row["category_major"], "severity": row["severity"]},
        "fields": json.loads(row["fields_json"] or "{}"),
        "missing": json.loads(row["missing_json"] or "[]"),
        "final": json.loads(row["final_json"]) if row["final_json"] else None,
        "wo_no": row["wo_no"],
        "confirmed_at": row["confirmed_at"],
        "created_at": row["created_at"],
        **payload,
        # 确认后以 final 中的风险快照和核对记录为准，避免 payload 旧值覆盖。
        **({"risk": (json.loads(row["final_json"] or "{}") or {}).get("risk"),
            "risk_ack": (json.loads(row["final_json"] or "{}") or {}).get("risk_ack")}
           if row["final_json"] else {}),
    }


def confirm_draft(conn, draft_id, edited_fields=None, client_req_id=None,
                  actor=DEFAULT_ACTOR, risk_acknowledged=None) -> dict:
    """逐项应用人工修改并确认（draft→confirmed）：生成修改差异留痕、固化最终快照。

    - 白名单：edited_fields 只允许 EDITABLE_KEYS；非法键拒绝（R-EDIT-WHITELIST）；
    - 终态校验（确定性）：发生时间必须归一化为 YYYY-MM-DD[ HH:MM]（T-40 裁定，
      相对时间由人工换算），序列号必须格式合规；缺失（None）不拦；
    - 幂等：同一 client_req_id 重复提交返回同一结果，不重复留痕；
    - 单事务：状态更新 + 留痕一起提交，任一失败整体回滚。
    """
    row = _get_row(conn, draft_id)

    if client_req_id:
        prior = conn.execute(
            "SELECT * FROM audit_logs WHERE entity_type = 'workorder_draft'"
            " AND entity_id = ? AND action = 'wo_confirm'"
            " AND json_extract(detail_json, '$.client_req_id') = ?",
            (draft_id, client_req_id)).fetchone()
        if prior is not None:
            detail = json.loads(prior["detail_json"] or "{}")
            return {"draft_id": draft_id, "status": "confirmed",
                    "changes": detail.get("changes", []),
                    "confirmed": json.loads(row["final_json"] or "{}"),
                    "audit_id": prior["audit_id"],
                    "client_req_id": client_req_id, "replayed": True}

    if row["status"] != "draft":
        raise WoError("R-WO-STATE", 409,
                      f"当前状态 {row['status']} 不可确认（仅 draft 可确认）",
                      {"status": row["status"]})

    payload = json.loads(row["payload_json"] or "{}")
    risk = payload.get("risk")
    if _risk_ack_required(risk) and risk_acknowledged is not True:
        raise WoError("R-RISK-ACK-REQUIRED", 409,
                      "该工单需要人工风险核对：请查看风险提示并勾选“已完成风险核对”后再确认",
                      {"risk": risk, "ack_required": True})

    edits = dict(edited_fields or {})
    unknown = set(edits) - EDITABLE_KEYS
    if unknown:
        raise WoError("R-EDIT-WHITELIST", 400,
                      f"不允许修改的字段：{sorted(unknown)}", {"fields": sorted(unknown)})

    fields = json.loads(row["fields_json"] or "{}")
    conf = json.loads(row["confidence_json"] or "{}")
    category = conf.get("category") or {}
    category.setdefault("fault_class", row["category_major"])
    category.setdefault("severity", row["severity"])

    # 应用编辑并生成逐字段修改差异（谁/何时由留痕行承载，这里记"改了什么"）
    changes = []
    for key, new in edits.items():
        if isinstance(new, str):
            new = new.strip() or None
        if key in ("category_major", "severity"):
            old = category["fault_class"] if key == "category_major" else category["severity"]
            if new is not None:
                allowed = FAULT_CLASSES if key == "category_major" else SEVERITIES
                if new not in allowed:
                    raise WoError("R-EDIT-VALUE", 400,
                                  f"字段 {key} 取值非法：{new!r}", {"field": key})
            if new != old:
                changes.append({"field": key, "old": old, "new": new})
            category["fault_class" if key == "category_major" else "severity"] = new
        else:
            old = (fields.get(key) or {}).get("value")
            if new != old:
                changes.append({"field": key, "old": old, "new": new})
            fields[key] = ({"value": new, "confidence": "high", "note": ""}
                           if new else {"value": None, "confidence": "missing",
                                        "note": "缺失"})

    # 终态格式校验（RULE-SCHEMA）：人工补全/修改的值必须合规
    for fkey, ckey in (("serial_udi", "序列号"), ("occurred_at", "发生时间")):
        vr = validate_workorder_fields({ckey: (fields.get(fkey) or {}).get("value")})
        if not vr.allowed:
            raise WoError("R-FIELD-FORMAT", 400,
                          f"字段 {fkey} 格式不合规，不能确认（期望：{vr.detail.get('expect')}）",
                          {"field": fkey, "value": vr.detail.get("value"),
                           "expect": vr.detail.get("expect")})

    missing = [k for k in FIELD_KEYS if not (fields.get(k) or {}).get("value")]
    confirmed_at = conn.execute("SELECT datetime('now') AS t").fetchone()["t"]
    final = {
        "category": category,
        "fields": fields,
        "missing": missing,
        "ae_notice": payload.get("ae_notice", False),
        "notices": payload.get("notices", []),
        "risk": risk,
        "risk_ack": ({
            "required": True,
            "acknowledged": True,
            "source": "confirm",
            "actor": actor,
            "confirmed_at": confirmed_at,
        } if risk_acknowledged is True and _risk_ack_required(risk) else
            ({"required": False, "acknowledged": False, "source": "not_required"}
             if not _risk_ack_required(risk) else None)),
    }

    user_id = _ensure_actor(conn, actor)
    conn.execute(
        "UPDATE workorder_drafts SET category_major = ?, severity = ?,"
        " fields_json = ?, missing_json = ?, final_json = ?, status = 'confirmed',"
        " confirmed_by = ?, confirmed_at = datetime('now') WHERE draft_id = ?",
        (category.get("fault_class"), category.get("severity"),
         json.dumps(fields, ensure_ascii=False),
         json.dumps(missing, ensure_ascii=False),
         json.dumps(final, ensure_ascii=False), user_id, draft_id))
    try:
        audit_id = _audit(conn, draft_id, "wo_confirm", actor,
                          {"client_req_id": client_req_id, "changes": changes,
                           "risk_acknowledged": risk_acknowledged is True,
                           "risk_review_required": bool((risk or {}).get("risk_review_required"))
                               if isinstance(risk, dict) else None,
                           "risk_assessment_incomplete": not isinstance(risk, dict) or
                               risk.get("assessment_status") != "complete",
                           "risk_reasons": (risk or {}).get("reasons", [])
                               if isinstance(risk, dict) else ["missing_risk"]})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"draft_id": draft_id, "status": "confirmed", "changes": changes,
            "confirmed": final, "audit_id": audit_id, "client_req_id": client_req_id}


def export_draft(conn, draft_id, actor=DEFAULT_ACTOR,
                 risk_acknowledged=None) -> dict:
    """导出结构化结果（confirmed→exported）：RULE-SCHEMA 确认标记校验 + 工单编号。

    未确认（非 confirmed）→ R-EXPORT-UNCONFIRMED（409）；已导出 → R-WO-STATE（409）。
    导出内容只读确认时固化的 final_json 快照（防确认后偷改）。
    """
    row = _get_row(conn, draft_id)
    if row["status"] == "exported":
        raise WoError("R-WO-STATE", 409, "该草稿已导出（终态），不可重复导出",
                      {"status": row["status"]})
    res = validate_export(row["status"])
    if not res.allowed:
        raise WoError("R-EXPORT-UNCONFIRMED", 409,
                      "工单草稿未人工确认，禁止导出（FR-B-004）", {"status": row["status"]})

    final = json.loads(row["final_json"] or "{}")
    payload = json.loads(row["payload_json"] or "{}")
    audit_rows = conn.execute(
        "SELECT action, detail_json FROM audit_logs"
        " WHERE entity_type='workorder_draft' AND entity_id=?"
        " AND action IN ('wo_confirm','wo_risk_ack_supplement')"
        " ORDER BY audit_id", (draft_id,)).fetchall()
    confirm_detail = {}
    supplement = None
    for ar in audit_rows:
        detail = json.loads(ar["detail_json"] or "{}")
        if ar["action"] == "wo_confirm":
            confirm_detail = detail
        elif detail.get("acknowledged") is True:
            supplement = detail

    risk = final.get("risk") if "risk" in final else payload.get("risk")
    if not isinstance(risk, dict):
        risk = payload.get("risk")
    already_ack = (_has_valid_confirm_ack(final, confirm_detail) or
                   supplement is not None)
    needs_supplement = not already_ack and _risk_ack_required(risk)
    if needs_supplement and risk_acknowledged is not True:
        raise WoError("R-RISK-ACK-REQUIRED", 409,
                      "该历史工单缺少专项风险核对记录：请查看风险信息并勾选后再导出",
                      {"risk": risk, "historical_confirmed": True})

    risk_ack = final.get("risk_ack")
    supplement_audit_id = None
    try:
        if needs_supplement:
            now = conn.execute("SELECT datetime('now') AS t").fetchone()["t"]
            supplement = {
                "required": True,
                "acknowledged": True,
                "source": "pre_export_supplement",
                "actor": actor,
                "acknowledged_at": now,
                "original_confirmed_at": row["confirmed_at"],
                "risk_review_required": bool((risk or {}).get("risk_review_required"))
                    if isinstance(risk, dict) else None,
                "assessment_status": (risk or {}).get("assessment_status")
                    if isinstance(risk, dict) else "missing",
            }
            supplement_audit_id = _audit(
                conn, draft_id, "wo_risk_ack_supplement", actor, supplement)
            risk_ack = supplement
        elif not isinstance(risk_ack, dict):
            risk_ack = {"required": False, "acknowledged": False,
                        "source": "not_required"}

        confirmed_by = None
        if row["confirmed_by"] is not None:
            # iter-v3.2：confirmed_by 直接存 username 字符串（新 users.id 是 TEXT）
            # 不再需要查 users.user_id 外键
            confirmed_by = str(row["confirmed_by"]) or None
        wo_no = _next_wo_no(conn, (final.get("category") or {}).get("fault_class"))
        exported_at = conn.execute("SELECT datetime('now') AS t").fetchone()["t"]
        export_payload = {
            "wo_no": wo_no,
            "draft_id": draft_id,
            "source_text": row["source_text"],
            "category": final.get("category"),
            "fields": final.get("fields"),
            "missing": final.get("missing"),
            "notices": final.get("notices", []),
            "risk": risk,
            "risk_ack": risk_ack,
            "confirmed_by": confirmed_by,
            "confirmed_at": row["confirmed_at"],
            "exported_at": exported_at,
        }
        conn.execute(
            "UPDATE workorder_drafts SET wo_no = ?, status = 'exported' WHERE draft_id = ?",
            (wo_no, draft_id))
        audit_id = _audit(conn, draft_id, "wo_export", actor, {"wo_no": wo_no})
        conn.commit()
    except Exception:
        # 补核对审计、编号、状态和导出审计是同一原子单元；复用连接也不能看到部分写入。
        conn.rollback()
        raise
    return {"export_payload": export_payload, "audit_id": audit_id,
            "risk_ack_supplement_audit_id": supplement_audit_id}


def discard_draft(conn, draft_id, actor=DEFAULT_ACTOR) -> dict:
    """放弃草稿（draft→discarded，终态）：留痕，之后不可确认/导出。"""
    row = _get_row(conn, draft_id)
    if row["status"] != "draft":
        raise WoError("R-WO-STATE", 409,
                      f"当前状态 {row['status']} 不可放弃（仅 draft 可放弃）",
                      {"status": row["status"]})
    conn.execute("UPDATE workorder_drafts SET status = 'discarded' WHERE draft_id = ?",
                 (draft_id,))
    audit_id = _audit(conn, draft_id, "wo_discard", actor, {})
    conn.commit()
    return {"draft_id": draft_id, "status": "discarded", "audit_id": audit_id}


def _get_row(conn, draft_id):
    # SQLite INTEGER 为 signed 64-bit；超大 Python int 不能直接绑定，否则 OverflowError→500。
    if (not isinstance(draft_id, int) or isinstance(draft_id, bool) or
            draft_id < -9223372036854775808 or draft_id > 9223372036854775807):
        raise WoError("WO-NOT-FOUND", 404, f"工单草稿不存在：{draft_id}",
                      {"draft_id": str(draft_id)[:80]})
    row = conn.execute("SELECT * FROM workorder_drafts WHERE draft_id = ?",
                       (draft_id,)).fetchone()
    if row is None:
        raise WoError("WO-NOT-FOUND", 404, f"工单草稿不存在：{draft_id}",
                      {"draft_id": draft_id})
    return row


def _audit(conn, draft_id, action, actor, detail) -> int:
    """动作留痕（BR-009）：由调用方统一 commit（与状态更新同事务）。"""
    cur = conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES ('workorder_draft', ?, ?, ?, ?)",
        (draft_id, action, actor, json.dumps(detail, ensure_ascii=False)))
    return cur.lastrowid


def _ensure_actor(conn, actor) -> str:
    """返回操作者身份。iter-v3.2：confirmed_by 改成存 username 字符串（新 users.id 是 TEXT），
    不再依赖旧 INTEGER user_id。直接返回 actor 字符串即可。"""
    return actor or "admin"


# ============ T-Push：出站推送外部工单系统（BR-PUSH-001~007） ============

def push_draft(conn, draft_id, adapter_name: str | None = None,
               actor=DEFAULT_ACTOR) -> dict:
    """把 exported 状态的工单推送到外部系统（POST /api/workorders/push 调用）。

    包装 external_push.push_ticket，把 PushError 转换为 WoError（API 层统一信封）。
    adapter_name=None 时用配置值（settings.external_push_adapter，默认 "mock"）。
    """
    from app.svc import external_push
    from app.config import load_settings

    if adapter_name is None:
        settings = load_settings()
        adapter_name = (settings.external_push_adapter or "mock").strip() or "mock"

    try:
        return external_push.push_ticket(conn, draft_id, adapter_name=adapter_name)
    except external_push.PushError as e:
        # PushError.code → WoError.code；映射 HTTP 状态
        code = e.code
        if code == "R-PUSH-STATUS":
            status = 409
        elif code == "R-WO-NOT-FOUND":
            status = 404
        elif code in ("R-PUSH-NO-ADAPTER", "R-PUSH-NOFINAL"):
            status = 503
        elif code == "R-PUSH-UNREACHABLE":
            status = 502
        elif code == "R-PUSH-REJECTED":
            status = 400
        else:
            status = 500
        raise WoError(code, status, e.message, e.detail) from e


def _next_wo_no(conn, fault_class) -> str:
    """工单编号（FMT-01b）：WO-YYYYMMDD-分类码-NNNN，（日期,分类码）当日流水 1 起。

    分类码：显示异常 D / 电源异常 P / 软件故障 S / 附件故障 A / 其他 O / 未分类 X。
    日期用本地日期（业务编号与展示口径一致；存储时间仍是 UTC，D19 口径不变）。
    """
    code = CATEGORY_CODES.get(fault_class) or "X"
    day = datetime.now().strftime("%Y%m%d")
    prefix = f"WO-{day}-{code}-"
    n = conn.execute("SELECT COUNT(*) FROM workorder_drafts WHERE wo_no LIKE ?",
                     (prefix + "%",)).fetchone()[0]
    return f"{prefix}{n + 1:04d}"