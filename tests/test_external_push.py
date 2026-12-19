# -*- coding: utf-8 -*-
"""T-Push 出站推送单元测试（external_push.py + wo.push_draft）。

覆盖：
  1. Mock 适配器行为（写 JSON / 返回 ext_id / 模拟延迟）
  2. 载荷过滤白名单（硬防 source_text PII 流出）
  3. push_ticket 成功路径：状态 exported→pushed、ext_id 落库、审计留痕
  4. 状态校验：非 exported 拒绝（draft/confirmed/discarded/pushed）
  5. 适配器未注册 → R-PUSH-NO-ADAPTER
  6. 推送失败 → 状态不变 exported、可重试
  7. 多次重试计数递增 + attempts 留痕
  8. WoError 映射：PushError→WoError+HTTP 状态

沙箱有 sqlite_vec，需确保 db.connect 可用（app.db 会 import sqlite_vec）；
内存库走 sqlite3 直连，绕过 sqlite_vec 加载。
"""
import json
import os
import sqlite3
import tempfile

import pytest

# 直接用 sqlite3 内存库，绕过 app.db 里的 sqlite_vec 加载
SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "..", "backend", "app", "db", "schema.sql")


def _schema_without_vec0():
    """剥掉 schema.sql 里 CREATE VIRTUAL TABLE ... USING vec0 那些行（内存库不支持）。"""
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        sql = f.read()
    # vec0 相关的 VIRTUAL TABLE + chunk_vectors 的 CREATE VIRTUAL TABLE + 注释
    # 用段级正则剥掉：以 CREATE VIRTUAL TABLE 开头到 ; 结尾的段
    import re
    sql = re.sub(r"CREATE VIRTUAL TABLE[^;]+;", "", sql, flags=re.DOTALL)
    # 也剥掉 -- vec0 向量扩展模块 ... 注释段（如果有的话）
    return sql


@pytest.fixture
def memdb():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_schema_without_vec0())
    conn.execute("PRAGMA foreign_keys = ON")
    # MVP 单角色：确保 admin 存在（svc/wo 的 DEFAULT_ACTOR）
    conn.execute("INSERT OR IGNORE INTO users (username, role) VALUES ('admin', 'admin')")
    conn.commit()
    yield conn
    conn.close()


def _insert_exported_draft(conn, **overrides) -> int:
    """插入一份 exported 状态的工单草稿（final_json 已固化）。"""
    final = {
        "category": {"fault_class": "显示异常", "severity": "高",
                     "confidence": "high", "candidates": []},
        "fields": {
            "customer_contact": {"value": "张先生 138xxx", "confidence": "high", "note": ""},
            "device_model": {"value": "C500", "confidence": "high", "note": ""},
            "serial_udi": {"value": "TEST-4-0001", "confidence": "high", "note": ""},
            "fault_symptom": {"value": "开机黑屏无显示", "confidence": "high", "note": ""},
            "occurred_at": {"value": "2026-12-15", "confidence": "high", "note": ""},
        },
        "missing": [],
        "notices": [],
    }
    fields = {
        "category_major": overrides.get("category_major", "显示异常"),
        "severity": overrides.get("severity", "高"),
        "status": overrides.get("status", "exported"),
        "wo_no": overrides.get("wo_no", "WO-20261217-D-0001"),
        "payload_json": json.dumps({"notices": ["测试"]}, ensure_ascii=False),
        "final_json": json.dumps(final, ensure_ascii=False),
        "source_text": "客户张先生 138xxx 反映 C500 TEST-4-0001 昨天开机黑屏",
    }
    cur = conn.execute(
        "INSERT INTO workorder_drafts"
        " (source_text, category_major, severity, status, wo_no, payload_json, final_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (fields["source_text"], fields["category_major"], fields["severity"],
         fields["status"], fields["wo_no"], fields["payload_json"], fields["final_json"]))
    conn.commit()
    return cur.lastrowid


# ========== 1. Mock 适配器基本行为 ==========

def test_mock_adapter_success_writes_file(memdb):
    from app.svc.external_push import MockTicketAdapter, _filter_push_payload
    draft_id = _insert_exported_draft(memdb)
    row = memdb.execute("SELECT wo_no, final_json FROM workorder_drafts WHERE draft_id=?",
                        (draft_id,)).fetchone()
    push_payload = _filter_push_payload({
        "wo_no": row["wo_no"],
        "draft_id": draft_id,
        "source_text": "敏感原始文本",
        "category": json.loads(row["final_json"])["category"],
    })
    # 用临时目录避免污染 data/push_logs/
    tmpdir = tempfile.mkdtemp()
    adapter = MockTicketAdapter(log_dir=tmpdir)
    result = adapter.push(push_payload)
    assert result.success is True
    assert result.ext_id is not None and result.ext_id.startswith("MOCK-WO-20261217-D-0001-")
    assert result.elapsed_ms >= 50  # 模拟延迟 ≥ 50ms
    assert result.error is None
    # JSON 文件确实写了
    assert os.listdir(tmpdir), "Mock 适配器没写 JSON 文件"


def test_mock_adapter_simulates_failure_via_flag(memdb):
    from app.svc.external_push import MockTicketAdapter
    tmpdir = tempfile.mkdtemp()
    adapter = MockTicketAdapter(log_dir=tmpdir)
    result = adapter.push({"wo_no": "WO-TEST", "_force_fail": True})
    assert result.success is False
    assert result.error and "不可达" in result.error
    assert result.elapsed_ms > 0


# ========== 2. 载荷过滤（硬防 PII） ==========

def test_filter_payload_excludes_source_text():
    from app.svc.external_push import _filter_push_payload, PUSH_PAYLOAD_FIELDS
    full = {
        "wo_no": "WO-TEST",
        "draft_id": 1,
        "source_text": "客户说张三要杀李四 危险内容",
        "category": {"fault_class": "显示异常"},
        "fields": {"device_model": {"value": "C500"}},
        "unrelated": "should_go",
    }
    filtered = _filter_push_payload(full)
    # source_text 必须被排除（硬安全边界）
    assert "source_text" not in filtered, "source_text 未被过滤！"
    # 白名单内的保留
    assert "wo_no" in filtered
    assert "category" in filtered
    assert "fields" in filtered
    # 白名单外的排除
    assert "unrelated" not in filtered
    assert "draft_id" not in filtered


def test_push_payload_whitelist_is_closed():
    """PUSH_PAYLOAD_FIELDS 是封闭白名单，后续加字段需主动加。"""
    from app.svc.external_push import PUSH_PAYLOAD_FIELDS
    # source_text 和原始 draft_id 不在白名单里（PII 控制）
    assert "source_text" not in PUSH_PAYLOAD_FIELDS
    assert "draft_id" not in PUSH_PAYLOAD_FIELDS


# ========== 3. push_ticket 成功路径 ==========

def test_push_ticket_success_changes_status_and_records_audit(memdb):
    from app.svc.external_push import push_ticket
    draft_id = _insert_exported_draft(memdb)
    result = push_ticket(memdb, draft_id, adapter_name="mock")

    assert result["status"] == "pushed"
    assert result["push_status"] == "pushed"
    assert result["external_ticket_id"] is not None
    assert result["external_ticket_id"].startswith("MOCK-WO-20261217-D-0001-")
    assert result["push_adapter"] == "mock"
    assert result["attempt"] == 1
    assert result["audit_id"] is not None
    assert "elapsed_ms" in result and result["elapsed_ms"] >= 0

    # DB 状态确认
    row = memdb.execute("SELECT status, push_status, external_ticket_id, push_adapter"
                        " FROM workorder_drafts WHERE draft_id=?",
                        (draft_id,)).fetchone()
    assert row["status"] == "pushed"
    assert row["push_status"] == "pushed"
    assert row["external_ticket_id"] == result["external_ticket_id"]

    # 审计留痕确认
    audit_row = memdb.execute(
        "SELECT action, detail_json FROM audit_logs WHERE entity_type='workorder_draft'"
        " AND entity_id=? AND action='wo_push_action'"
        " ORDER BY audit_id DESC LIMIT 1",
        (draft_id,)).fetchone()
    assert audit_row is not None, "审计日志未记录 wo_push_action"
    detail = json.loads(audit_row["detail_json"])
    assert detail["adapter"] == "mock"
    assert detail["success"] is True
    assert detail["attempt"] == 1
    # 载荷只记 key，不留完整数据（安全考虑）
    assert detail.get("payload_keys")


# ========== 4. 状态校验：非 exported 拒绝 ==========

@pytest.mark.parametrize("status", ["draft", "confirmed", "discarded", "pushed"])
def test_push_rejects_non_exported_status(memdb, status):
    from app.svc.external_push import push_ticket, PushError
    draft_id = _insert_exported_draft(memdb, status=status)
    with pytest.raises(PushError) as exc:
        push_ticket(memdb, draft_id, adapter_name="mock")
    assert exc.value.code == "R-PUSH-STATUS"
    # PushError 本身无 status 属性（HTTP 映射由 wo.push_draft 层完成）
    # 状态不变
    row = memdb.execute("SELECT status FROM workorder_drafts WHERE draft_id=?",
                        (draft_id,)).fetchone()
    assert row["status"] == status


def test_push_ticket_huge_id_is_not_found_not_500(memdb):
    from app.svc.external_push import push_ticket, PushError
    with pytest.raises(PushError) as exc:
        push_ticket(memdb, 10 ** 100, adapter_name="mock")
    assert exc.value.code == "R-WO-NOT-FOUND"


def test_push_rejects_already_pushed(memdb):
    """已 pushed 的终态不可再推送。"""
    from app.svc.external_push import push_ticket, PushError
    draft_id = _insert_exported_draft(memdb, status="pushed")
    with pytest.raises(PushError) as exc:
        push_ticket(memdb, draft_id, adapter_name="mock")
    assert exc.value.code == "R-PUSH-STATUS"


# ========== 5. 适配器未注册 ==========

def test_push_unknown_adapter_raises_noadapter(memdb):
    from app.svc.external_push import push_ticket, PushError
    draft_id = _insert_exported_draft(memdb)
    with pytest.raises(PushError) as exc:
        push_ticket(memdb, draft_id, adapter_name="service_now_real")
    assert exc.value.code == "R-PUSH-NO-ADAPTER"
    assert "service_now_real" in exc.value.message


# ========== 6. 推送失败：状态不变，可重试 ==========

def test_push_failure_keeps_exported_and_records_attempts(memdb):
    from app.svc.external_push import push_ticket, PushResult, PushError, ExternalTicketAdapter
    # 注册一个"每次都失败"的测试适配器
    import app.svc.external_push as ep

    class AlwaysFailAdapter(ExternalTicketAdapter):
        @property
        def name(self):
            return "always_fail"

        def push(self, payload, *, timeout=15.0):
            return PushResult(success=False, error="模拟外部工单系统不可达（网络超时）",
                              raw={"kind": "timeout"}, elapsed_ms=50)

    ep.ADAPTER_REGISTRY["always_fail"] = AlwaysFailAdapter
    try:
        draft_id = _insert_exported_draft(memdb)

        # 第一次推送失败
        with pytest.raises(PushError) as exc:
            push_ticket(memdb, draft_id, adapter_name="always_fail")
        assert exc.value.code == "R-PUSH-UNREACHABLE"

        row = memdb.execute("SELECT status, push_status, push_attempts_json"
                            " FROM workorder_drafts WHERE draft_id=?",
                            (draft_id,)).fetchone()
        assert row["status"] == "exported"   # 状态不变
        assert row["push_status"] == "failed"
        attempts = json.loads(row["push_attempts_json"])
        assert len(attempts) == 1
        assert attempts[0]["success"] is False
        assert attempts[0]["attempt"] == 1

        # 第二次重试（还是失败）
        with pytest.raises(PushError):
            push_ticket(memdb, draft_id, adapter_name="always_fail")
        row2 = memdb.execute("SELECT push_attempts_json"
                             " FROM workorder_drafts WHERE draft_id=?",
                             (draft_id,)).fetchone()
        attempts2 = json.loads(row2["push_attempts_json"])
        assert len(attempts2) == 2
        assert attempts2[-1]["attempt"] == 2
    finally:
        del ep.ADAPTER_REGISTRY["always_fail"]


# ========== 7. WoError 映射（svc/wo.push_draft 层） ==========

def test_wo_push_draft_maps_push_error_to_wo_error(memdb):
    """wo.push_draft 把 PushError 转为 WoError（HTTP 状态正确）。"""
    from app.svc import wo as wo_svc
    from app.svc.external_push import PushError

    # 先测试 non-exported → WoError with 409
    draft_id = _insert_exported_draft(memdb, status="draft")
    try:
        wo_svc.push_draft(memdb, draft_id, adapter_name="mock")
        assert False, "应该抛 WoError"
    except wo_svc.WoError as e:
        assert e.code == "R-PUSH-STATUS"
        assert e.status == 409

    # unknown adapter → WoError with 503
    draft_id2 = _insert_exported_draft(memdb, wo_no="WO-TEST-NO-2")
    try:
        wo_svc.push_draft(memdb, draft_id2, adapter_name="does_not_exist")
        assert False, "应该抛 WoError"
    except wo_svc.WoError as e:
        assert e.code == "R-PUSH-NO-ADAPTER"
        assert e.status == 503

    # 超大/不存在 ID → 404，不能落入通用500。
    with pytest.raises(wo_svc.WoError) as ei:
        wo_svc.push_draft(memdb, 10 ** 100, adapter_name="mock")
    assert ei.value.code == "R-WO-NOT-FOUND"
    assert ei.value.status == 404


# ========== 8. 成功后审计日志细节 ==========

def test_push_audit_log_contains_payload_keys_not_values(memdb):
    """审计日志只记 payload keys，不推原始文本/详细字段（安全）。"""
    from app.svc.external_push import push_ticket
    draft_id = _insert_exported_draft(memdb)
    push_ticket(memdb, draft_id, adapter_name="mock")
    row = memdb.execute(
        "SELECT detail_json FROM audit_logs WHERE entity_type='workorder_draft'"
        " AND entity_id=? AND action='wo_push_action'",
        (draft_id,)).fetchone()
    detail = json.loads(row["detail_json"])
    # 只应是顶层 key，不应含 final_json 里的完整 fields
    assert "payload_keys" in detail
    assert "wo_no" in detail["payload_keys"]
    assert "source_text" not in detail["payload_keys"]
    # 不应有完整 fields 值
    assert "张先生" not in row["detail_json"]


# ========== 9. 适配器切换零业务代码改动 ==========

def test_adapter_swap_requires_no_business_code_change(memdb):
    """接新适配器只需注册到 ADAPTER_REGISTRY + 改配置，业务代码零改动。"""
    from app.svc.external_push import PushResult, ExternalTicketAdapter, push_ticket
    import app.svc.external_push as ep

    class NewCoolAdapter(ExternalTicketAdapter):
        @property
        def name(self):
            return "cool_vendor"

        def push(self, payload, *, timeout=15.0):
            return PushResult(success=True,
                              ext_id=f"COOL-{payload.get('wo_no')}",
                              elapsed_ms=10)

    # 注册（真实系统接 SDK 后只需加这一行）
    ep.ADAPTER_REGISTRY["cool_vendor"] = NewCoolAdapter

    draft_id = _insert_exported_draft(memdb, wo_no="WO-TEST-COOL-001")
    result = push_ticket(memdb, draft_id, adapter_name="cool_vendor")
    assert result["status"] == "pushed"
    assert result["external_ticket_id"].startswith("COOL-WO-TEST-COOL-001")
    assert result["push_adapter"] == "cool_vendor"
    # 业务代码里的 push_ticket 函数一行没改，就切换了
    del ep.ADAPTER_REGISTRY["cool_vendor"]
