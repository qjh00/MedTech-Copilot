# -*- coding: utf-8 -*-
"""Query Rewriting 查询改写模块（R2-2）。

职责（BR-01/BR-02/BR-03/BR-04/BR-05）：
  1. 输入用户自然语言 question，调用 P-REWRITE-001 提示词 → 输出改写后关键词密集型 query；
  2. 改写只用于检索，不改写传给问答提示词的原始 question（BR-01）；
  3. 永远不产生用户可见输出（BR-05）；
  4. 全链路降级安全网：任何异常 → 返回原始 query，零影响（BR-004）。

降级安全网（按优先级）：
  - enable_rewrite=False → 直接返回原始 query（不调 LLM）；
  - PromptRegistry 加载失败（sha256 校验 / 文件不存在 / 变量白名单报错）→ 返回原始 query；
  - GatewayError（超时/网络/限流/Auth）→ 返回原始 query；
  - JSON 解析失败 / 字段缺失 / rewrite_query 为空 → 返回原始 query；
  - rewrite_query 比原始短 或 关键词更少 → 返回原始 query（BR-03）；
  - timeout 1000ms（短延迟，防止 P95 过高）。

复用：PromptRegistry + Gateway（同一套 infra，零新依赖）。
"""
import json
import time

from app.ai.gateway import Gateway, GatewayError, _RunLogCtx
from app.ai.prompt_registry import PromptRegistry, PromptValidationError

PROMPT_ID = "P-REWRITE-001"
MAX_LATENCY_MS = 3000  # BR-04：rewrite 单条上限；iter-v4 从 1000ms 放宽到 3000ms
                        # （iter-v3.1 完整 90 题评估里 30/69=43% 的改写在 1s 内未返回，
                        #  网关重试 3 次 × 1s 才放弃，总浪费 ≈ 90s；放宽到 3s 后单次成功
                        #  概率提高，改写降级率目标 ≤ 20%）
MIN_LENGTH_RATIO = 1.2  # BR-03：改写后长度至少是原始的 1.2 倍（否则判无效）

DEFAULT_GATEWAY_KWARGS = dict(
    temperature=0.0,      # 确定性输出
    max_tokens=256,       # JSON 够用
    enable_thinking=False, # 关思考（更快）
    timeout=MAX_LATENCY_MS / 1000.0,  # 1000ms
)


def rewrite(question, *, enable: bool = True,
            gateway: Gateway | None = None,
            registry: PromptRegistry | None = None) -> dict:
    """查询改写主入口。

    返回 dict:
      {
        "rewrite_query": str,     # 用于检索的改写 query（可能等于原始 question）
        "keywords": list[str],     # 关键词数组（可能为空）
        "used": bool,              # 是否真的用了 rewrite（false=降级为原始）
        "latency_ms": int,         # LLM 调用延迟（降级时为 0）
        "source_query": str,       # 原始 question（用于 run_logs）
      }
    """
    raw = (question or "").strip()
    result = {
        "rewrite_query": raw,
        "keywords": [],
        "used": False,
        "latency_ms": 0,
        "source_query": raw,
        "tokens": None,
        "run_id": None,
        "model": None,
    }

    # Guard 1: 空输入 → 直接返回
    if not raw:
        return result

    # Guard 2: 开关关闭 → 直接返回（零开销）
    if not enable:
        return result

    # 初始化依赖
    gw = gateway or Gateway()
    reg = registry or PromptRegistry()

    # Guard 3: Prompt 加载失败（sha256 / 文件缺失 / 变量白名单）
    try:
        art = reg.render_prompt(PROMPT_ID, {"question": raw})
    except (PromptValidationError, FileNotFoundError, KeyError):
        return result

    # Guard 4: Gateway 调用失败
    t0 = time.time()
    triple = reg.prompt_triple(PROMPT_ID) if hasattr(reg, "prompt_triple") else {}
    run_ctx = _RunLogCtx(
        prompt_id=triple.get("prompt_id"),
        prompt_version=triple.get("version"),
        prompt_sha256=triple.get("sha256"),
    )
    try:
        gw_res = gw.chat(
            [{"role": "user", "content": art.text}],
            **DEFAULT_GATEWAY_KWARGS,
            run_ctx=run_ctx,
        )
    except GatewayError:
        return result

    latency_ms = int((time.time() - t0) * 1000)
    # 只要网关成功返回，就记录真实消耗与调用元数据；后续 Guard 降级不抹掉已发生成本。
    usage = getattr(gw_res, "usage", None) or {}
    if isinstance(usage, dict) and usage:
        result["tokens"] = {
            "prompt": usage.get("prompt_tokens"),
            "completion": usage.get("completion_tokens"),
            "total": usage.get("total_tokens"),
        }
    result["run_id"] = getattr(gw_res, "run_id", None)
    result["model"] = getattr(gw_res, "model", None)
    result["latency_ms"] = latency_ms

    # Guard 5: JSON 解析 + 字段校验（GatewayResult.text 是实际内容）
    try:
        parsed = json.loads(gw_res.text.strip())
        rewrite_query = str(parsed.get("rewrite_query", "")).strip()
        keywords = parsed.get("keywords", []) or []
        if not isinstance(keywords, list):
            keywords = []
        keywords = [str(k).strip() for k in keywords if str(k).strip()]
    except (json.JSONDecodeError, AttributeError, TypeError):
        return result

    if not rewrite_query:
        return result

    # Guard 6: BR-03 改写有效性——至少原始长度 × 1.2，且含 ≥ 5 个关键词
    if len(rewrite_query) < len(raw) * MIN_LENGTH_RATIO or len(keywords) < 5:
        return result

    # 通过所有 guard → 真正用了 rewrite
    result["rewrite_query"] = rewrite_query
    result["keywords"] = keywords
    result["used"] = True
    return result
