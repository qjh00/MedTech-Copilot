# -*- coding: utf-8 -*-
"""iter-v3：引用与本次检索片段的确定性绑定、纠正和正文出处同步。

边界：
- 纯函数，不调用模型、网络或数据库；
- 只使用调用方传入的 kept 检索片段，不访问历史/作废内容；
- 不判断摘录是否在语义上支撑答案结论；
- 多来源无法由元数据唯一锚定时拒绝猜测。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_WS_RE = re.compile(r"\s+")
_REV_PREFIX_RE = re.compile(r"^(?:rev\.?|v|版本)\s*", re.IGNORECASE)
_BODY_BLOCK_RE = re.compile(r"[（(]([^（）()\n]*《[^》\n]+》[^（）()\n]*)[）)]")
_TITLE_RE = re.compile(r"《([^》]+)》")
_REV_RE = re.compile(r"(?P<prefix>Rev\.?|版本)\s*(?P<value>[A-Za-z0-9.]+)", re.IGNORECASE)
_PAGE_RE = re.compile(r"(?P<prefix>第\s*)?(?P<page>\d+)\s*页")
_BARE_PAGE_RE = re.compile(r"(?P<page>\d{1,5})(?=\s*$)")
_NO_PAGE_RE = re.compile(r"无页码")
_SOURCE_MARKER_RE = re.compile(r"Rev\.?|版本|第\s*\d+\s*页|\d+\s*页|无页码", re.IGNORECASE)


@dataclass
class BindingResult:
    allowed: bool
    reason_code: str | None = None
    citations: list | None = None
    resolution: list = field(default_factory=list)
    body: str | None = None
    detail: dict = field(default_factory=dict)


def _norm(value) -> str:
    return _WS_RE.sub("", str(value or "")).strip("《》").lower()


def _norm_rev(value) -> str:
    s = str(value or "").strip().lower()
    s = _REV_PREFIX_RE.sub("", s)
    return s.strip(" .")


def _excerpt_norm(value) -> str:
    return _WS_RE.sub("", str(value or ""))


def _same_doc(a, b) -> bool:
    na, nb = _norm(a), _norm(b)
    return bool(na and nb and (na == nb or na in nb or nb in na))


def _same_rev(a, b) -> bool:
    na, nb = _norm_rev(a), _norm_rev(b)
    return bool(na and nb and na == nb)


def _same_chunk_doc(a: dict, b: dict) -> bool:
    """判定两个来源 chunk 是否同一文档；优先 doc_id，缺失时回退文档名匹配。"""
    aid, bid = a.get("doc_id"), b.get("doc_id")
    if aid is not None and bid is not None:
        return aid == bid
    return _same_doc(a.get("doc_title"), b.get("doc_title"))


def _matched_same_doc_rev_no_page(chunks: list[dict]) -> bool:
    """无页码文档级降级条件：匹配候选必须同文档、同版次且全部无页码。

    该条件只作用于“元数据匹配后的候选子集”，不跨来源改写；有页码候选不降级。
    """
    if not chunks:
        return False
    first = chunks[0]
    return all(
        _same_chunk_doc(first, c)
        and _same_rev(first.get("rev"), c.get("rev"))
        and c.get("page_no") is None
        for c in chunks
    )


def _body_source_shape(inner: str, titles: list[str]):
    """返回正文块中的 rev/page 匹配；不是严格出处元数据则返回 None。

    只允许“《文档》 + 版次/页码/无页码 + 分隔符”的出处形状。
    “按《手册》要求，一次最多处理30页”含普通句子，不得把30页当来源页码。
    """
    if len(titles) != 1:
        return None
    rev_match = _REV_RE.search(inner)
    page_match = _PAGE_RE.search(inner)
    if page_match is None and rev_match is not None:
        # P-CHAT 允许《文档》Rev.C 42（无“页”字）；仅在严格块末尾识别裸页码。
        tail = inner[rev_match.end():]
        bare = _BARE_PAGE_RE.search(tail)
        if bare:
            page_match = bare
    no_page = bool(_NO_PAGE_RE.search(inner))
    if not (rev_match or page_match or no_page):
        return None
    rest = _TITLE_RE.sub("", inner, count=1)
    if rev_match:
        rest = rest.replace(rev_match.group(0), " ", 1)
    if page_match:
        rest = rest.replace(page_match.group(0), " ", 1)
    if no_page:
        rest = _NO_PAGE_RE.sub(" ", rest, count=1)
    # 允许现有提示词的“文档 / Rev.C / 42”与“文档 Rev.C 第42页”。
    rest = re.sub(r"[\s/／|,，;；:：\-—]+", "", rest)
    if rest:
        return None
    return rev_match, page_match, no_page


def _same_loc(model_loc, source_loc) -> bool:
    a, b = _norm(model_loc), _norm(source_loc)
    return bool(a and b and (a == b or a in b or b in a))


def _paragraph_indexes(text: str, excerpt_norm: str) -> list[int]:
    """返回包含摘录的段落下标；无法逐段定位时返回空列表，由调用方用 chunk 级位置。"""
    if not excerpt_norm:
        return []
    indexes = []
    for i, para in enumerate(str(text or "").split("\n")):
        if excerpt_norm in _excerpt_norm(para):
            indexes.append(i)
    return indexes


def _source_entry(chunk, excerpt_norm):
    """构造一个候选来源位置。Word 段落无法唯一确定时返回多个位置。"""
    page = chunk.get("page_no")
    if page is not None:
        key = (chunk.get("doc_id"), chunk.get("version_id"), "page", page)
        loc = None
        return [{"key": key, "chunk": chunk, "page": page, "loc": loc}]

    heading = chunk.get("heading_path") or chunk.get("doc_title") or ""
    para_no = chunk.get("para_no") or 1
    indexes = _paragraph_indexes(chunk.get("text", ""), excerpt_norm)
    if len(indexes) > 1:
        entries = []
        for idx in indexes:
            loc = _word_loc(chunk, idx)
            key = (chunk.get("doc_id"), chunk.get("version_id"), "loc", loc)
            entries.append({"key": key, "chunk": chunk, "page": None, "loc": loc})
        return entries

    idx = indexes[0] if indexes else 0
    loc = _word_loc(chunk, idx)
    key = (chunk.get("doc_id"), chunk.get("version_id"), "loc", loc)
    return [{"key": key, "chunk": chunk, "page": None, "loc": loc}]


def _word_loc(chunk, paragraph_index: int) -> str:
    heading = chunk.get("heading_path") or chunk.get("doc_title") or ""
    n = (chunk.get("para_no") or 1) + paragraph_index
    return f"{heading} · 第 {n} 段" if heading else f"第 {n} 段"


def _field_matches(citation, source) -> dict[str, set[int]]:
    """返回 doc/rev/page/loc 各自匹配的来源下标；空值不参与约束。"""
    matches = {}
    if str(citation.get("doc") or "").strip():
        matches["doc"] = {i for i, s in enumerate(source)
                          if _same_doc(citation.get("doc"), s["chunk"].get("doc_title"))}
    if str(citation.get("rev") or "").strip():
        matches["rev"] = {i for i, s in enumerate(source)
                          if _same_rev(citation.get("rev"), s["chunk"].get("rev"))}
    page = citation.get("page")
    if isinstance(page, int) and page >= 1:
        matches["page"] = {i for i, s in enumerate(source) if s.get("page") == page}
    if str(citation.get("loc") or "").strip():
        matches["loc"] = {i for i, s in enumerate(source)
                          if s.get("loc") and _same_loc(citation.get("loc"), s["loc"])}
    return matches


def _disambiguate(citation, sources):
    """至少一个字段唯一锚定，且所有有匹配的字段交集唯一；否则 None。

    iter-v3.1 放宽：
    如果 ≥2 个字段都独立排除了至少一个候选（匹配集合 < 全集），
    即使没有任何单字段 singleton_anchor，也认为 intersection 唯一
    是可信的——多字段联合锁定（G-12 形态：doc+rev+page 同时缩小范围，
    三者联合才能唯一指向候选 0）。

    仍然拒绝：
    - intersection 不唯一 → 元数据不足以区分
    - 只有 1 个非空匹配字段且非 singleton → 纯偶然匹配
    """
    if len(sources) == 1:
        return 0, False
    matches = _field_matches(citation, sources)
    nonempty = [ids for ids in matches.values() if ids]
    if not nonempty:
        return None, False
    intersection = set.intersection(*nonempty)
    if len(intersection) != 1:
        return None, False
    singleton_anchor = any(len(ids) == 1 for ids in nonempty)
    # iter-v3.1: 多字段联合锁定（≥2 个字段各自排除至少 1 个候选）
    fields_narrowing = sum(1 for ids in nonempty if len(ids) < len(sources))
    joint_lock = (len(nonempty) >= 2 and fields_narrowing >= 2)
    if not singleton_anchor and not joint_lock:
        return None, False
    return next(iter(intersection)), True


def _canonical_rev(rev: str) -> str:
    value = str(rev or "").strip()
    return value


def _replace_rev(block: str, final_rev: str) -> str:
    def repl(match):
        prefix = match.group("prefix")
        if prefix.lower().startswith("rev"):
            return final_rev
        return f"{prefix} {_norm_rev(final_rev)}"

    return _REV_RE.sub(repl, block, count=1)


def _replace_page(block: str, final_page) -> str:
    if isinstance(final_page, int) and final_page >= 1:
        if _NO_PAGE_RE.search(block):
            return _NO_PAGE_RE.sub(f"第{final_page}页", block, count=1)

        def repl(match):
            prefix = match.group("prefix") or ""
            return f"{prefix}{final_page}页"

        new_block, n = _PAGE_RE.subn(repl, block, count=1)
        if n:
            return new_block
        # 兼容提示词允许的裸页码：仅替换块末尾数字，不能动正文数量。
        return _BARE_PAGE_RE.sub(str(final_page), block, count=1)

    if _PAGE_RE.search(block):
        return _PAGE_RE.sub("无页码", block, count=1)
    return _BARE_PAGE_RE.sub("无页码", block, count=1)


def _external_body_source(titles, rev_match, page_match, bound, kept) -> bool:
    """正文是否明确指向“未进入引用清单的真实来源”，而不是单纯写错元数据。

    不存在的文档名/版次/页码可视为模型笔误并在唯一绑定后纠正；若它指向本次
    检索中的另一文档、另一版次或另一真实页码，则正文与清单存在未解决冲突。
    """
    if not titles:
        return False
    title = titles[0]
    same_doc = [c for c in kept or [] if _same_doc(title, c.get("doc_title"))]
    bound_chunks = [b["chunk"] for b in bound]
    bound_doc_ids = {c.get("doc_id") for c in bound_chunks if c.get("doc_id") is not None}
    bound_versions = {c.get("version_id") for c in bound_chunks
                      if c.get("version_id") is not None}

    def version_in_bound(c) -> bool:
        if c.get("version_id") is not None:
            return c.get("version_id") in bound_versions
        return any(_same_doc(c.get("doc_title"), b.get("doc_title")) and
                   _same_rev(c.get("rev"), b.get("rev")) for b in bound_chunks)

    if same_doc:
        # 正文能对应真实文档，但清单没有该文档：不能因当前只有一条引用就覆盖。
        # 旧 fixture 可能没有 doc_id/version_id，此时回退到文档名+版次比较。
        doc_in_bound = any(
            (c.get("doc_id") is not None and c.get("doc_id") in bound_doc_ids) or
            (c.get("doc_id") is None and any(_same_doc(c.get("doc_title"), b.get("doc_title"))
                                             for b in bound_chunks))
            for c in same_doc)
        if not doc_in_bound:
            return True
        if rev_match:
            rev = rev_match.group(0)
            rev_hits = [c for c in same_doc if _same_rev(rev, c.get("rev"))]
            if rev_hits and not any(version_in_bound(c) for c in rev_hits):
                return True
        if page_match:
            page = int(page_match.group("page"))
            page_hits = [c for c in same_doc if c.get("page_no") == page]
            if page_hits and not any(
                    version_in_bound(c) and any(
                        c.get("page_no") == b.get("page_no") and
                        (c.get("version_id") == b.get("version_id")
                         if c.get("version_id") is not None
                         else _same_rev(c.get("rev"), b.get("rev")))
                        for b in bound_chunks)
                    for c in page_hits):
                return True
    return False


def _bind_body(body: str, bound: list[dict], kept: list[dict] | None = None):
    """同步严格意义上的括号出处块。返回 (new_body, replacements, error)。"""
    if body is None:
        return None, [[] for _ in bound], None

    replacements = [[] for _ in bound]
    pseudo_sources = []
    source_to_citations = {}
    for i, item in enumerate(bound):
        key = item["source_key"]
        if key not in source_to_citations:
            source_to_citations[key] = []
            pseudo_sources.append({"key": key, "chunk": item["chunk"],
                                   "page": item["citation"].get("page"),
                                   "loc": item["citation"].get("loc")})
        source_to_citations[key].append(i)

    pieces = []
    for match in _BODY_BLOCK_RE.finditer(body):
        inner = match.group(1)
        titles = _TITLE_RE.findall(inner)
        shape = _body_source_shape(inner, titles)
        if shape is None:
            # 多个书名号且带版本/页码特征时，无法判断是哪一个出处；普通提及跳过。
            if len(titles) > 1 and _SOURCE_MARKER_RE.search(inner):
                return None, replacements, "R-CITE-BODY-AMBIGUOUS"
            continue
        rev_match, page_match, _ = shape

        if _external_body_source(titles, rev_match, page_match, bound, kept):
            return None, replacements, "R-CITE-BODY-AMBIGUOUS"

        body_cit = {
            "doc": titles[0],
            "rev": rev_match.group(0) if rev_match else None,
            "page": int(page_match.group("page")) if page_match else None,
            "loc": None,
        }
        selected, _ = _disambiguate(body_cit, pseudo_sources)
        if selected is None:
            # ---- iter-v4 后续修复：无页码歧义降级限定“匹配候选范围” ----
            # 只在 body_cit 的 doc/rev/page 匹配保留下来的候选子集内降级；
            # 该子集必须同 doc + 同 rev + 全部无页码（同文档段落级等价定位），
            # 否则继续拒答。不再使用全集 all_no_page（避免混入带页码来源时误拒，
            # 也避免正文文档/版次完全匹配不到候选时强行选第一个造成跨来源改写）。
            matches = _field_matches(body_cit, pseudo_sources)
            nonempty = [ids for ids in matches.values() if ids]
            if nonempty:
                remaining = set.intersection(*nonempty)
                if remaining:
                    kept_candidates = [pseudo_sources[i] for i in sorted(remaining)]
                    if _matched_same_doc_rev_no_page(
                            [ps["chunk"] for ps in kept_candidates]):
                        selected = min(remaining)
            if selected is None:
                return None, replacements, "R-CITE-BODY-AMBIGUOUS"

        source = pseudo_sources[selected]
        chunk = source["chunk"]
        final_doc = chunk.get("doc_title")
        final_rev = chunk.get("rev")
        final_page = chunk.get("page_no")
        new_inner = _TITLE_RE.sub(f"《{final_doc}》", inner, count=1)
        if rev_match:
            new_inner = _replace_rev(new_inner, final_rev)
        if page_match or _NO_PAGE_RE.search(new_inner):
            new_inner = _replace_page(new_inner, final_page)

        if new_inner != inner:
            before = match.group(0)
            after = match.group(0).replace(inner, new_inner, 1)
            pieces.append((match.start(1), match.end(1), new_inner))
            for ci in source_to_citations[source["key"]]:
                replacements[ci].append({"before": before, "after": after})

    if pieces:
        chars = list(body)
        for start, end, new_inner in sorted(pieces, reverse=True):
            chars[start:end] = list(new_inner)
        body = "".join(chars)
    return body, replacements, None


def bind_citations(citations, kept, *, body=None) -> BindingResult:
    """绑定并纠正 citations；可选同步 body 中明确的出处块。"""
    if not citations:
        return BindingResult(False, "R-CITE-INCOMPLETE", detail={"reason": "无引用"})

    final_citations = []
    resolution = []
    bound_for_body = []

    for index, original in enumerate(citations):
        excerpt_norm = _excerpt_norm(original.get("excerpt"))
        matched_chunks = [c for c in kept or []
                          if excerpt_norm and excerpt_norm in _excerpt_norm(c.get("text"))]
        if not matched_chunks:
            resolution.append({
                "citation_index": index, "status": "rejected",
                "reason_code": "R-CITE-UNVERIFIED",
                "original": {k: original.get(k) for k in ("doc", "rev", "page", "loc")},
                "matched_chunk_ids": [], "candidate_sources": [],
                "body": {"status": "not_published", "replacements": []},
            })
            return BindingResult(False, "R-CITE-UNVERIFIED", resolution=resolution,
                                 detail={"citation_index": index, "candidate_count": 0})

        sources = []
        seen_keys = set()
        for chunk in matched_chunks:
            for source in _source_entry(chunk, excerpt_norm):
                if source["key"] in seen_keys:
                    # 同来源位置的多个 chunk 只需一个权威代表；保留 matched_chunk_ids。
                    continue
                seen_keys.add(source["key"])
                sources.append(source)

        selected, disambiguated = _disambiguate(original, sources)
        candidate_sources = [{
            "source_key": "|".join(str(x) for x in s["key"]),
            "chunk_id": s["chunk"].get("chunk_id"),
            "doc_id": s["chunk"].get("doc_id"),
            "version_id": s["chunk"].get("version_id"),
            "doc": s["chunk"].get("doc_title"),
            "rev": s["chunk"].get("rev"),
            "page": s.get("page"),
            "loc": s.get("loc"),
        } for s in sources]
        if selected is None:
            # ---- iter-v3.1 citation 侧同文档段落降级（iter-v4 后续修复）----
            # 降级条件限定为 _field_matches 匹配保留下来的候选子集：
            # 同 doc + 同 rev + 全部无页码 → 选匹配子集中第一个（文档级等价定位）。
            # 修复 G-12 形态：候选全部同 doc+rev 无页码时 doc/rev 匹配全集，
            # 旧条件 remaining < len(sources) 导致 remaining==sources 无法降级；
            # 同时保留保护边界：元数据匹配不到候选 / 混合版次 / 有页码均不降级。
            if sources:
                matches = _field_matches(original, sources)
                nonempty = [ids for ids in matches.values() if ids]
                if nonempty:
                    remaining = set.intersection(*nonempty)
                    if remaining:
                        kept_sources = [sources[i] for i in sorted(remaining)]
                        if _matched_same_doc_rev_no_page(
                                [s["chunk"] for s in kept_sources]):
                            selected = min(remaining)
            if selected is None:
                resolution.append({
                    "citation_index": index, "status": "rejected",
                    "reason_code": "R-CITE-AMBIGUOUS",
                    "original": {k: original.get(k) for k in ("doc", "rev", "page", "loc")},
                    "final": None,
                    "corrected_fields": [],
                    "matched_chunk_ids": [c.get("chunk_id") for c in matched_chunks],
                    "candidate_sources": candidate_sources,
                    "body": {"status": "not_published", "replacements": []},
                })
                return BindingResult(False, "R-CITE-AMBIGUOUS", resolution=resolution,
                                     detail={
                                         "citation_index": index,
                                         "candidate_count": len(sources),
                                         "matched_chunk_ids": [c.get("chunk_id")
                                                              for c in matched_chunks],
                                     })

        source = sources[selected]
        chunk = source["chunk"]
        final = dict(original)
        final["doc"] = chunk.get("doc_title")
        final["rev"] = _canonical_rev(chunk.get("rev"))
        final["page"] = chunk.get("page_no")
        final["chunk_id"] = chunk.get("chunk_id")
        final["doc_id"] = chunk.get("doc_id")
        final["version_id"] = chunk.get("version_id")
        if final["page"] is None:
            final["loc"] = source["loc"] or _word_loc(chunk, 0)
        else:
            final.pop("loc", None)

        corrected = []
        if not _same_doc(original.get("doc"), final["doc"]):
            corrected.append("doc")
        if not _same_rev(original.get("rev"), final["rev"]):
            corrected.append("rev")
        if original.get("page") != final["page"]:
            corrected.append("page")
        if original.get("loc") != final.get("loc") and final["page"] is None:
            corrected.append("loc")

        original_meta = {k: original.get(k) for k in ("doc", "rev", "page", "loc")}
        final_meta = {k: final.get(k) for k in ("doc", "rev", "page", "loc")}
        item_resolution = {
            "citation_index": index,
            "status": "bound",
            "reason_code": None,
            "matched_chunk_ids": [c.get("chunk_id") for c in matched_chunks],
            "candidate_sources": candidate_sources,
            "selected_chunk_id": chunk.get("chunk_id"),
            "source_key": "|".join(str(x) for x in source["key"]),
            "original": original_meta,
            "final": final_meta,
            "corrected_fields": corrected,
            "disambiguated_by_metadata": disambiguated,
            "body": {"status": "unchanged", "replacements": []},
        }
        final_citations.append(final)
        resolution.append(item_resolution)
        bound_for_body.append({"source_key": item_resolution["source_key"],
                               "chunk": chunk, "citation": final})

    new_body, body_replacements, body_error = _bind_body(body, bound_for_body, kept)
    if body_error:
        for i, replacements in enumerate(body_replacements or []):
            resolution[i]["body"] = {
                "status": "rejected_before_publish",
                "replacements": replacements,
            }
        return BindingResult(False, body_error, resolution=resolution,
                             detail={"reason": "正文出处无法唯一同步"})

    for i, replacements in enumerate(body_replacements or []):
        if replacements:
            resolution[i]["body"] = {"status": "corrected", "replacements": replacements}

    return BindingResult(True, citations=final_citations, resolution=resolution,
                         body=new_body if body is not None else body)
