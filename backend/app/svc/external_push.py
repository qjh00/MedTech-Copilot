# -*- coding: utf-8 -*-
"""SVC-PUSH 工单出站推送适配层（T-Push-2）。

依赖倒置架构：外部工单系统通过 ExternalTicketAdapter 抽象接口接入，
业务代码只调 push_ticket()，不感知背后是 Mock 还是真实系统。

核心组件：
  ExternalTicketAdapter    抽象接口（ABC，所有适配器必须实现 push()）
  PushResult               返回值数据类
  MockTicketAdapter        Mock 实现：写本地 JSON + 返回假 ext_id + 模拟延迟
  _filter_push_payload()   白名单过滤（硬防 PII：去掉 source_text）
  push_ticket()            SVC 主逻辑：校验→读→过滤→适配层→落库→留痕

配置：settings.external_push_adapter（默认 "mock"）→ 选择适配器
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import json
import os
import random
import time
from datetime import datetime, UTC


# ---------- 适配器接口 & 返回值 ----------

@dataclass
class PushResult:
    """适配器 push() 返回值。"""
    success: bool
    ext_id: str | None = None        # 外部系统返回的工单 ID
    error: str | None = None         # 失败原因（字符串）
    raw: dict = field(default_factory=dict)  # 外部返回原始体
    elapsed_ms: int = 0             # 推送耗时（毫秒）


class ExternalTicketAdapter(ABC):
    """出站推送适配层接口（BR-PUSH-003 依赖倒置）。"""

    @abstractmethod
    def push(self, payload: dict, *, timeout: float = 15.0) -> PushResult:
        """把推送载荷 POST 到外部工单系统。

        Args:
            payload: export_payload 经 _filter_push_payload 处理后的子集
            timeout: HTTP 客户端超时（秒），默认 15s

        Returns:
            PushResult(success, ext_id, error, raw_response, elapsed_ms)
        """
        ...

    @property
    @abstractmethod
    def name(self) -> str:
        """适配器名称（用于日志/配置切换）。"""
        ...


# ---------- Mock 实现 ----------

class MockTicketAdapter(ExternalTicketAdapter):
    """Mock 适配器（BR-PUSH-003 默认实现）：
    - 把 payload 追加写到 data/push_logs/mock_{timestamp}.json
    - 返回 ext_id = f"MOCK-{wo_no}-{timestamp_ms}"
    - 模拟网络延迟 50-200ms（随机性，接近真实感）
    - 不依赖任何真实外部服务，跑通全链路验证
    """

    def __init__(self, log_dir: str | None = None):
        self._log_dir = log_dir  # None 时用绝对路径

    @property
    def name(self) -> str:
        return "mock"

    def push(self, payload: dict, *, timeout: float = 15.0) -> PushResult:
        t0 = time.time()
        # 模拟延迟
        delay_ms = random.randint(50, 200)
        time.sleep(delay_ms / 1000.0)

        # 决定是否模拟失败（10% 概率超时/不可达，跑重试场景）
        # 生产默认全成功，失败场景由单元测试 mock 控制
        simulate_failure = bool(payload.get("_force_fail"))  # 仅测试用
        if simulate_failure:
            elapsed_ms = int((time.time() - t0) * 1000)
            return PushResult(
                success=False,
                error="模拟外部系统不可达（超时）",
                raw={"kind": "timeout_simulated"},
                elapsed_ms=elapsed_ms,
            )

        # 写本地 JSON
        ts = int(time.time() * 1000)
        wo_no = payload.get("wo_no", "UNKNOWN")
        ext_id = f"MOCK-{wo_no}-{ts}"
        log_path = self._resolve_log_path()
        os.makedirs(log_path, exist_ok=True)
        fname = f"mock_{ts}_{wo_no}.json"
        with open(os.path.join(log_path, fname), "w", encoding="utf-8") as f:
            json.dump({"ext_id": ext_id, "payload": payload,
                       "received_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                       "delay_ms": delay_ms}, f, ensure_ascii=False, indent=2)

        elapsed_ms = int((time.time() - t0) * 1000)
        return PushResult(
            success=True,
            ext_id=ext_id,
            error=None,
            raw={"status": "ok", "mock_file": fname},
            elapsed_ms=elapsed_ms,
        )

    def _resolve_log_path(self) -> str:
        if self._log_dir:
            return self._log_dir
        # 默认：项目根 data/push_logs/
        here = os.path.dirname(os.path.abspath(__file__))
        backend = os.path.dirname(here)
        return os.path.join(os.path.dirname(backend), "data", "push_logs")


# ---------- 适配器注册表 ----------

ADAPTER_REGISTRY: dict[str, type[ExternalTicketAdapter]] = {
    "mock": MockTicketAdapter,
}


def get_adapter(name: str) -> ExternalTicketAdapter:
    """按配置名实例化适配器。未注册 → KeyError（由上层 WoError 包装成 R-PUSH-NO-ADAPTER）。"""
    if name not in ADAPTER_REGISTRY:
        raise KeyError(f"未注册的外部推送适配器: {name!r}（已注册: {sorted(ADAPTER_REGISTRY)}）")
    cls = ADAPTER_REGISTRY[name]
    return cls()


# ---------- 载荷过滤 ----------

# BR-PUSH-004：白名单字段——只推结构化字段，不推原始报修文本 source_text
PUSH_PAYLOAD_FIELDS = [
    "wo_no",
    "category",
    "fields",
    "missing",
    "confirmed_by",
    "confirmed_at",
    "exported_at",
]


def _filter_push_payload(export_payload: dict) -> dict:
    """确定性白名单过滤：硬防 PII 流出，source_text 被排除。"""
    out = {}
    for key in PUSH_PAYLOAD_FIELDS:
        if key in export_payload:
            out[key] = export_payload[key]
    return out


# ---------- WoError 共享（与 svc/wo.py 同口径） ----------

class PushError(Exception):
    """推送层错误：由 svc/wo.push_draft 包装成 WoError 上抛给 API 层。"""

    def __init__(self, code: str, message: str, *, detail: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}


# ---------- SVC 主逻辑 ----------

def push_ticket(conn, draft_id: int, *, adapter_name: str = "mock") -> dict:
    """推送工单到外部系统（SVC-WO.push_draft 的实际推送逻辑）。

    Args:
        conn: SQLite 连接（由调用方管理生命周期）
        draft_id: 工单草稿 ID
        adapter_name: 适配器名（默认 "mock"）

    Returns:
        {"draft_id": ..., "push_status": "pushed", "external_ticket_id": ...,
         "push_adapter": ..., "attempt": n, "audit_id": ...,
         "external_response": {...}, "elapsed_ms": n}

    Raises:
        PushError: R-PUSH-STATUS / R-PUSH-NO-ADAPTER / R-PUSH-REJECTED / R-PUSH-UNREACHABLE
    """
    # 1. 取草稿 + 校验状态；非法/超大 ID 按不存在处理，避免 SQLite OverflowError→500。
    if (not isinstance(draft_id, int) or isinstance(draft_id, bool) or
            draft_id < -9223372036854775808 or draft_id > 9223372036854775807):
        raise PushError("R-WO-NOT-FOUND", f"工单草稿不存在：{str(draft_id)[:80]}")
    row = conn.execute(
        "SELECT * FROM workorder_drafts WHERE draft_id = ?", (draft_id,)).fetchone()
    if row is None:
        raise PushError("R-WO-NOT-FOUND", f"工单草稿不存在：{draft_id}")
    status = row["status"] if isinstance(row["status"], str) else row["status"]
    if status != "exported":
        raise PushError("R-PUSH-STATUS",
                        f"当前状态 {status} 不可推送（仅 exported 可推送）",
                        detail={"status": status})

    # 2. 加载适配器
    try:
        adapter = get_adapter(adapter_name)
    except KeyError as e:
        raise PushError("R-PUSH-NO-ADAPTER", str(e)) from e

    # 3. 读 final_json + 组装 export_payload 结构（复用 export_draft 返回的形状）
    #    export_payload 的完整结构见 svc/wo.py export_draft()
    final_json = row["final_json"]
    if final_json is None:
        raise PushError("R-PUSH-NOFINAL", "工单草稿缺 final_json，无法推送",
                        detail={"draft_id": draft_id})
    final = json.loads(final_json) if isinstance(final_json, str) else final_json

    # 拼装 export_payload（与 export_draft 返回结构同口径，确保过滤逻辑一致）
    export_payload = {
        "wo_no": row["wo_no"],
        "draft_id": draft_id,
        "category": final.get("category"),
        "fields": final.get("fields"),
        "missing": final.get("missing"),
        "exported_at": None,  # export_draft 填的是 DB 查询，这里复用 row 即可
    }
    # 过滤载荷
    push_payload = _filter_push_payload(export_payload)

    # 4. 取 attempts 计数（用于留痕）
    existing_attempts = json.loads(row["push_attempts_json"] or "[]")
    attempt_n = len(existing_attempts) + 1

    # 5. 调适配层
    result = adapter.push(push_payload)

    # 6. 更新 DB + 留痕（同一事务）
    push_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    attempts_new = existing_attempts + [{
        "attempt": attempt_n,
        "adapter": adapter.name,
        "success": result.success,
        "ext_id": result.ext_id,
        "error": result.error,
        "elapsed_ms": result.elapsed_ms,
        "push_at": push_at,
    }]

    if result.success:
        # BR-PUSH-007：推送成功 → status=pushed（终态），external_ticket_id 落库
        conn.execute(
            "UPDATE workorder_drafts SET status = 'pushed',"
            " push_status = 'pushed', external_ticket_id = ?,"
            " push_attempts_json = ?, push_adapter = ?"
            " WHERE draft_id = ?",
            (result.ext_id, json.dumps(attempts_new, ensure_ascii=False),
             adapter.name, draft_id))
    else:
        # BR-PUSH-006：推送失败 → 状态不变（仍 exported），可重试
        conn.execute(
            "UPDATE workorder_drafts SET push_status = 'failed',"
            " push_attempts_json = ?, push_adapter = ?"
            " WHERE draft_id = ?",
            (json.dumps(attempts_new, ensure_ascii=False), adapter.name, draft_id))

    # 7. 审计留痕（wo_push_action）
    audit_detail = {
        "adapter": adapter.name,
        "attempt": attempt_n,
        "success": result.success,
        "ext_id": result.ext_id,
        "error": result.error,
        "elapsed_ms": result.elapsed_ms,
        "push_at": push_at,
        "payload_keys": sorted(push_payload.keys()),  # 只记 key，不留完整数据
    }
    audit_cursor = conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES ('workorder_draft', ?, 'wo_push_action', 'admin', ?)",
        (draft_id, json.dumps(audit_detail, ensure_ascii=False)))
    audit_id = audit_cursor.lastrowid
    conn.commit()

    if not result.success:
        # 映射错误码（HTTP 状态由 svc/wo.push_draft 转换）
        if "timeout" in (result.error or "").lower() or "不可达" in (result.error or ""):
            raise PushError("R-PUSH-UNREACHABLE",
                            f"外部工单系统不可达：{result.error}",
                            detail={"elapsed_ms": result.elapsed_ms})
        raise PushError("R-PUSH-REJECTED",
                        f"外部工单系统拒绝推送：{result.error}",
                        detail={"elapsed_ms": result.elapsed_ms})

    return {
        "draft_id": draft_id,
        "status": "pushed",
        "push_status": "pushed",
        "external_ticket_id": result.ext_id,
        "push_adapter": adapter.name,
        "attempt": attempt_n,
        "audit_id": audit_id,
        "elapsed_ms": result.elapsed_ms,
        "external_response": result.raw,
    }
