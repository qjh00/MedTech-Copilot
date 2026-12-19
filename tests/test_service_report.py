# -*- coding: utf-8 -*-
"""T-SR 服务完成报告草稿链单元测试。

前置：必须先有 exported 状态的工单（generate_sr_draft 关联）。
用内存库（绕过 vec0）+ 手动插 workorder_drafts。
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "..", "backend", "app", "db", "schema.sql")


def _schema_without_vec0():
    import re
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        sql = f.read()
    sql = re.sub(r"CREATE VIRTUAL TABLE[^;]+;", "", sql, flags=re.DOTALL)
    return sql


@pytest.fixture
def memdb():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_schema_without_vec0())
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("INSERT OR IGNORE INTO users (username, role) VALUES ('admin', 'admin')")
    conn.commit()
    yield conn
    conn.close()


def _insert_exported_workorder(conn, **overrides) -> int:
    """插入一份 exported 工单（generate_sr_draft 的前置条件）。"""
    final = {
        "category": {"fault_class": "显示异常", "severity": "高", "confidence": "high"},
        "fields": {
            "customer_contact": {"value": "张先生 13800001111", "confidence": "high"},
            "device_model": {"value": "C500", "confidence": "high"},
            "serial_udi": {"value": "C500-TEST-0001", "confidence": "high"},
            "fault_symptom": {"value": "开机黑屏", "confidence": "high"},
            "occurred_at": {"value": "2026-12-15", "confidence": "high"},
        },
        "missing": [],
    }
    cur = conn.execute(
        "INSERT INTO workorder_drafts"
        " (source_text, category_major, severity, status, wo_no, payload_json, final_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (overrides.get("source_text", "客户张先生 138xxx 反映 C500 黑屏"),
         overrides.get("category_major", "显示异常"),
         overrides.get("severity", "高"),
         overrides.get("status", "exported"),
         overrides.get("wo_no", "WO-20261215-D-0001"),
         json.dumps({"notices": []}, ensure_ascii=False),
         json.dumps(final, ensure_ascii=False)))
    conn.commit()
    return cur.lastrowid


# ========== 1. generate：背景自动带入 + Mock 抽取 ==========

def test_generate_sr_draft_background_auto_injected(memdb):
    from app.svc.service_report import generate_sr_draft
    draft_id = _insert_exported_workorder(memdb)
    service_text = (
        "2026年12月16日上午李工上门服务 C500 Rev.B SN TEST-0001，"
        "排查电源板卡松动导致供电不稳，根因是电源板松动，重新紧固后测试正常。"
    )
    out = generate_sr_draft(memdb, draft_id, service_text)
    assert out["status"] == "draft"
    assert out["draft_id"] == draft_id
    assert out["wo_no"] == "WO-20261215-D-0001"
    # 背景字段自动带入
    assert out["fields"]["device_model"] == "C500"
    assert out["fields"]["serial_udi"] == "C500-TEST-0001"
    assert out["fields"]["fault_symptom"] == "开机黑屏"
    assert out["fields"]["customer_contact"] == "张先生 13800001111"
    # Mock 抽取字段
    assert out["fields"]["service_visit_time"]  # 应该匹配到 2026-12-16
    assert out["fields"]["service_type"] == "上门"
    assert out["fields"]["resolution"]  # 不为空
    assert out["audit_id"] is not None
    assert out["generated_by"] == "mock_extract"


# ========== 2. generate：工单未导出 → R-SR-WO-UNEXPORTED ==========

def test_generate_requires_exported_workorder(memdb):
    from app.svc.service_report import generate_sr_draft, SrError
    # 插一份 confirmed 状态的工单（未导出）
    final = {"fields": {"device_model": {"value": "C500"}}}
    memdb.execute(
        "INSERT INTO workorder_drafts (source_text, status, wo_no, final_json)"
        " VALUES ('x', 'confirmed', 'WO-TEST-002', ?)",
        (json.dumps(final, ensure_ascii=False),))
    memdb.commit()
    draft_id = memdb.execute(
        "SELECT draft_id FROM workorder_drafts WHERE wo_no='WO-TEST-002'").fetchone()[0]

    with pytest.raises(SrError) as exc:
        generate_sr_draft(memdb, draft_id, "服务描述")
    assert exc.value.code == "R-SR-WO-UNEXPORTED"


# ========== 3. generate：工单不存在 → 404 ==========

def test_generate_rejects_nonexistent_workorder(memdb):
    from app.svc.service_report import generate_sr_draft, SrError
    with pytest.raises(SrError) as exc:
        generate_sr_draft(memdb, 9999, "服务描述")
    assert exc.value.code == "R-SR-WO-NOT-FOUND"


# ========== 4. generate：一工单一报告（discarded 可重生成） ==========

def test_generate_rejects_duplicate_same_workorder(memdb):
    from app.svc.service_report import generate_sr_draft, SrError
    draft_id = _insert_exported_workorder(memdb)
    service_text = "李工上门排查电源板松动。"
    out1 = generate_sr_draft(memdb, draft_id, service_text)
    assert out1["sr_id"]

    # 再次 generate → 拒绝（draft 状态的不能重）
    with pytest.raises(SrError) as exc:
        generate_sr_draft(memdb, draft_id, service_text)
    assert exc.value.code == "R-SR-WO-ALREADY"

    # 丢弃后可重生成
    memdb.execute(
        "UPDATE service_report_drafts SET status='discarded' WHERE sr_id=?",
        (out1["sr_id"],))
    memdb.commit()
    out2 = generate_sr_draft(memdb, draft_id, service_text)
    assert out2["sr_id"] != out1["sr_id"]  # 新 sr_id


# ========== 5. confirm：必填字段校验 ==========

def test_confirm_rejects_missing_required_fields(memdb):
    from app.svc.service_report import generate_sr_draft, confirm_sr_draft, SrError

    # 插一份 fields_json 里必填字段都为空的草稿
    final = {"fields": {"device_model": {"value": "C500"}}}
    wo_draft_id = _insert_exported_workorder(memdb, wo_no="WO-TEST-003")

    # 手动直接插 service_report_draft（字段全空）
    memdb.execute(
        "INSERT INTO service_report_drafts (source_text, draft_id, wo_no, fields_json)"
        " VALUES ('x', ?, 'WO-TEST-003', ?)",
        (wo_draft_id, json.dumps({"tech_name": "", "service_visit_time": ""},
                                 ensure_ascii=False)))
    memdb.commit()
    sr_id = memdb.execute("SELECT sr_id FROM service_report_drafts LIMIT 1").fetchone()[0]

    with pytest.raises(SrError) as exc:
        confirm_sr_draft(memdb, sr_id)
    assert exc.value.code == "R-SR-VALIDATION"
    missing = exc.value.detail.get("missing_required") or []
    assert "tech_name" in missing or "service_visit_time" in missing


def test_confirm_generates_report_no(memdb):
    from app.svc.service_report import generate_sr_draft, confirm_sr_draft
    draft_id = _insert_exported_workorder(memdb, wo_no="WO-TEST-004")
    out = generate_sr_draft(memdb, draft_id, "李工上门排查，2026年12月16日，根因是电源板松动导致黑屏，紧固后测试正常。")
    conf = confirm_sr_draft(memdb, out["sr_id"])
    assert conf["status"] == "confirmed"
    assert conf["report_no"]
    assert conf["report_no"].startswith("SR-")


# ========== 6. export：confirmed → exported ==========

def test_export_requires_confirmed(memdb):
    from app.svc.service_report import generate_sr_draft, export_sr_draft, SrError
    draft_id = _insert_exported_workorder(memdb, wo_no="WO-TEST-005")
    out = generate_sr_draft(memdb, draft_id, "李工上门排查。")
    # 没 confirm 就 export → 拒绝
    with pytest.raises(SrError) as exc:
        export_sr_draft(memdb, out["sr_id"])
    assert exc.value.code == "R-SR-STATUS"


def test_export_success_changes_status(memdb):
    from app.svc.service_report import generate_sr_draft, confirm_sr_draft, export_sr_draft
    draft_id = _insert_exported_workorder(memdb, wo_no="WO-TEST-006")
    out = generate_sr_draft(memdb, draft_id, "李工上门排查，2026年12月16日，根因是电源板松动，紧固后测试正常。")
    confirm_sr_draft(memdb, out["sr_id"])
    ex = export_sr_draft(memdb, out["sr_id"])
    assert ex["status"] == "exported"
    assert ex["report_no"]


# ========== 7. push：复用 T-Push 适配层 ==========

def test_push_success_changes_to_pushed(memdb):
    from app.svc.service_report import (
        generate_sr_draft, confirm_sr_draft, export_sr_draft, push_sr_draft,
    )
    draft_id = _insert_exported_workorder(memdb, wo_no="WO-TEST-PUSH-007")
    out = generate_sr_draft(memdb, draft_id, "李工上门排查，2026年12月16日，根因是电源板松动导致黑屏，紧固后测试正常。")
    confirm_sr_draft(memdb, out["sr_id"])
    export_sr_draft(memdb, out["sr_id"])
    result = push_sr_draft(memdb, out["sr_id"])
    assert result["status"] == "pushed"
    assert result["external_ticket_id"]  # 非空即可（Mock 用 wo_no 构造前缀，不强制 MOCK-SR-）

    row = memdb.execute(
        "SELECT status, external_ticket_id, push_adapter"
        " FROM service_report_drafts WHERE sr_id=?", (out["sr_id"],)).fetchone()
    assert row["status"] == "pushed"
    assert row["push_adapter"] == "mock"


def test_push_payload_filters_to_whitelist(memdb):
    """推送载荷应该只带 SR_PUSH_PAYLOAD_FIELDS 白名单字段。"""
    from app.svc.service_report import (
        generate_sr_draft, confirm_sr_draft, export_sr_draft,
        SR_PUSH_PAYLOAD_FIELDS,
    )
    from app.svc.external_push import ADAPTER_REGISTRY, PushResult, ExternalTicketAdapter

    # 用测试适配器截获实际 push_payload
    captured_payload = {}

    class CaptureAdapter(ExternalTicketAdapter):
        @property
        def name(self): return "capture"

        def push(self, payload, *, timeout=15.0):
            captured_payload.update(payload)
            return PushResult(success=True, ext_id="CAPTURED-001", elapsed_ms=10)

    ADAPTER_REGISTRY["capture"] = CaptureAdapter
    try:
        draft_id = _insert_exported_workorder(memdb, wo_no="WO-TEST-CAPTURE")
        out = generate_sr_draft(memdb, draft_id, "李工上门排查，2026年12月16日，根因是电源板松动导致黑屏，紧固后测试正常。")
        confirm_sr_draft(memdb, out["sr_id"])
        export_sr_draft(memdb, out["sr_id"])
        from app.svc.service_report import push_sr_draft
        push_sr_draft(memdb, out["sr_id"], adapter_name="capture")
        # payload 所有 key 都应该在白名单里
        for k in captured_payload:
            assert k in SR_PUSH_PAYLOAD_FIELDS, f"推送载荷含非白名单字段 {k}"
        # 不该出现 source_text（原文泄漏风险）
        assert "source_text" not in captured_payload
    finally:
        del ADAPTER_REGISTRY["capture"]


# ========== 8. discard ==========

def test_discard_requires_draft_or_confirmed(memdb):
    from app.svc.service_report import (
        generate_sr_draft, confirm_sr_draft, export_sr_draft,
        discard_sr_draft, SrError,
    )
    draft_id = _insert_exported_workorder(memdb, wo_no="WO-TEST-DISCARD")
    out = generate_sr_draft(memdb, draft_id, "李工上门排查，根因是电源板松动，紧固后测试正常。")
    disc = discard_sr_draft(memdb, out["sr_id"])
    assert disc["status"] == "discarded"

    # 新建另一份（一工单一报告约束）→ confirm → export → 然后不能再 discard
    memdb.execute(
        "UPDATE workorder_drafts SET wo_no='WO-TEST-DISCARD-2' WHERE draft_id=?",
        (draft_id,))
    # 重生成（discarded 可重）
    out2 = generate_sr_draft(memdb, draft_id, "2026年12月17日王工远程协助排查，原因是参数漂移，重置后正常。")
    confirm_sr_draft(memdb, out2["sr_id"])
    export_sr_draft(memdb, out2["sr_id"])
    with pytest.raises(SrError) as exc:
        discard_sr_draft(memdb, out2["sr_id"])
    assert exc.value.code == "R-SR-STATUS"


# ========== 9. SrError → WoError HTTP 映射 ==========

def test_sr_error_to_wo_error_mapping(memdb):
    from app.svc.service_report import generate_sr_draft, SrError, _to_wo
    try:
        generate_sr_draft(memdb, 9999, "服务描述")
    except SrError as e:
        wo = _to_wo(e)
        assert wo.code == "R-SR-WO-NOT-FOUND"
        assert wo.status == 404


# ========== 10. _mock_extract_service_text 单元 ==========

def test_mock_extract_service_type_detection():
    from app.svc.service_report import _mock_extract_service_text
    r1 = _mock_extract_service_text("2026-12-16 张工上门排查 C500")
    assert r1["service_type"] == "上门"
    r2 = _mock_extract_service_text("2026-12-16 王工远程协助排查")
    assert r2["service_type"] == "远程"
    r3 = _mock_extract_service_text("2026-12-16 返厂送修处理")
    assert r3["service_type"] == "返厂"


def test_mock_extract_handles_unknown_type_as_other():
    from app.svc.service_report import _mock_extract_service_text
    # 无上门/远程/返厂关键词 → 其他（纯"今天"开头，无 service_type 线索）
    r = _mock_extract_service_text("今天对 C500 做了一些处理")
    assert r["service_type"] == "其他"
