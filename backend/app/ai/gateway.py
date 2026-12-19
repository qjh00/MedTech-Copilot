# -*- coding: utf-8 -*-
r"""AI-GATEWAY 模型网关（T-20）。

统一模型调用出口：所有大模型请求只走这里，内聚厂商差异（参数/消息格式）。
对接模型接入网关（OpenAI 兼容接口，D15 裁定）：默认地址
https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1，模型 qwen3.8-flash，
均可用环境变量覆盖（DASHSCOPE_BASE_URL / LLM_MODEL_NAME）。

API KEY 使用规则（权威细则见 docs/deployment.md）：
- 唯一权威来源 = 主机用户级环境变量 DASHSCOPE_API_KEY（Windows 注册表 HKCU:\Environment）；
- 进程环境可能继承失效旧密钥副本（401 auth 前科：T-30/T-52），启动服务/跑真实冒烟
  必须先经 backend/scripts/serve.ps1 同步用户级值，禁止手工往会话里粘贴密钥；
- 换 KEY 只改主机用户级环境变量 + 重启服务，不改任何代码/文档。

职责（对应 NFR-001/003、FR-C-004）：
- 超时 30s / 重试（限流、网络类可重试；认证、参数错误不重试）/ 失败分型
  （timeout/rate_limit/auth/invalid_request/server/network/invalid_response）
  → 结构化错误 GatewayError 上抛给 SVC-CHAT 走拒答/降级（05 §12）；
- 每次调用落 run_logs 运行记录（模型实际版本、调用参数、token 用量、延迟、缓存命中）；
- 成本策略（D15，负责人指令）：
  * Batch 批量模式（use_batch=True）：打到 Batch 端点（官方 5 折，排队同步返回），
    用于评估跑分等可延迟批量场景；
  * 上下文缓存（Context Cache）：系统提示等稳定前缀放消息最前，重复请求自动命中
    隐式缓存（缓存 token 按折扣计费），命中量从 usage.cached_tokens 解析留痕。

安全边界（NFR-006）：API 密钥只经环境变量 DASHSCOPE_API_KEY 注入，
不落源码/日志/运行记录；错误信息与记录统一脱敏。
"""
import json
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from app import db as db_module
from app.config import PROJECT_ROOT, _load_dotenv

ENV_API_KEY = "DASHSCOPE_API_KEY"
ENV_BASE_URL = "DASHSCOPE_BASE_URL"
ENV_BATCH_BASE_URL = "DASHSCOPE_BATCH_BASE_URL"
ENV_MODEL = "LLM_MODEL_NAME"

# 实时端点默认值 = 负责人提供（D15）；Batch 端点 = 官方帮助中心口径（2026-12 查证）
DEFAULT_BASE_URL = "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
DEFAULT_BATCH_BASE_URL = "https://batch.dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "qwen3.8-flash"

DEFAULT_TIMEOUT_S = 30.0            # 实时调用超时（D10：以 M1 实测调整）
DEFAULT_BATCH_TIMEOUT_S = 3600.0    # Batch Chat 官方默认等待 1 小时
DEFAULT_MAX_RETRIES = 2             # 可重试错误最多再试 2 次
DEFAULT_RETRY_BACKOFF_S = 0.5       # 退避基数（指数退避：0.5s、1s）

# 生成参数白名单（只允许这些键，防止任意参数注入请求体）
ALLOWED_PARAMS = ("temperature", "max_tokens", "top_p", "stop")
# enable_thinking：qwen3.8-flash 为思考型模型（响应含 reasoning_content），
# 实测（2026-12-09，token-plan 端点）关思考 1.64s vs 开思考 4.12s，故默认关闭（可按需开启）
REQUEST_PARAMS = ("temperature", "max_tokens", "top_p", "stop", "enable_thinking")
ALLOWED_ROLES = ("system", "user", "assistant")

MASK = "***"


class GatewayError(Exception):
    """结构化模型调用错误。

    kind：错误分型（timeout/rate_limit/auth/invalid_request/server/
          network/invalid_response/config），供上层决定拒绝/降级/排队；
    retryable：是否属于可重试错误（限流/网络/超时/服务端错误）；
    status_code：HTTP 状态码（非 HTTP 错误为 None）。
    """

    def __init__(self, kind: str, message: str, *, retryable: bool = False,
                 status_code: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable
        self.status_code = status_code


@dataclass
class GatewayResult:
    """一次模型调用的结果与证据。"""

    text: str                       # 模型输出文本
    model: str                      # 厂商实际返回的模型版本（D15：落实际版本供追溯）
    requested_model: str            # 请求的模型名（通用名，浮动）
    finish_reason: str | None       # 结束原因（stop/length 等）
    usage: dict                     # token 用量（prompt/completion/total）
    cached_tokens: int | None       # 上下文缓存命中 token 数（折扣计费依据）
    latency_ms: int                 # 本次 HTTP 调用耗时（毫秒）
    request_id: str | None          # 厂商请求 ID（排查用）
    attempts: int                   # 实际尝试次数（含重试）
    batch: bool                     # 是否走 Batch 批量通道
    run_id: int | None = None       # 运行记录 ID（run_logs 主键）


@dataclass
class _RunLogCtx:
    """运行记录补充上下文（由上层编排链传入，可选）。"""

    trace_id: str | None = None
    user_id: int | None = None
    prompt_id: str | None = None
    prompt_version: str | None = None
    prompt_sha256: str | None = None
    kb_state: str | None = None
    extra: dict = field(default_factory=dict)


def _merged_env(env: dict | None) -> dict:
    """环境变量解析：显式 env 参数 > 环境变量 > .env 文件 > 默认值（与 config 同口径）。"""
    merged = dict(_load_dotenv(PROJECT_ROOT))
    import os
    merged.update(os.environ if env is None else env)
    return merged


class Gateway:
    """模型网关。一个实例对应一个模型配置；换厂商/换模型只改配置不改业务代码（P4）。"""

    def __init__(self, *, db_path=None, env: dict | None = None,
                 timeout: float = DEFAULT_TIMEOUT_S,
                 batch_timeout: float = DEFAULT_BATCH_TIMEOUT_S,
                 max_retries: int = DEFAULT_MAX_RETRIES,
                 retry_backoff: float = DEFAULT_RETRY_BACKOFF_S,
                 require_api_key: bool = True):
        merged = _merged_env(env)
        self._api_key = (merged.get(ENV_API_KEY) or "").strip()
        self._base_url = (merged.get(ENV_BASE_URL) or DEFAULT_BASE_URL).rstrip("/")
        self._batch_base_url = (merged.get(ENV_BATCH_BASE_URL)
                                or DEFAULT_BATCH_BASE_URL).rstrip("/")
        self._model = (merged.get(ENV_MODEL) or DEFAULT_MODEL).strip()
        self._timeout = float(timeout)
        self._batch_timeout = float(batch_timeout)
        self._max_retries = int(max_retries)
        self._retry_backoff = float(retry_backoff)
        # P0/D22：LoRA 等免鉴权端点传 False，空 key 不抛 config 错、不发 Authorization 头。
        self._require_api_key = bool(require_api_key)

        if db_path is None:
            from app.config import load_settings
            db_path = load_settings().db_path
        self._db_path = db_path

    # ---------- 对外主入口 ----------

    def chat(self, messages: list, *, temperature: float = 0.0,
             max_tokens: int = 512, top_p: float | None = None,
             stop=None, enable_thinking: bool = False,
             use_batch: bool = False, timeout: float | None = None,
             run_ctx: _RunLogCtx | None = None) -> GatewayResult:
        """发起一次对话补全（chat completion）调用。

        - temperature=0：确定性口径（T-23 复现演练依据）；
        - enable_thinking=False：默认关思考（qwen3.8-flash 思考型，关思考更快更省）；
        - use_batch=True：走 Batch 批量通道（5 折，可延迟场景用，实时问答不走）；
        - 无论成功失败都落 run_logs（FR-C-004）。
        """
        self._validate_messages(messages)
        req_params, log_params = self._build_params(
            temperature, max_tokens, top_p, stop, enable_thinking, use_batch,
            supports_thinking=self._supports_thinking())

        if self._require_api_key and not self._api_key:
            err = GatewayError("config", "DASHSCOPE_API_KEY 未配置（密钥只经环境变量注入）",
                               retryable=False)
            self._record_run(log_params, None, {"error": err.kind}, None,
                             run_ctx or _RunLogCtx(), model_name=self._model)
            raise err

        url = (self._batch_base_url if use_batch else self._base_url) + "/chat/completions"
        body = {"model": self._model, "messages": messages}
        body.update(req_params)   # 只带厂商认得的参数（use_batch 等记账字段不进请求体）
        call_timeout = float(timeout) if timeout is not None else (
            self._batch_timeout if use_batch else self._timeout)

        attempt = 0
        t0 = time.time()
        while True:
            attempt += 1
            try:
                raw = self._post_json(url, body, call_timeout)
                break
            except GatewayError as e:
                # 安全边界：错误信息统一脱敏后再上抛/记录（防厂商回显夹带密钥）
                e.args = (_redact(str(e), self._api_key),)
                can_retry = e.retryable and attempt <= self._max_retries
                if not can_retry:
                    latency_ms = int((time.time() - t0) * 1000)
                    self._record_run(log_params, None,
                                     {"error": e.kind, "attempts": attempt}, latency_ms,
                                     run_ctx or _RunLogCtx(), model_name=self._model)
                    raise
                time.sleep(self._retry_backoff * (2 ** (attempt - 1)))

        latency_ms = int((time.time() - t0) * 1000)
        return self._parse_and_record(raw, log_params, latency_ms, attempt, use_batch,
                                      run_ctx or _RunLogCtx())

    # ---------- 参数与消息校验（本地确定性校验，不打网络） ----------

    def _validate_messages(self, messages):
        if not isinstance(messages, list) or not messages:
            raise ValueError("messages 必须是非空列表")
        for m in messages:
            if not isinstance(m, dict) or m.get("role") not in ALLOWED_ROLES:
                raise ValueError(f"消息格式非法：role 必须是 {ALLOWED_ROLES} 之一")
            if not isinstance(m.get("content"), str):
                raise ValueError("消息格式非法：content 必须是字符串")

    def _build_params(self, temperature, max_tokens, top_p, stop,
                      enable_thinking, use_batch, *, supports_thinking: bool = True) -> tuple:
        """返回 (请求参数, 记录参数)：请求参数只含厂商认识的键（REQUEST_PARAMS 白名单），
        记录参数另含 use_batch 等记账字段（只落 run_logs，不进请求体）。

        supports_thinking=False 时（如 LoRA Qwen2.5），请求体不携带 enable_thinking 键，
        否则 Qwen2.5 端点会 400 invalid_request。"""
        if not (0.0 <= float(temperature) <= 2.0):
            raise ValueError("temperature 取值范围 [0, 2]")
        if int(max_tokens) < 1:
            raise ValueError("max_tokens 必须 >= 1")
        req = {"temperature": float(temperature), "max_tokens": int(max_tokens)}
        if supports_thinking:
            req["enable_thinking"] = bool(enable_thinking)
        if top_p is not None:
            if not (0.0 < float(top_p) <= 1.0):
                raise ValueError("top_p 取值范围 (0, 1]")
            req["top_p"] = float(top_p)
        if stop is not None:
            req["stop"] = stop
        log = dict(req)
        log["use_batch"] = bool(use_batch)
        return req, log

    def _supports_thinking(self) -> bool:
        """仅 qwen3 系列模型识别 enable_thinking 参数；其他（含 Qwen2.5 LoRA）不发送。"""
        return "qwen3" in self._model.lower()

    def _headers(self) -> dict:
        """构造请求头：空 key（免鉴权端点）时不发 Authorization。"""
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = "Bearer " + self._api_key
        return headers

    # ---------- HTTP 层（可被测试 Mock 替换） ----------

    def _post_json(self, url: str, body: dict, timeout: float) -> dict:
        """POST JSON 并返回解析后的响应；失败按类型抛 GatewayError（错误信息脱敏）。"""
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST",
                                     headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise self._classify_http_error(e) from None
        except (socket.timeout, TimeoutError):
            raise GatewayError("timeout", f"模型调用超时（>{timeout:g}s）", retryable=True) from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise GatewayError("timeout", f"模型调用超时（>{timeout:g}s）",
                                   retryable=True) from None
            raise GatewayError("network", f"网络错误：{type(e.reason).__name__}",
                               retryable=True) from None
        except OSError as e:
            raise GatewayError("network", f"网络错误：{type(e).__name__}",
                               retryable=True) from None

    def _classify_http_error(self, e: urllib.error.HTTPError) -> GatewayError:
        code = e.code
        if code == 429:
            return GatewayError("rate_limit", "触发限流（429）", retryable=True, status_code=code)
        if code in (401, 403):
            return GatewayError(
                "auth",
                (f"认证/授权失败（{code}）。常见根因是进程继承了失效旧密钥副本——"
                 "请先执行 backend/scripts/serve.ps1 从主机用户级环境变量同步密钥并重启服务"
                 "（仍失败则核对 KEY 是否过期、接入地址是否匹配，见 docs/deployment.md）"),
                retryable=False, status_code=code)
        if code in (400, 404, 409, 422):
            return GatewayError("invalid_request", f"请求参数非法（{code}）",
                                retryable=False, status_code=code)
        if code >= 500:
            return GatewayError("server", f"服务端错误（{code}）", retryable=True, status_code=code)
        return GatewayError("unknown", f"未知 HTTP 错误（{code}）", retryable=False, status_code=code)

    # ---------- 响应解析与运行记录 ----------

    def _parse_and_record(self, raw: dict, params: dict, latency_ms: int,
                          attempts: int, use_batch: bool,
                          run_ctx: _RunLogCtx) -> GatewayResult:
        choices = raw.get("choices") or []
        if not choices:
            err = GatewayError("invalid_response", "响应缺少 choices（结构非法）", retryable=False)
            self._record_run(params, None, {"error": err.kind, "attempts": attempts},
                             latency_ms, run_ctx, model_name=self._model)
            raise err

        first_choice = choices[0]
        if not isinstance(first_choice, dict) or "message" not in first_choice:
            err = GatewayError("invalid_response",
                               f"choices[0] 缺少 message 键（结构非法）",
                               retryable=False)
            self._record_run(params, None, {"error": err.kind, "attempts": attempts},
                             latency_ms, run_ctx, model_name=self._model)
            raise err

        message = first_choice.get("message") or {}
        text = message.get("content") or ""
        finish_reason = choices[0].get("finish_reason")
        usage = raw.get("usage") or {}
        cached_tokens = _extract_cached_tokens(usage)
        # D15：运行记录落厂商实际返回版本（通用名浮动，实际版本供追溯）
        model_name = raw.get("model") or self._model

        summary = {"finish_reason": finish_reason, "usage": usage,
                   "cached_tokens": cached_tokens, "attempts": attempts}
        run_id = self._record_run(params, raw.get("id"), summary, latency_ms,
                                  run_ctx, model_name=model_name)
        return GatewayResult(
            text=text, model=model_name, requested_model=self._model,
            finish_reason=finish_reason, usage=usage, cached_tokens=cached_tokens,
            latency_ms=latency_ms, request_id=raw.get("id"), attempts=attempts,
            batch=use_batch, run_id=run_id,
        )

    def _record_run(self, params: dict, request_id, summary: dict,
                    latency_ms: int | None, run_ctx: _RunLogCtx,
                    model_name: str) -> int | None:
        """写一条 run_logs 运行记录（FR-C-004）。记录内容统一脱敏，不含密钥。"""
        payload = dict(params)
        payload["request_id"] = request_id
        payload.update(run_ctx.extra)
        conn = db_module.connect(self._db_path)
        try:
            cur = conn.execute(
                "INSERT INTO run_logs (trace_id, user_id, prompt_id, prompt_version,"
                " prompt_sha256, kb_state, model_name, params_json, latency_ms,"
                " result_summary) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (run_ctx.trace_id, run_ctx.user_id, run_ctx.prompt_id,
                 run_ctx.prompt_version, run_ctx.prompt_sha256, run_ctx.kb_state,
                 model_name, _redact(json.dumps(payload, ensure_ascii=False), self._api_key),
                 latency_ms,
                 _redact(json.dumps(summary, ensure_ascii=False), self._api_key)),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def _extract_cached_tokens(usage: dict):
    """解析上下文缓存命中 token 数（兼容两种官方返回位置）：
    - 北京地域：usage.prompt_tokens_details.cached_tokens；
    - 新加坡地域：usage.cached_tokens（扁平）。"""
    details = usage.get("prompt_tokens_details")
    if isinstance(details, dict) and details.get("cached_tokens") is not None:
        return int(details["cached_tokens"])
    if usage.get("cached_tokens") is not None:
        return int(usage["cached_tokens"])
    return None


def _redact(text: str, api_key: str) -> str:
    """脱敏：任何输出中出现的密钥一律替换为 ***（NFR-006）。"""
    if api_key and api_key in text:
        return text.replace(api_key, MASK)
    return text
