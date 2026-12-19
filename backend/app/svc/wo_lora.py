# -*- coding: utf-8 -*-
"""P0/D22：LoRA 微调模型（G3，无 RAG）工单草稿生成链。

与 T-43 实验口径（experiments/finetune/woexp.py）逐字对齐：
- 提示词走注册表 P-WOSFT-001（system）+ P-WOSFT-002（user），禁内联；
- 输出规范化为 10 字段（确定性收敛，与训练/评分同口径）；
- 字段映射到生产 SVC-WO 的 5 字段结构；
- 硬接地：未接地值清空并标缺失（不流出编造值，含 risk_evidence）；
- 新增只读 risk 块（risk_signal / risk_evidence / risk_review_required）。

注意：本模块不 import experiments/，避免 backend↔实验耦合；规范化逻辑在此复刻，
与 woexp.normalize_prediction 行为对齐（由 test_wo_lora 与交叉向量验证）。
从 app.svc.wo 懒加载共享辅助（_parse_json_object / _value_in_source / _trace / 常量），
避免循环导入——app.svc.wo 在调度本模块时已完成加载。
"""
from app.ai.gateway import GatewayError  # noqa: F401  (由调用方捕获以回退)
from app.ai.prompt_registry import PromptRegistry
from app.rule.risk_guard import enforce_risk_review
from app.rule.schema import validate_workorder_fields

# ---- P-WOSFT 10 字段 schema 常量（与 woexp 对齐，训练 gold / 评分同一套）----
_FIELD_KEYS = ("model", "serial_number", "occurrence_time", "symptom")
_ALL_KEYS = _FIELD_KEYS + (
    "fault_category", "missing_fields", "uncertain_fields",
    "risk_signal", "risk_evidence", "risk_review_required",
)
FAULT_CATEGORIES = ("显示异常", "电源异常", "软件故障", "附件故障", "其他")
RISK_SIGNALS = ("明确风险表述", "风险影响待澄清", "明确否认风险影响", "未提及风险影响")
_MISS_OK = {"model", "serial_number", "occurrence_time", "symptom"}
_UNC_OK = {"model", "serial_number", "occurrence_time", "symptom", "fault_category"}
NO_CONTEXT = "（本次无参考资料）"
DEFAULT_CHANNEL = "客户报修"
TEMPERATURE = 0.0

# P-WOSFT 字段 → 生产字段 映射（customer_contact 无来源，恒缺失）
_FIELD_TO_PROD = {
    "model": "device_model",
    "serial_number": "serial_udi",
    "occurrence_time": "occurred_at",
    "symptom": "fault_symptom",
}


def _norm_str(v):
    if v is None:
        return None
    s = str(v).strip()
    return s if s else None


def _deps():
    """懒加载 app.svc.wo 的共享辅助（避免循环导入）。"""
    from app.svc import wo as _wo
    return _wo


def normalize_prediction(text):
    """把模型原始输出规范化为 10 字段记录（确定性，与 woexp.normalize_prediction 对齐）。

    parse_ok=False（JSON 解析失败或缺键）→ 各字段置空、记 errors，但不抛异常。
    枚举/类型非法 → 该字段置 None 并记 errors，parse_ok 仍 True。
    """
    wo = _deps()
    errors = []
    fail = {"raw": text, "parse_ok": False, "errors": errors,
            "model": None, "serial_number": None, "occurrence_time": None,
            "symptom": None, "fault_category": None,
            "missing_fields": [], "uncertain_fields": [],
            "risk_signal": None, "risk_evidence": None,
            "risk_review_required": False}
    obj = wo._parse_json_object(text)
    if obj is None:
        errors.append("P-WOSFT 输出 JSON 解析失败")
        return fail
    missing_keys = [k for k in _ALL_KEYS if k not in obj]
    if missing_keys:
        errors.append(f"P-WOSFT 输出缺键: {missing_keys}")
        return fail

    rec = dict(fail)
    rec["parse_ok"] = True
    rec["raw"] = text
    rec["errors"] = errors
    for k in _FIELD_KEYS:
        rec[k] = _norm_str(obj.get(k))

    fc = obj.get("fault_category")
    if fc in FAULT_CATEGORIES:
        rec["fault_category"] = fc
    else:
        errors.append(f"fault_category 非法枚举: {fc!r}")

    def _clean_list(val, ok_set, name):
        if not isinstance(val, list):
            errors.append(f"{name} 不是列表")
            return []
        out, seen = [], set()
        for item in val:
            if item in ok_set and item not in seen:
                out.append(item)
                seen.add(item)
            elif item not in ok_set:
                errors.append(f"{name} 含非法字段名: {item!r}")
        return out

    rec["missing_fields"] = _clean_list(obj.get("missing_fields"), _MISS_OK, "missing_fields")
    rec["uncertain_fields"] = _clean_list(obj.get("uncertain_fields"), _UNC_OK, "uncertain_fields")
    overlap = set(rec["missing_fields"]) & set(rec["uncertain_fields"])
    if overlap:
        errors.append(f"missing/uncertain 互斥违规: {sorted(overlap)}")

    rs = obj.get("risk_signal")
    if rs in RISK_SIGNALS:
        rec["risk_signal"] = rs
    else:
        errors.append(f"risk_signal 非法枚举: {rs!r}")

    raw_evidence = obj.get("risk_evidence")
    if raw_evidence is not None and not isinstance(raw_evidence, str):
        errors.append(f"risk_evidence 非字符串: {type(raw_evidence).__name__}")
    rec["risk_evidence"] = _norm_str(raw_evidence)

    rr = obj.get("risk_review_required")
    if isinstance(rr, bool):
        rec["risk_review_required"] = rr
    else:
        errors.append(f"risk_review_required 非布尔: {rr!r}")
        rec["risk_review_required"] = False
    return rec


def _build_messages(text, registry):
    """构造 P-WOSFT system + user 两条消息（与训练分布对齐，context=无参考资料）。"""
    sys_art = registry.render_prompt("P-WOSFT-001", {})
    usr_art = registry.render_prompt("P-WOSFT-002", {
        "channel": DEFAULT_CHANNEL,
        "source_text": str(text),
        "context": NO_CONTEXT,
    })
    return sys_art, usr_art, [
        {"role": "system", "content": sys_art.text},
        {"role": "user", "content": usr_art.text},
    ]


def generate_draft(text, *, gateway, registry, ae_notice: bool = False) -> dict:
    """LoRA(G3) 生成工单草稿。返回与 generate_draft 同构的 dict，外加 risk 块。

    调用方（app.svc.wo.generate_draft）负责 RULE-POLICY 预检与可重试错误回退；
    本函数不捕获 GatewayError——让其向上传播以便回退判断。
    """
    wo = _deps()
    registry = registry if registry is not None else PromptRegistry()
    text = text if isinstance(text, str) else ""
    errors = []

    sys_art, usr_art, messages = _build_messages(text, registry)
    res = gateway.chat(messages, temperature=TEMPERATURE)
    rec = normalize_prediction(res.text)
    errors.extend(rec["errors"])

    # ---- 字段映射 + 硬接地（确定性）----
    fields_out = {}
    prod_fields = wo.FIELD_KEYS
    for key in prod_fields:
        if key == "customer_contact":
            # P-WOSFT 不抽取联系人 → 恒缺失，人工补
            fields_out[key] = {"value": None, "confidence": "missing", "note": "缺失"}
            continue
        src = next(s for s, p in _FIELD_TO_PROD.items() if p == key)
        raw = rec[src]
        in_missing = src in rec["missing_fields"]
        in_uncertain = src in rec["uncertain_fields"]

        # 硬接地：值不在原文 → 清空 + 标缺失（不流出编造值）
        if raw is not None and not wo._value_in_source(raw, text):
            errors.append(f"字段 {key} 抽取值不在原文（疑似编造，硬拦截清空）: {raw!r}")
            fields_out[key] = {"value": None, "confidence": "missing", "note": "缺失"}
            continue
        # 序列号格式硬校验（RULE-SCHEMA）
        if key == "serial_udi" and raw is not None:
            vr = validate_workorder_fields({"序列号": raw})
            if not vr.allowed:
                errors.append(f"字段 serial_udi 格式不合规: {raw!r}")
                fields_out[key] = {"value": None, "confidence": "missing", "note": "缺失"}
                continue
        if raw is None:
            if in_missing:
                fields_out[key] = {"value": None, "confidence": "missing", "note": "缺失"}
            elif in_uncertain:
                fields_out[key] = {"value": None, "confidence": "low", "note": "不确定"}
            else:
                fields_out[key] = {"value": None, "confidence": "low", "note": "待人工确认"}
            continue
        conf = "low" if in_uncertain else "high"
        note = "不确定" if in_uncertain else ""
        fields_out[key] = {"value": raw, "confidence": conf, "note": note}

    # ---- 缺失识别 + 追问建议（与 legacy 同口径）----
    missing = [k for k in prod_fields if fields_out[k]["note"] == "缺失"]
    questions = [
        {"field": k, "suggestion": wo.QUESTION_TEMPLATES[k], "internal_only": True}
        for k in wo.QUESTION_ORDER if k in missing
    ]

    # ---- 风险块（risk_evidence 同样须接地）----
    risk_evidence = rec["risk_evidence"]
    if risk_evidence is not None and not wo._value_in_source(risk_evidence, text):
        errors.append("risk_evidence 未接地原文，已清空")
        risk_evidence = None
    rr = bool(rec["risk_review_required"])
    # T1 确定性安全兜底（D27 / SpecDD §8）：原文命中险情关键词 → 强制复核
    # 只上调不下调；不改 risk_signal 语义分类，命中留痕 errors 供人工参考
    rr, matched_kw = enforce_risk_review(text, rr)
    if matched_kw is not None:
        errors.append(f"原文含险情（{matched_kw}），已强制人工复核")
    risk_complete = rec.get("parse_ok") is True and not any(
        ("risk_signal" in e or "risk_review_required" in e or
         "risk_evidence" in e) for e in errors)
    risk = wo.finalize_risk(
        text,
        {"risk_signal": rec["risk_signal"], "risk_evidence": risk_evidence,
         "risk_review_required": rr},
        assessment_status="complete" if risk_complete else "incomplete",
        errors=[e for e in errors if "risk_" in e or "risk" in e],
    )

    # ---- 分类映射（5 枚举与生产一致；P-WOSFT 无 severity）----
    fault_class = rec["fault_category"] if rec["fault_category"] in wo.FAULT_CLASSES else None
    cat_conf = "high" if fault_class is not None else "low"

    notices = ["分类结果仅供人工参考，不自动派单（BR-007）"]
    if ae_notice:
        notices.append("文本提及不良事件：仅整理信息，不良事件判定与上报留人工（BR-007/E-12）")
    if rr:
        notices.append("模型提示需人工复核风险（risk_review_required=true）；"
                       "最终风险判定与是否上报留人工，本标记不构成监管结论")

    trace = {
        "wosft_system": wo._trace(sys_art, res),
        "wosft_user": wo._trace(usr_art, res),
        # 兼容旧消费者（trace.classify / trace.extract）：均指向本次 P-WOSFT 调用
        "classify": wo._trace(usr_art, res),
        "extract": wo._trace(usr_art, res),
    }
    return {
        "status": "draft",
        "category": {
            "fault_class": fault_class,
            "severity": None,
            "confidence": cat_conf,
            "candidates": [],
        },
        "fields": fields_out,
        "missing": missing,
        "questions": questions,
        "risk": risk,
        "fault_category": rec["fault_category"],
        "missing_fields": rec["missing_fields"],
        "uncertain_fields": rec["uncertain_fields"],
        "ae_notice": ae_notice,
        "notices": notices,
        "errors": errors,
        "trace": trace,
    }
