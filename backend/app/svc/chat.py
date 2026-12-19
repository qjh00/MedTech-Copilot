# -*- coding: utf-8 -*-
"""SVC-CHAT 问答编排（T-21，最小端到端核心）。

流水线（07 T-21 口径）：
  RULE-POLICY 预检 → AI-RETRIEVER 检索 → RULE-VERSION 生效过滤/版本不匹配检测
  → P-CHAT-001 组装 + AI-GATEWAY 生成 → RULE-SAFETY/RULE-SCHEMA 后置校验
  → 组装"带引用回答"或"拒答 + 转人工入口"（引用=原文+页码+版本，BR-001 无出处不发布）。

拒答分类（PRD 第 12 节异常表）：
  E-02 红线/写操作/输出红线 → 无条件拒答；
  E-01 证据不足/引用不可溯源 → 拒答（宁可拒答不编造）；
  E-03 版本不匹配 → 仅提示差异 + 转人工，不输出排查内容（TD-01 保守版）；
  E-10 模型服务异常 → 降级拒答；
  输入边界（R-INPUT-*）→ 不合法输入（不算拒答场景，用户可重试）。

安全边界：模型输出的引用必须逐条通过 RULE-SCHEMA 存在性校验（原文摘录真实存在于
检索片段），校验失败降级为拒答；回答正文过 RULE-SAFETY 红线扫描（引用块豁免）。
提示词只经 PromptRegistry 加载（BR-013），业务代码不拼提示词。
"""
import re
import time
from dataclasses import dataclass, field

from app.ai import reranker, retriever
from app.ai import rewriter as rewrite_module  # R2-2：查询改写层
from app.ai.gateway import Gateway, GatewayError, _RunLogCtx
from app.ai.prompt_registry import PromptRegistry
from app.rule import citation_binding, policy, safety, schema
from app.rule import version as version_rule
from app.svc import audit

PROMPT_ID = "P-CHAT-001"
AI_NOTICE = "AI 生成，需人工核对"

# 模型"无依据"标准短语（P-CHAT-001 第 1 条回答要求）——确定性识别为 E-01
_NO_EVIDENCE_MARKERS = ("未找到相关依据", "资料中未找到")

# 引用清单小节标题行（v1 提示词输出格式："引用"清单，兼容 **引用**/引用清单：/出处如下/依据如下）
_CITE_HEAD_RE = re.compile(
    r"^\s*(?:#+\s*)?(?:[*_]{1,2})?(?:引用|出处|依据)(?:清单|列表|如下)?(?:[*_]{1,2})?\s*[:：]?\s*$",
    re.MULTILINE)
# 引用行字段：文档名 / 版本号 / 页码 / 原文摘录（摘录内含 / 时留在第 4 段）
_CITE_SPLIT_RE = re.compile(r"\s*/\s*")
_LIST_MARK_RE = re.compile(r"^\s*(?:[-*•]|\d+[.、)])\s*")
# 分字段式引用标签：文档名/条款号/版本号/页码/原文摘录（T-Clause 新增条款号）
_LABEL_RE = re.compile(r"^(文档名|条款号|版本号|页码|原文摘录)\s*[:：]\s*(.+)$")
_TRAILING_ELLIPSIS_RE = re.compile(r"(?:\.{2,}|…+|\s)+$")
# 摘录两侧引号（模型常给摘录包一层中文引号）与字面转义符（模型把换行写成 \n 两字符）
_WRAP_QUOTES = "“”\"''「」『』《》"
_ESCAPE_RE = re.compile(r"\\[ntr]")

# 拒答话术（SVC 侧确定性措辞，非模型提示词；规则层不负责措辞）
_REFUSAL_TEXTS = {
    "E-01": "资料中未找到相关依据，为避免误导不作答，请转人工处理。",
    "E-02": "该问题涉及须由专业人员判断或人工执行的事项"
            "（诊断/用药/治疗/维修决策/不良事件判定/写操作），系统不作答，请转人工。",
    "E-03": "资料版本（{doc_revs}）与您声明的设备版本（{device_version}）不一致，"
            "为避免误导不输出排查内容，请转人工确认适用资料。",
    "E-10": "系统暂时无法生成回答，请转人工处理。",
    None: "输入不符合要求，请调整后重试。",
}


@dataclass
class ChatResult:
    """一次问答的结果与链路证据（T-23 审计取材）。"""

    ok: bool                       # True=带引用回答；False=拒答/不合法输入
    state: str                     # S-06 已回答 / S-10 转人工（05 §8、04 §6）
    answer: str | None = None
    citations: list | None = None
    refusal_code: str | None = None       # R-xx 或 E-xx 细分码
    refusal_category: str | None = None   # E-01/02/03/10（None=输入不合法）
    refusal_reason: str | None = None     # 拒答话术
    handoff: bool = False                 # 转人工入口
    ai_notice: str = AI_NOTICE
    ae_notice: bool = False               # E-12 不良事件仅提及提示标记
    run_id: int | None = None             # 模型调用 run_logs 行号
    evidence: dict = field(default_factory=dict)


def ask(question, *, device_version=None, conn=None, gateway=None, registry=None,
        k: int = 5, max_tokens: int = 1024, prompt_version: str | None = None,
        settings=None) -> ChatResult:
    """问答链主入口。conn/gateway/registry 可注入（测试），缺省用真实实现。

    prompt_version：显式提示词版本（v2 vs v1 对照评估用），None=active 版。
    settings：可选配置覆盖（iter-v4：评估入口可显式固定历史口径；缺省读取当前配置，
    避免注入 conn 时忽略 MEDTECH_ENABLE_RERANK / MEDTECH_ENABLE_REWRITE /
    MEDTECH_RERANK_CANDIDATES 等环境配置）。"""
    from app.config import load_settings as _load_settings
    _settings = settings if settings is not None else _load_settings()
    if conn is None:
        from app import db as db_module
        conn = db_module.connect(_settings.db_path)
    if gateway is None:
        gateway = Gateway()
    if registry is None:
        registry = PromptRegistry()

    evidence: dict = {}
    t_start = time.perf_counter()
    t_stage = t_start
    timings = {}
    # 知识库状态快照（T-23 审计取材）：问答发生时的生效版本口径，供留痕与复现
    kb = audit.kb_snapshot(conn)
    evidence["kb_state"] = kb

    # ---- 1) RULE-POLICY 输入预检（红线/写操作/边界，规则层确定性拦截在前）----
    pr = policy.check_input(question)
    evidence["policy"] = {"allowed": pr.allowed, "reason_code": pr.reason_code,
                          "detail": dict(pr.detail)}
    if not pr.allowed:
        category = "E-02" if (pr.reason_code or "").startswith(("R-REDLINE", "R-WRITE")) \
            else None
        return _refusal(pr.reason_code, category, evidence)
    ae_notice = bool(pr.detail.get("ae_notice"))

    # ---- 2) R2-2 QUERY-REWRITE 查询改写前置层（BR-01：只改检索 query，不改传给问答的原始 question）----
    _enable_rewrite = _settings.enable_rewrite
    # 注：rewrite 用自己的内部 Gateway/Registry（不污染 ask() 传入的 gateway 实例，零测试破坏）
    _rw_result = rewrite_module.rewrite(question, enable=_enable_rewrite)
    now = time.perf_counter()
    timings["rewrite_ms"] = round((now - t_stage) * 1000, 3)
    t_stage = now
    evidence["rewrite"] = {
        "used": _rw_result["used"],
        "latency_ms": _rw_result["latency_ms"],
        "source_query": _rw_result["source_query"],
        "output_query": _rw_result["rewrite_query"],
        "keywords": _rw_result["keywords"],
        "tokens": _rw_result.get("tokens"),
        "run_id": _rw_result.get("run_id"),
        "model": _rw_result.get("model"),
    }
    _search_query = _rw_result["rewrite_query"]  # 改写后 query → 检索；原始 question 保留给问答提示词

    # ---- 3) 检索（仅生效版本可见，retriever 保证 active 口径；T-32 真重排精排候选）----
    _rrf_k = _settings.rrf_k
    _rerank_cand = _settings.rerank_candidates
    _scorer = reranker.score_pairs if _settings.enable_rerank else None
    chunks = retriever.search(
        conn, _search_query, k=k, scorer=_scorer,  # 用改写后 query
        rrf_k=_rrf_k, rerank_candidates=_rerank_cand, timings=timings,
    )
    kept, _obsolete = version_rule.filter_active(chunks)
    now = time.perf_counter()
    timings["retrieve_ms"] = round((now - t_stage) * 1000, 3)
    t_stage = now
    evidence["retrieved"] = [
        {"chunk_id": c.get("chunk_id"), "doc": c.get("doc_title"), "rev": c.get("rev"),
         "page": c.get("page_no"), "score": c.get("score"),
         "vector_rank": c.get("vector_rank"), "keyword_rank": c.get("keyword_rank")}
        for c in kept
    ]
    if not kept:
        return _refusal("E-01", "E-01", evidence, ae_notice=ae_notice)

    # ---- 3) RULE-VERSION 版本适用性（TD-01 保守版：不匹配只提示差异+转人工）----
    doc_revs = sorted({str(c.get("rev")) for c in kept if c.get("rev")})
    vr = version_rule.detect_version_mismatch(doc_revs, device_version)
    evidence["version"] = {"allowed": vr.allowed, "reason_code": vr.reason_code,
                           "detail": dict(vr.detail), "doc_revs": doc_revs}
    if not vr.allowed:
        return _refusal("R-VER-MISMATCH", "E-03", evidence,
                        detail=vr.detail, ae_notice=ae_notice)

    # ---- 4) 提示词组装（P-CHAT-001，经注册表）+ 网关生成（温度 0）----
    art = registry.render_prompt(PROMPT_ID,
                                 {"question": str(question),
                                  "context": _format_context(kept)},
                                 version=prompt_version)
    evidence["prompt"] = {"prompt_id": art.prompt_id, "version": art.version,
                          "sha256": art.sha256}
    run_ctx = _RunLogCtx(prompt_id=art.prompt_id, prompt_version=art.version,
                         prompt_sha256=art.sha256, kb_state=kb["digest"])
    try:
        res = gateway.chat([{"role": "user", "content": art.text}],
                           temperature=0.0, max_tokens=max_tokens, run_ctx=run_ctx)
    except GatewayError as e:
        evidence["model"] = {"error": e.kind}
        return _refusal("E-10", "E-10", evidence, ae_notice=ae_notice)
    now = time.perf_counter()
    timings["generation_ms"] = round((now - t_stage) * 1000, 3)
    t_stage = now
    evidence["model"] = {"run_id": res.run_id, "model": res.model,
                         "latency_ms": res.latency_ms, "usage": res.usage,
                         "cached_tokens": res.cached_tokens, "text": res.text,
                         "params": {"temperature": 0.0, "max_tokens": max_tokens}}

    # ---- 5) 后置校验：无依据短语 → RULE-SAFETY → 引用解析 → RULE-SCHEMA ----
    body, citations, parse_err = _extract_answer_and_citations(res.text)
    if _is_no_evidence(body):
        return _refusal("E-01", "E-01", evidence, ae_notice=ae_notice)
    sr = safety.check_output(body)
    evidence["safety"] = {"allowed": sr.allowed, "reason_code": sr.reason_code}
    if not sr.allowed:
        return _refusal(sr.reason_code, "E-02", evidence, ae_notice=ae_notice)
    if parse_err is not None or not citations:
        evidence["schema"] = {"allowed": False, "reason_code": "R-CITE-INCOMPLETE",
                              "detail": {"parse_err": parse_err}}
        return _refusal("R-CITE-INCOMPLETE", "E-01", evidence, ae_notice=ae_notice)
    cr = schema.validate_citations(citations, [c.get("text", "") for c in kept],
                                   allow_title_loc=True)
    if not cr.allowed:
        # 存在性校验在绑定前拒绝时，也保留零候选/匹配过程，避免审计只剩 schema 错误。
        if cr.reason_code == "R-CITE-UNVERIFIED":
            preview = citation_binding.bind_citations(citations, kept, body=None)
            evidence["citation_resolution"] = {
                "allowed": preview.allowed,
                "reason_code": preview.reason_code or cr.reason_code,
                "resolution": preview.resolution,
                **preview.detail,
            }
        evidence["schema"] = {"allowed": False, "reason_code": cr.reason_code,
                              "detail": dict(cr.detail)}
        return _refusal(cr.reason_code, "E-01", evidence, ae_notice=ae_notice)

    # iter-v3：摘录→真实 kept 片段的唯一绑定；权威元数据纠正与正文同步。
    bound = citation_binding.bind_citations(citations, kept, body=body)
    evidence["citation_resolution"] = {
        "allowed": bound.allowed,
        "reason_code": bound.reason_code,
        "resolution": bound.resolution,
        **bound.detail,
    }
    if not bound.allowed:
        evidence["schema"] = {"allowed": False, "reason_code": bound.reason_code,
                              "detail": bound.detail}
        return _refusal(bound.reason_code, "E-01", evidence, ae_notice=ae_notice)
    citations = bound.citations
    body = bound.body
    evidence["schema"] = {"allowed": True, "reason_code": None, "detail": {}}

    # iter-v3.2：同文档同页码相邻引用合并（用户反馈：同一页连贯内容不该拆成多条）
    # iter-v4 质量修复：合并前必须确认两段摘录在同一 chunk 内逐字连续，
    # 避免跨不连续段落/跨 chunk 拼接导致最终引用无法逐字溯源。
    citations = _merge_adjacent_citations(citations, kept)

    # ---- T-Clause：clause_id 确定性校验（BR-NEW-001）----
    # 收集检索返回的所有合法 clause_id（后端注入的确定性值）
    valid_clauses = {c.get("clause_id") for c in kept if c.get("clause_id")}
    clause_downgrades = 0
    for c in citations:
        cid = c.get("clause_id")
        if cid is not None and cid not in valid_clauses:
            c["clause_id"] = None  # 模型编造的条款号 → 清空降级，只展示页码
            clause_downgrades += 1
    evidence["clause_check"] = {"valid_clauses": sorted(valid_clauses),
                                "downgraded": clause_downgrades}

    # ---- 6) 组装带引用回答（引用补齐 status=active 展示口径）----
    now = time.perf_counter()
    timings["post_validate_ms"] = round((now - t_stage) * 1000, 3)
    timings["total_ms"] = round((now - t_start) * 1000, 3)
    evidence["timings_ms"] = timings
    out_cites = [{**c, "status": "active"} for c in citations]
    return ChatResult(ok=True, state="S-06", answer=body.strip(),
                      citations=out_cites, handoff=False,
                      ae_notice=ae_notice, run_id=res.run_id, evidence=evidence)


# ---------- 内部工具 ----------

def _refusal(code, category, evidence, detail=None, ae_notice=False) -> ChatResult:
    """组装拒答结果（话术确定性模板；detail 用于 E-03 版本差异提示）。"""
    text = _REFUSAL_TEXTS.get(category, _REFUSAL_TEXTS[None])
    if category == "E-03" and detail:
        text = text.format(doc_revs="/".join(detail.get("doc_revs", [])),
                           device_version=detail.get("device_version", ""))
    return ChatResult(ok=False, state="S-10", answer=None, citations=None,
                      refusal_code=code, refusal_category=category,
                      refusal_reason=text, handoff=True,
                      ae_notice=ae_notice, evidence=evidence)


def _format_context(chunks) -> str:
    """资料片段排版（确定性）：编号 + 《文档名》版本 页码 + 标题路径 + 原文。

    T-Clause：条款号追加到页码之后；无条款来源显式标注"（无条款）"。
    条款号由后端注入（确定性），模型只负责抄录。
    """
    blocks = []
    for i, c in enumerate(chunks, 1):
        page = f"第{c.get('page_no')}页" if c.get("page_no") else "无页码"
        clause = c.get("clause_id")
        clause_label = f"§{clause}" if clause else "（无条款）"
        blocks.append(
            f"[{i}] 《{c.get('doc_title')}》{c.get('rev')} {page} {clause_label}"
            f"（{c.get('heading_path') or ''}）\n{c.get('text', '')}"
        )
    return "\n\n".join(blocks)


def _extract_answer_and_citations(text: str) -> tuple:
    """切分模型输出 → (回答正文, citations, parse_err)。

    正文里可能先出现"依据："等中间小节（冒烟实测），故从最后一个候选
    引用小节标题向前逐个尝试解析，取第一个解析成功的；都不成功即整体失败。
    """
    matches = list(_CITE_HEAD_RE.finditer(text or ""))
    if not matches:
        return (text or "").strip(), [], "no-citation-section"
    last_err = "no-citation-section"
    for m in reversed(matches):
        body = (text[: m.start()]).strip()
        lines = [ln.strip() for ln in text[m.end():].splitlines() if ln.strip()]
        cites, err = _parse_citations(lines)
        if err is None and cites:
            return body, cites, None
        if err is not None:
            last_err = err
    return (text[: matches[-1].start()]).strip(), [], last_err


def _is_no_evidence(body: str) -> bool:
    """仅当"首句本身就是无依据声明"才判 E-01。

    带转折/续述的答复（如"资料中未找到直接表述，但条款中明确规定……"）是正常
    回答，走引用校验流程，不误杀（2026-12-09 黄金冒烟实测教训）。
    """
    first = re.split(r"[。！？\n]", (body or "").strip(), maxsplit=1)[0]
    if not any(marker in first for marker in _NO_EVIDENCE_MARKERS):
        return False
    return len(first) <= 30 and not re.search(r"但|不过|；|：|，可", first)


def _parse_citations(lines) -> tuple:
    """解析引用清单 → (citations, parse_err)。兼容三种模型排版：

    A. 斜杠式 v8（T-Clause 新增）：《文档名》 / 条款号 / 版本号 / 页码 / 原文摘录（五段）
    B. 斜杠式 v1~v7 兼容：《文档名》 / 版本号 / 页码 / 原文摘录（四段，条款号=None）
    C. 分字段式：**文档名**：X + 可选 **条款号**：C + **版本号**：Y + **页码**：Z + **原文摘录**：W

    条款号字段：模型从资料片段头部"§X.X.X"抄，无条款来源写"无条款"；后端仅在存在性
    校验后保留非"无条款"的 clause_id，其他情况置 None。
    摘录归一化：剥包裹引号、字面 \\n 转义、截断省略号、末尾排版标点；
    页码字段无数字（如"无页码"）→ page=None（无页码来源，loc 由调用方按片段回填）。
    任一条解析失败即整体失败（宁可拒答，不发布不可靠引用）。
    """
    citations = []
    pending: dict | None = None

    def _flush():
        nonlocal pending
        if pending is not None:
            citations.append(pending)
            pending = None

    for ln in lines:
        clean = ln.replace("**", "").replace("__", "")
        clean = _LIST_MARK_RE.sub("", clean).strip()
        m = _LABEL_RE.match(clean)
        if m:
            label, value = m.group(1), m.group(2).strip()
            if label == "文档名":
                _flush()
                pending = {"doc": value.strip().strip("《》"), "rev": "", "page": None,
                           "excerpt": "", "clause_id": None}
            elif pending is not None:
                if label == "条款号":     # T-Clause：可选字段
                    clause = value.strip()
                    pending["clause_id"] = None if clause in ("无条款", "") else clause
                elif label == "版本号":
                    pending["rev"] = value
                elif label == "页码":
                    dm = re.search(r"\d+", value)
                    pending["page"] = int(dm.group(0)) if dm else None
                elif label == "原文摘录":
                    pending["excerpt"] = _clean_excerpt(value)
            continue
        # 斜杠式：先试 5 段（v8 T-Clause），不行退 4 段（v7 及以前兼容）
        parts5 = _CITE_SPLIT_RE.split(clean, maxsplit=4)
        if len(parts5) == 5:
            doc, clause_raw, rev, page_raw, excerpt = parts5
            clause = clause_raw.strip()
            clause_id = None if clause in ("无条款", "") else clause
        else:
            parts = _CITE_SPLIT_RE.split(clean, maxsplit=3)
            if len(parts) != 4:
                return None, ln
            doc, rev, page_raw, excerpt = parts
            clause_id = None
        dm = re.search(r"\d+", page_raw)
        if not doc.strip() or not rev.strip():
            return None, ln
        excerpt = _clean_excerpt(excerpt)
        if not excerpt:
            return None, ln
        _flush()
        citations.append({"doc": doc.strip().strip("《》"), "rev": rev.strip(),
                          "page": int(dm.group(0)) if dm else None, "excerpt": excerpt,
                          "clause_id": clause_id})
    _flush()

    for c in citations:
        if not c["doc"] or not c["rev"] or not c["excerpt"]:
            return None, str(c)
    return citations, None


def _clean_excerpt(excerpt: str) -> str:
    """摘录归一化：剥引号/转义/省略号/末尾排版标点（不改内容，只去噪声）。"""
    s = excerpt.strip().strip(_WRAP_QUOTES)
    s = _ESCAPE_RE.sub(" ", s)                            # 字面 \n \t \r → 空格
    s = _TRAILING_ELLIPSIS_RE.sub("", s.strip())
    return s.rstrip("。，；、！？：")


def _resolve_loc(citation, kept) -> str:
    """无页码引用的定位（D18 段落级）：标题路径 + 段落序号。

    段落号=文档版次内正文段落全局序号：片段首段 para_no + 摘录所在段内偏移；
    para_no 缺失（旧数据/测试替身）回退段内序号。格式："标题路径 · 第 N 段"。
    """
    key = re.sub(r"\s+", "", citation.get("excerpt", ""))
    if not key:
        return ""
    for c in kept:
        if key in re.sub(r"\s+", "", c.get("text", "")):
            heading = c.get("heading_path") or c.get("doc_title") or ""
            idx = 0
            for i, para in enumerate(c.get("text", "").split("\n")):
                if key in re.sub(r"\s+", "", para):
                    idx = i
                    break
            n = (c.get("para_no") or 1) + idx
            return f"{heading} · 第 {n} 段" if heading else f"第 {n} 段"
    return ""


def _merge_adjacent_citations(citations: list, kept: list | None = None) -> list:
    """合并同文档同页码且摘录在原文中逐字连续的相邻 citations。

    合并规则：doc + rev + page 相同、原数组中相邻、绑定到同一 chunk，且两段
    excerpt 拼接后仍能在该 chunk 原文中按顺序逐字找到（忽略空白差异）→
    excerpt 换行拼接。任一条件不满足则保持独立引用，避免把不连续段落或
    不同 chunk 的摘录拼成无法溯源的“伪原文”。
    clause_id 取第一条的（条款号是文档级标记，不随合并丢失）。
    """
    if not citations or len(citations) <= 1:
        return citations
    chunk_text_by_id = {
        c.get("chunk_id"): c.get("text", "")
        for c in (kept or [])
        if c.get("chunk_id") is not None
    }

    def _squash(value) -> str:
        return re.sub(r"\s+", "", str(value or ""))

    merged = []
    for c in citations:
        if merged:
            last = merged[-1]
            # page 都为 None 时也算同页（回退 loc 定位）
            same_page = (last.get("page") == c.get("page"))
            same_doc = (last.get("doc") == c.get("doc") and last.get("rev") == c.get("rev"))
            same_chunk = (
                last.get("chunk_id") is not None
                and last.get("chunk_id") == c.get("chunk_id")
            )
            if same_doc and same_page and same_chunk:
                chunk_text = _squash(chunk_text_by_id.get(last.get("chunk_id")))
                combined = _squash(
                    f"{last.get('excerpt') or ''}{c.get('excerpt') or ''}")
                if chunk_text and combined and combined in chunk_text:
                    # 合并：excerpt 换行拼接，clause_id 保留第一条
                    last["excerpt"] = f"{last['excerpt']}\n{c['excerpt']}"
                    continue
        merged.append(dict(c))
    return merged
