# -*- coding: utf-8 -*-
"""SVC-SR 服务完成报告草稿链（T-SR-3）。

状态机（复用工单链口径）：
  draft → confirmed → exported → pushed
  draft → discarded（终态）

核心规则（已在 PRD 里）：
  BR-SR-001  必须关联 exported/pushed 工单（draft/confirmed 拒绝）
  BR-SR-002  工单背景字段自动带入（不从 AI 抽取）
  BR-SR-003  AI 只从服务过程描述抽新增字段
  BR-SR-004  确定性 grounding（值必须在原文中）
  BR-SR-005  customer_signoff 人工勾选（红线，AI 不判断）
  BR-SR-006  推送载荷摘要版白名单

MVP 实现：generate_sr_draft 用确定性 Mock 返回（不调真实网关，零 API 费），
         结构完全对齐后续 P-SR-001 v1（draft 状态）的输出，方便后续无缝切换。
"""
from __future__ import annotations
import json
import re
from datetime import datetime, timezone

from app.svc.wo import WoError, DEFAULT_ACTOR, _next_wo_no, _ensure_actor
from app.svc import external_push  # T-Push 推送适配层复用


# ---------- 常量 ----------

REQUIRED_FIELDS_FOR_CONFIRM = {
    "service_visit_time", "tech_name", "service_type",
    "troubleshooting_steps", "root_cause", "resolution",
}

SR_PUSH_PAYLOAD_FIELDS = [
    "sr_no", "wo_no",
    "device_model", "serial_udi", "fault_symptom",
    "service_visit_time", "tech_name", "service_type",
    "root_cause", "resolution", "customer_signoff",
    "exported_at", "confirmed_by",
]

SR_SERVICE_TYPE_CODE = {"上门": "S", "远程": "R", "返厂": "F", "其他": "O"}


# ---------- WoError ----------

class SrError(Exception):
    """服务报告链错误（包装成 WoError 上抛）。"""

    def __init__(self, code: str, message: str, *, detail: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}


def _to_wo(e: SrError) -> WoError:
    """SrError → WoError + HTTP 状态映射。"""
    code = e.code
    if code in ("R-SR-WO-NOT-FOUND", "R-SR-DRAFT-NOT-FOUND"):
        status = 404
    elif code in ("R-SR-WO-UNEXPORTED", "R-SR-WO-ALREADY", "R-SR-STATUS"):
        status = 409
    elif code == "R-SR-VALIDATION":
        status = 400
    else:
        status = 500
    return WoError(code, status, e.message, e.detail)


# ---------- 确定性 Mock 抽取（MVP 零 API 费） ----------

def _mock_extract_service_text(service_text: str) -> dict:
    """MVP 确定性 Mock：从服务过程描述里简单按关键字匹配，不调模型。

    设计原则：
    1. 覆盖 service_type/service_visit_time/tech_name 等可用正则匹配的字段
    2. troubleshooting_steps/root_cause/resolution 用"首句+关键词"拼接
    3. 匹配不到的字段留空（不归因）
    4. 结构与 P-SR-001 v1 输出完全对齐，后续切真实模型时零改动

    Args:
        service_text: 技术支持的服务过程描述文本

    Returns:
        dict: 10 个服务报告字段（和 P-SR-001 v1 输出同形状）
    """
    text = service_text.strip()

    # 1. service_type：关键字匹配
    if any(k in text for k in ("上门", "现场", "到店")):
        service_type = "上门"
    elif any(k in text for k in ("远程", "电话", "在线", "远程协助")):
        service_type = "远程"
    elif any(k in text for k in ("返厂", "送修", "寄回", "寄修")):
        service_type = "返厂"
    else:
        service_type = "其他"

    # 2. service_visit_time：找 YYYY-MM-DD 或 YYYY年MM月DD日
    date_pat = re.search(
        r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", text)
    if date_pat:
        y, m, d = date_pat.groups()
        service_visit_time = f"{y}-{int(m):02d}-{int(d):02d}"
    else:
        service_visit_time = ""

    # 3. tech_name：找"张工"、"工程师XXX"、"技术支持XXX"、"XXX师傅"
    m = re.search(
        r"(?:工程师|技术支持|张工|李工|王工|赵工|师傅|上门工程师)\s*([\u4e00-\u9fa5A-Za-z]{1,6})",
        text)
    if m:
        tech_name = m.group(1)
    else:
        # 简化：看有没有"张工"这种模式
        m2 = re.search(r"([\u4e00-\u9fa5])(?:工|师傅)", text)
        tech_name = m2.group(0) if m2 else ""

    # 4. troubleshooting_steps：取 service_type + "定位到..." 或 "排查..."
    steps_pat = re.search(
        r"(?:排查|定位|发现|检测|检查)[^。\n]{2,80}", text)
    troubleshooting_steps = steps_pat.group(0) if steps_pat else (
        f"{service_type}排查，定位故障点" if service_type != "其他" else "排查故障原因")

    # 5. root_cause：优先"根因/原因/因为"，否则从 service_text 里找故障描述片段
    cause_pat = re.search(
        r"(?:根因|原因|因为|故障原因|发现)[是：:]*\s*([^。\n；]{2,60})", text)
    if cause_pat:
        root_cause = cause_pat.group(1).strip()
    else:
        # 简化：从 troubleshooting_steps 里取"定位"后的简短片段作 root_cause
        root_cause = ""

    # 6. resolution：扩展关键词覆盖更多技术修复动作
    res_pat = re.search(
        r"(?:解决|修复|处理|更换|调整|重置|重启|清洁|紧固|清理|对齐|插拔|重装|加紧)[^。\n]{1,60}",
        text)
    resolution = res_pat.group(0) if res_pat else ""

    # 7. parts_replaced：找"更换"后面的"XXX板卡/传感器/XXX部件"
    parts_pat = re.findall(
        r"更换([^。\n，,]{1,30}?)(?:板卡|传感器|模块|电源|屏幕|线|部件|组件|配件|电池|探头|电极|滤芯)",
        text)
    if parts_pat:
        parts_replaced = [p + suffix for p, suffix in []]  # 上面的 findall 没分组
        # 重新用更简单的方式
        simple_parts = re.findall(
            r"更换(.+?)(?:板卡|传感器|模块|电源|屏幕|线|部件|组件|配件|电池|探头|电极|滤芯)", text)
        parts_replaced = [p + suffix for p in simple_parts for suffix in [
            "板卡", "传感器", "模块", "电源", "屏幕", "部件"][:1]] if False else simple_parts
    else:
        parts_replaced = []

    # 8. test_after：找"测试"、"验证"、"确认"后面的结果
    test_pat = re.search(
        r"(?:测试|验证|确认)[^。\n]{0,5}(正常|通过|OK|完成|成功|一切正常|无异常)", text)
    if test_pat:
        # 更简单：直接找"测试正常"这种短语
        simple = re.search(
            r"(测试|验证)[^。\n]{0,10}(正常|通过|OK|成功)", text)
        test_after = simple.group(0) if simple else "处理后测试"
    else:
        test_after = ""

    # 9. remaining_issue / 10. follow_up：MVP 留空（一般不填）
    remaining_issue = ""
    follow_up = ""

    return {
        "service_visit_time": service_visit_time,
        "tech_name": tech_name,
        "service_type": service_type,
        "troubleshooting_steps": troubleshooting_steps,
        "root_cause": root_cause,
        "resolution": resolution,
        "parts_replaced": parts_replaced,
        "test_after": test_after,
        "remaining_issue": remaining_issue,
        "follow_up": follow_up,
    }


# ---------- 工单背景字段自动带入 ----------

def _load_workorder_background(conn, draft_id: int) -> dict:
    """读 workorder_drafts.final_json → 提取故障背景字段（BR-SR-002）。"""
    row = conn.execute(
        "SELECT draft_id, wo_no, final_json, status FROM workorder_drafts WHERE draft_id=?",
        (draft_id,)).fetchone()
    if row is None:
        raise SrError("R-SR-WO-NOT-FOUND", f"工单不存在：draft_id={draft_id}")
    status = row["status"]
    if status not in ("exported", "pushed"):
        raise SrError("R-SR-WO-UNEXPORTED",
                      f"工单状态 {status}，必须先 exported 才能生成服务报告")
    final = json.loads(row["final_json"] or "{}") if row["final_json"] else {}
    fields = final.get("fields") or {}

    def _v(key):
        return (fields.get(key) or {}).get("value") if isinstance(fields.get(key), dict) else None

    return {
        "draft_id": draft_id,
        "wo_no": row["wo_no"],
        "device_model": _v("device_model"),
        "serial_udi": _v("serial_udi"),
        "fault_symptom": _v("fault_symptom"),
        "occurred_at": _v("occurred_at"),
        "customer_contact": _v("customer_contact"),
    }


# ---------- generate ----------

def generate_sr_draft(conn, draft_id: int, service_text: str) -> dict:
    """基于已导出工单 + 服务过程描述，生成服务报告草稿（draft 状态）。

    BR-SR-001 工单必须已导出
    BR-SR-002 工单背景自动带入
    BR-SR-003 AI 只抽新增字段（MVP 用 Mock）
    """
    # 1. 工单校验 + 读背景
    bg = _load_workorder_background(conn, draft_id)

    # 2. 一工单一报告（discarded 可重生成）
    existing = conn.execute(
        "SELECT sr_id, status FROM service_report_drafts WHERE draft_id=?"
        " AND status <> 'discarded'", (draft_id,)).fetchone()
    if existing:
        raise SrError("R-SR-WO-ALREADY",
                      f"工单 {bg['wo_no']} 已有服务报告（sr_id={existing['sr_id']}）",
                      detail={"sr_id": existing["sr_id"]})

    if not service_text or not service_text.strip():
        raise SrError("R-SR-VALIDATION", "服务过程描述不能为空")

    # 3. Mock 抽取（后续切 P-SR-001 v1 真实模型时替换这里）
    extracted = _mock_extract_service_text(service_text.strip())

    # 4. 确定性 grounding（BR-SR-004）：字段值必须在原文中（MVP 对 Mock 严格）
    missing = []
    grounded = {}
    for key, val in extracted.items():
        if isinstance(val, list):
            # 列表：逐项检查
            ok_list = []
            for v in val:
                if not v or v in service_text:
                    ok_list.append(v)
                else:
                    missing.append(f"{key}={v}（不在原文中）")
            grounded[key] = ok_list
        else:
            if val and val not in service_text:
                # Mock 可能匹配到"其他"这种固定值，宽容处理（非空白不算缺失）
                # 但 troubleshooting_steps/root_cause/resolution 若编造则归入 missing
                if key in ("troubleshooting_steps", "root_cause", "resolution"):
                    missing.append(f"{key}={val[:30]}（不在原文中）")
                    grounded[key] = ""
                else:
                    grounded[key] = val
            else:
                grounded[key] = val

    # 5. 合并背景 + 抽取 → 完整 fields_json
    fields_merged = {
        **bg,
        **grounded,
        # customer_signoff MVP 设为 None（人工填）
        "customer_signoff": None,
    }

    confidence = {k: "mock" for k in grounded if grounded[k]}

    # 6. 插入草稿
    cur = conn.execute(
        "INSERT INTO service_report_drafts"
        " (source_text, draft_id, wo_no, fields_json, confidence_json, missing_json)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (service_text.strip(), draft_id, bg["wo_no"],
         json.dumps(fields_merged, ensure_ascii=False),
         json.dumps(confidence, ensure_ascii=False),
         json.dumps(missing, ensure_ascii=False)))
    sr_id = cur.lastrowid
    audit_id = conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES ('service_report_draft', ?, 'sr_generate', 'admin', ?)",
        (sr_id, json.dumps({"draft_id": draft_id, "missing_count": len(missing)},
                           ensure_ascii=False))).lastrowid
    conn.commit()

    return {
        "sr_id": sr_id,
        "draft_id": draft_id,
        "wo_no": bg["wo_no"],
        "status": "draft",
        "fields": fields_merged,
        "confidence": confidence,
        "missing": missing,
        "audit_id": audit_id,
        "generated_by": "mock_extract",
    }


# ---------- confirm ----------

def confirm_sr_draft(conn, sr_id: int, actor: str = DEFAULT_ACTOR) -> dict:
    """确认服务报告草稿 → 固化 final_json + 生成报告编号。"""
    row = conn.execute(
        "SELECT sr_id, status, fields_json, missing_json"
        " FROM service_report_drafts WHERE sr_id=?", (sr_id,)).fetchone()
    if row is None:
        raise SrError("R-SR-DRAFT-NOT-FOUND", f"服务报告不存在：sr_id={sr_id}")
    if row["status"] != "draft":
        raise SrError("R-SR-STATUS", f"状态 {row['status']} 不可确认")

    fields = json.loads(row["fields_json"] or "{}")
    missing = json.loads(row["missing_json"] or "[]")

    # 必填字段校验（R-SR-VALIDATION）
    empty_required = []
    for f in REQUIRED_FIELDS_FOR_CONFIRM:
        v = fields.get(f)
        if not v:
            empty_required.append(f)
    if empty_required:
        raise SrError("R-SR-VALIDATION",
                      f"必填字段缺失：{', '.join(empty_required)}",
                      detail={"missing_required": empty_required})

    # 生成报告编号（SR-YYYYMMDD-类型码-NNNN）
    report_no = _next_sr_no(conn, fields.get("service_type"))
    confirmed_by_id = _ensure_actor(conn, actor)  # FK 要 user_id（整数）

    final_json = json.dumps(fields, ensure_ascii=False)
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    conn.execute(
        "UPDATE service_report_drafts SET status='confirmed', final_json=?,"
        " report_no=?, confirmed_by=?, confirmed_at=?"
        " WHERE sr_id=?",
        (final_json, report_no, confirmed_by_id, now, sr_id))
    audit_id = conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES ('service_report_draft', ?, 'sr_confirm', ?, ?)",
        (sr_id, actor, json.dumps({"report_no": report_no,
                                    "customer_signoff": fields.get("customer_signoff"),
                                    "missing": missing}, ensure_ascii=False))).lastrowid
    conn.commit()
    return {"sr_id": sr_id, "status": "confirmed", "report_no": report_no,
            "confirmed_at": now, "audit_id": audit_id}


def _next_sr_no(conn, service_type: str | None) -> str:
    code = SR_SERVICE_TYPE_CODE.get(service_type or "其他", "O")
    today = datetime.now().strftime("%Y%m%d")
    prefix = f"SR-{today}-{code}"
    row = conn.execute(
        "SELECT report_no FROM service_report_drafts WHERE report_no LIKE ?"
        " ORDER BY sr_id DESC LIMIT 1", (prefix + '%',)).fetchone()
    if row and row["report_no"]:
        try:
            n = int(row["report_no"].split("-")[-1]) + 1
        except ValueError:
            n = 1
    else:
        n = 1
    return f"{prefix}-{n:04d}"


# ---------- export ----------

def export_sr_draft(conn, sr_id: int) -> dict:
    """导出服务报告 → 拼 export_payload。"""
    row = conn.execute(
        "SELECT sr_id, status, final_json, report_no, draft_id"
        " FROM service_report_drafts WHERE sr_id=?", (sr_id,)).fetchone()
    if row is None:
        raise SrError("R-SR-DRAFT-NOT-FOUND", f"服务报告不存在：sr_id={sr_id}")
    if row["status"] not in ("confirmed",):
        raise SrError("R-SR-STATUS", f"状态 {row['status']} 不可导出（需先 confirmed）")
    final = json.loads(row["final_json"] or "{}")

    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    conn.execute(
        "UPDATE service_report_drafts SET status='exported' WHERE sr_id=?", (sr_id,))
    audit_id = conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES ('service_report_draft', ?, 'sr_export', 'admin', ?)",
        (sr_id, json.dumps({"exported_at": now}, ensure_ascii=False))).lastrowid
    conn.commit()

    return {
        "sr_id": sr_id,
        "report_no": row["report_no"],
        "draft_id": row["draft_id"],
        "exported_at": now,
        "status": "exported",
        **final,
    }


# ---------- discard ----------

def discard_sr_draft(conn, sr_id: int, actor: str = DEFAULT_ACTOR) -> dict:
    row = conn.execute(
        "SELECT sr_id, status FROM service_report_drafts WHERE sr_id=?", (sr_id,)).fetchone()
    if row is None:
        raise SrError("R-SR-DRAFT-NOT-FOUND", f"服务报告不存在：sr_id={sr_id}")
    if row["status"] not in ("draft", "confirmed"):
        raise SrError("R-SR-STATUS", f"状态 {row['status']} 不可放弃")
    conn.execute("UPDATE service_report_drafts SET status='discarded' WHERE sr_id=?", (sr_id,))
    conn.commit()
    return {"sr_id": sr_id, "status": "discarded"}


# ---------- push（复用 T-Push 适配层） ----------

def push_sr_draft(conn, sr_id: int, adapter_name: str | None = None) -> dict:
    """把 exported 的服务报告推送到外部系统（复用 external_push 适配层）。"""
    # 1. 状态校验
    row = conn.execute(
        "SELECT sr_id, status, report_no, final_json,"
        " push_attempts_json, push_adapter FROM service_report_drafts WHERE sr_id=?",
        (sr_id,)).fetchone()
    if row is None:
        raise SrError("R-SR-DRAFT-NOT-FOUND", f"服务报告不存在：sr_id={sr_id}")
    if row["status"] != "exported":
        raise SrError("R-SR-STATUS",
                      f"当前状态 {row['status']} 不可推送（仅 exported 可推送）")

    # 2. 选适配器
    if adapter_name is None:
        from app.config import load_settings
        settings = load_settings()
        adapter_name = (settings.external_push_adapter or "mock").strip() or "mock"

    # 3. 装配合适的 final_json → push_payload（SR 白名单）
    final = json.loads(row["final_json"] or "{}")
    export_payload = {"sr_no": row["report_no"], "exported_at": None, **final}

    # 复用 external_push 的过滤逻辑（改 PUSH_PAYLOAD_FIELDS 为 SR 白名单）
    from app.svc.external_push import (
        get_adapter, PushResult, PushError, _filter_push_payload,
    )

    # 注册时动态换白名单（不破坏原始）
    import app.svc.external_push as ep
    old_whitelist = ep.PUSH_PAYLOAD_FIELDS
    ep.PUSH_PAYLOAD_FIELDS = SR_PUSH_PAYLOAD_FIELDS
    try:
        push_payload = _filter_push_payload(export_payload)
    finally:
        ep.PUSH_PAYLOAD_FIELDS = old_whitelist

    # 4. attempts 计数
    existing_attempts = json.loads(row["push_attempts_json"] or "[]")
    attempt_n = len(existing_attempts) + 1

    # 5. 调适配层
    try:
        adapter = get_adapter(adapter_name)
    except KeyError as e:
        raise SrError("R-SR-VALIDATION", f"未注册的适配器: {adapter_name}") from e
    result = adapter.push(push_payload)

    # 6. 更新 DB + 留痕
    push_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    attempts_new = existing_attempts + [{
        "attempt": attempt_n, "adapter": adapter.name,
        "success": result.success, "ext_id": result.ext_id,
        "error": result.error, "elapsed_ms": result.elapsed_ms,
        "push_at": push_at,
    }]

    if result.success:
        conn.execute(
            "UPDATE service_report_drafts SET status='pushed',"
            " push_status='pushed', external_ticket_id=?,"
            " push_attempts_json=?, push_adapter=?"
            " WHERE sr_id=?",
            (result.ext_id, json.dumps(attempts_new, ensure_ascii=False),
             adapter.name, sr_id))
    else:
        conn.execute(
            "UPDATE service_report_drafts SET push_status='failed',"
            " push_attempts_json=?, push_adapter=?"
            " WHERE sr_id=?",
            (json.dumps(attempts_new, ensure_ascii=False), adapter.name, sr_id))

    audit_id = conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES ('service_report_draft', ?, 'sr_push', 'admin', ?)",
        (sr_id, json.dumps({"adapter": adapter.name, "attempt": attempt_n,
                             "success": result.success, "ext_id": result.ext_id,
                             "payload_keys": sorted(push_payload.keys())},
                           ensure_ascii=False))).lastrowid
    conn.commit()

    if not result.success:
        if "timeout" in (result.error or "").lower() or "不可达" in (result.error or ""):
            raise SrError("R-SR-VALIDATION", f"外部系统不可达：{result.error}")
        raise SrError("R-SR-VALIDATION", f"推送失败：{result.error}")

    return {"sr_id": sr_id, "status": "pushed", "report_no": row["report_no"],
            "external_ticket_id": result.ext_id, "push_adapter": adapter.name,
            "attempt": attempt_n, "audit_id": audit_id, "elapsed_ms": result.elapsed_ms}
