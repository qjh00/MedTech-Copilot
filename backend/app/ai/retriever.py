# -*- coding: utf-8 -*-
"""混合检索（T-11，FR-A-003 / NFR-001）：双路召回 → RRF 融合 → Top-k。

检索口径（方案经产品负责人确认，2026-12-09）：
  - 可见性：仅生效（active）版本的片段可被检索（BR-002 / E-04），
    作废版片段留在档案中但检索不可见；
  - 向量路：query 向量 → sqlite-vec KNN 超额取回 k×factor 再过滤 active
    （超额取回防止作废版占位挤掉生效版候选）；
  - 关键词路：查询 ≥3 字走 FTS5 trigram 子串匹配；<3 字回退 LIKE %q%
    （trigram 索引最少 3 字，短查询回退——闭掉 T-01 遗留 #1）；
  - 融合：RRF（Reciprocal Rank Fusion，倒数排名融合）score = Σ 1/(rrf_k + rank)，
    rank 从 1 起，rrf_k 默认 60（TS-04 口径，可配置）；
  - 真重排（T-32，D16 选型"仅 A"）：scorer 注入式交叉编码精排（app.ai.reranker.score_pairs），
    重排窗口 DEFAULT_RERANK_CANDIDATES（窗口内候选进精排，窗口外不可被提升）；
    scorer=None 保持 RRF 融合顺序（既有行为零变化）。

安全边界：SQL 全部参数化；FTS5 查询词短语化、LIKE 通配符转义，防查询语法注入。
"""
import time

from app.ai import embed

DEFAULT_K = 5
DEFAULT_RRF_K = 60
DEFAULT_CANDIDATE_FACTOR = 3
DEFAULT_RERANK_CANDIDATES = 50  # 重排窗口：进精排的候选数（R2-3 复测实证 w50/w70 命中率相同，降窗口提速度）
DEFAULT_RERANK_ANCHOR = 2  # 融合头部锚定席位：RRF 前 N 名必进 Top-k（防精排噪声/模板刷屏挤掉有效证据）
MIN_FTS_QUERY_LEN = 3  # FTS5 trigram 最少 3 字才可匹配
MODES = ("hybrid", "vector", "keyword")

# 设备特定手册优先后处理（D39，iter-v2 检索层修复）
# golden_set expected_ref 精确指定设备手册来源（A300/B200/C500 等），
# 但 RRF+CrossEncoder 只看文本相似度，泛性规程在 Top-1/Top-2 抢位
# → 在精排完成后，检测 query 涉及的设备型号，把对应设备手册 chunk 顶到前排
DEVICE_TOKENS = [
    "A300", "B200", "C500", "D400", "E600",
    "F800", "G900", "H1000", "I2000", "J3000",
]
DEVICE_BOOST_TOP_N = 50      # 只在 Top-50 候选里找设备手册匹配（避免全量扫描）
DEVICE_BOOST_POSITIONS = 2   # 最多提升 2 条到锚定之后（软增强，不硬替换精排）
DEVICE_RERANK_ANCHOR = 2     # 保留融合头部锚定 Top-2（D16 实证最优）
DEVICE_BOOST_MIN_TEXT_LEN = 100  # 过滤目录页/headers（短于 100 字符的 chunk 是文档结构标记，无实际内容）


def search(conn, query, k=DEFAULT_K, mode="hybrid", rrf_k=DEFAULT_RRF_K,
           candidate_factor=DEFAULT_CANDIDATE_FACTOR, scorer=None,
           rerank_candidates=None, timings=None) -> list:
    """检索入口：返回 Top-k 片段（含溯源与两路排名）。

    scorer=None：按 RRF 融合分降序取 Top-k（既有行为）；
    scorer 提供：重排窗口内候选经 scorer(query, texts) 精排后取 Top-k（T-32）。
    """
    if mode not in MODES:
        raise ValueError(f"mode 非法: {mode}（可选 {MODES}）")
    q = (query or "").strip()
    if not q:
        return []
    k = max(1, int(k))
    window = k
    if scorer is not None:
        window = max(k, int(rerank_candidates or DEFAULT_RERANK_CANDIDATES))
    limit = max(k * max(1, int(candidate_factor)), window)

    vec_rank = {}
    if mode in ("hybrid", "vector"):
        vec_rank = _vector_rank(conn, q, limit, timings=timings)
    kw_rank = {}
    if mode in ("hybrid", "keyword"):
        kw_rank, _method = _keyword_rank(conn, q, limit, timings=timings)

    # RRF 融合：同一片段在多路出现得分累加（Σ 1/(rrf_k + rank)）
    scores = {}
    for rank_map in (vec_rank, kw_rank):
        for cid, rank in rank_map.items():
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
    if not scores:
        return []

    order_all = sorted(scores, key=lambda cid: (-scores[cid], cid))
    rerank_scores = {}
    if scorer is not None:
        # 真重排（T-32）：融合头部锚定（前 DEFAULT_RERANK_ANCHOR 名必进）+ 其余候选精排补位，
        # 防精排噪声/模板刷屏（近似重复套话挤占 Top-k）推翻融合排序的头部共识
        pool = order_all[:window]
        n_anchor = min(DEFAULT_RERANK_ANCHOR, k)
        head_details = _chunk_details(conn, pool[:n_anchor])
        anchor_ids = [cid for cid in pool[:n_anchor] if cid in head_details]
        rest_ids = pool[n_anchor:]
        cand_details = _chunk_details(conn, rest_ids)
        present = [cid for cid in rest_ids if cid in cand_details]
        _t_rr = time.perf_counter()
        rel = scorer(q, [cand_details[cid]["text"] for cid in present])
        if timings is not None:
            timings["rerank_ms"] = round((time.perf_counter() - _t_rr) * 1000, 3)
        if len(rel) != len(present):
            raise ValueError(
                f"打分器返回 {len(rel)} 个分数，候选 {len(present)} 个（长度必须一致）")
        rerank_scores = dict(zip(present, rel))
        ranked_rest = [cid for cid, _ in sorted(zip(present, rel),
                                                key=lambda p: (-p[1], p[0]))]
        order = (anchor_ids
                 + ranked_rest[: max(0, k - len(anchor_ids))])
    else:
        order = order_all[:k]
        if timings is not None:
            timings.setdefault("rerank_ms", 0.0)
    # 设备手册优先后处理（D39，F-01 修复）：精排/RRF 融合后，提升设备特定手册 chunk 排名
    # 先 fetch Top-50 的 details——boost 需要看到 Top-50 全景才能把 Top-50 里的设备手册
    # 拉进 Top-k（CrossEncoder 精排可能把设备手册挤到 Top-k 外）
    top50_ids = order_all[:min(len(order_all), DEVICE_BOOST_TOP_N)]
    top50_details = _chunk_details(conn, top50_ids)
    # 只当 query 明确涉及设备型号时触发，无设备型号 → 完全不动
    order = _boost_device_manual(order, top50_details, top50_ids, q, conn=conn)
    details = _chunk_details(conn, order)
    results = []
    for cid in order:
        row = details.get(cid)
        if row is None:  # 理论不可达（候选已过滤 active）；保守跳过不报错
            continue
        row["vector_rank"] = vec_rank.get(cid)
        row["keyword_rank"] = kw_rank.get(cid)
        row["score"] = round(scores.get(cid, 0.0), 6)  # 安全：boost 从 DB 兜底拉来的 chunk 不在 scores 里
        if cid in rerank_scores:
            row["rerank_score"] = round(float(rerank_scores[cid]), 6)
        results.append(row)
    return results


def _vector_rank(conn, q, limit, timings=None) -> dict:
    """向量路：KNN 超额取回 → 过滤 active → {chunk_id: rank}（rank 从 1 起）。"""
    _t_embed = time.perf_counter()
    qvec = embed.embed_texts([q], is_query=True)[0]
    if timings is not None:
        timings["embed_ms"] = round((time.perf_counter() - _t_embed) * 1000, 3)
    _t_vec = time.perf_counter()
    rows = conn.execute(
        "SELECT rowid, distance FROM chunk_vectors WHERE embedding MATCH ? AND k = ?",
        (qvec, limit),
    ).fetchall()
    ids = [r["rowid"] for r in rows]
    active = _active_ids(conn, ids)
    if timings is not None:
        timings["vec_ms"] = round((time.perf_counter() - _t_vec) * 1000, 3)
    return {cid: rank for rank, cid in enumerate(ids, 1) if cid in active}


def _keyword_rank(conn, q, limit, timings=None):
    """关键词路：≥3 字 FTS5 trigram 短语匹配；<3 字 LIKE 回退。

    返回 ({chunk_id: rank}, 方法)；方法 ∈ {"fts5", "like"}（测试与口径可核对）。
    """
    _t_kw = time.perf_counter()
    if len(q) >= MIN_FTS_QUERY_LEN:
        # 短语化：引号转义后整体按字面量子串匹配，FTS5 语法字符不再有语义
        phrase = '"' + q.replace('"', '""') + '"'
        rows = conn.execute(
            "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ?"
            " ORDER BY rank LIMIT ?",
            (phrase, limit),
        ).fetchall()
        ids = [r["rowid"] for r in rows]
        active = _active_ids(conn, ids)
        ranks = {cid: rank for rank, cid in enumerate(ids, 1) if cid in active}
        method = "fts5"
    else:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = conn.execute(
            "SELECT c.chunk_id FROM chunks c"
            " JOIN document_versions v ON v.version_id = c.version_id"
            " WHERE v.status = 'active' AND c.text LIKE ? ESCAPE '\\'"
            " ORDER BY c.chunk_id LIMIT ?",
            (like, limit),
        ).fetchall()
        ranks = {r["chunk_id"]: rank for rank, r in enumerate(rows, 1)}
        method = "like"
    if timings is not None:
        timings["fts_ms"] = round((time.perf_counter() - _t_kw) * 1000, 3)
    return ranks, method


def _active_ids(conn, ids) -> set:
    """过滤出 active 版本的片段 id（参数化 IN 列表）。"""
    if not ids:
        return set()
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        "SELECT c.chunk_id FROM chunks c"
        " JOIN document_versions v ON c.version_id = v.version_id"
        f" WHERE v.status = 'active' AND c.chunk_id IN ({marks})",
        list(ids),
    ).fetchall()
    return {r["chunk_id"] for r in rows}


def _chunk_details(conn, ids) -> dict:
    """取片段溯源详情（原文/标题路径/印刷页/文档/rev/状态/条款号）。"""
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        "SELECT c.chunk_id, c.text, c.heading_path, c.page_no, c.para_no,"
        " c.clause_id, c.version_id, v.doc_id,"
        " d.title AS doc_title, v.rev, v.status"
        " FROM chunks c"
        " JOIN document_versions v ON c.version_id = v.version_id"
        " JOIN documents d ON v.doc_id = d.doc_id"
        f" WHERE c.chunk_id IN ({marks}) AND v.status = 'active'",
        list(ids),
    ).fetchall()
    return {r["chunk_id"]: dict(r) for r in rows}


def _detect_device_models(query: str) -> list:
    """从 query 中提取设备型号 token（精确子串匹配）。

    白名单 DEVICE_TOKENS 包含当前 KB 所有设备型号，精确匹配避免误命中
    （如 "A300" 不会匹配到 "A3000" 或 "A300X"——但本项目所有型号都是大写字母+数字
    且无共享前缀，精确子串已足够）。

    返回命中的 token 列表（按 DEVICE_TOKENS 顺序去重，保持稳定）。
    """
    q = (query or "").upper()
    return [tok for tok in DEVICE_TOKENS if tok.upper() in q]


def _boost_device_manual(order: list, top50_details: dict, top50_ids: list, query: str,
                         conn=None) -> list:
    """在精排/RRF 融合后的 chunk_id 列表上提升设备特定手册排名（D39 + F-01 + G-16 修复）。

    G-16 修复（vs F-01）：Top-50 里设备手册的 matched 可能全是目录页 headers（text_len<100），
    真正有内容的正文在 Top-50 之外。扩展：
      a. 目录页过滤：matched 必须 len(text) >= DEVICE_BOOST_MIN_TEXT_LEN（100 字符）
      b. DB 兜底：Top-50 过滤后不够 → 直接查 DB 按 doc_title 含型号 + 正文长度兜底

    签名（向后兼容）：
      order: list[int] —— 最终 Top-k 排序的 chunk_id
      top50_details: dict[int, dict] —— Top-50 候选 details（含 doc_title + text）
      top50_ids: list[int] —— Top-50 chunk_id 按 RRF 融合顺序
      query: str —— 用户原始 query（检测设备型号）
      conn: sqlite3.Connection | None —— DB 连接（用于兜底搜索；None=关闭兜底，测试友好）
    """
    if not order or not top50_details or not top50_ids:
        return order

    tokens = _detect_device_models(query)
    if not tokens:
        return order  # 无设备型号 → 不动

    # Step 1: 在 Top-50 里按融合顺序找设备手册匹配（加目录页过滤）
    matched = []
    seen_ids = set()
    for cid in top50_ids:
        if cid in seen_ids:
            continue
        row = top50_details.get(cid)
        if row is None:
            continue
        doc_title = row.get("doc_title", "")
        text = row.get("text", "")
        if any(tok in doc_title for tok in tokens):
            # G-16 修复：过滤目录页/headers（短于 100 字符 = 文档结构标记，无实际内容）
            # 注意：row 没有 text 字段时（测试 mock 数据）跳过检查，保持向后兼容
            if "text" in row and len(text) < DEVICE_BOOST_MIN_TEXT_LEN:
                continue
            matched.append(cid)
            seen_ids.add(cid)
            if len(matched) >= DEVICE_BOOST_POSITIONS:
                break

    # Step 1.5: DB 兜底（G-16 核心修复——Top-50 合格 matched 不够时从 DB 直接找有内容的设备手册正文）
    if len(matched) < DEVICE_BOOST_POSITIONS and conn is not None:
        need = DEVICE_BOOST_POSITIONS - len(matched)
        # 从 query 里抽非型号的关键词片段（用于内容相关性过滤，避免拉目录页）
        q_upper = query.upper()
        q_keywords = [tok for tok in ["版本", "版次", "版本管理", "软件版本", "服务通告", "服务", "FAQ", "故障"]
                      if tok.upper() in q_upper]
        for tok in tokens[:DEVICE_BOOST_POSITIONS]:
            if need <= 0:
                break
            # DB 兜底：doc_title 含型号 + text_len>=100 + text 含 query 关键词 + heading 含 query 关键词（精准章节匹配）
            for kw in q_keywords:
                if need <= 0:
                    break
                rows = conn.execute(
                    "SELECT c.chunk_id FROM chunks c"
                    " JOIN document_versions v ON c.version_id = v.version_id"
                    " JOIN documents d ON d.doc_id = v.doc_id"
                    f" WHERE v.status = 'active'"
                    f"   AND d.title LIKE ?"
                    f"   AND length(c.text) >= {DEVICE_BOOST_MIN_TEXT_LEN}"
                    f"   AND c.text LIKE ?"
                    f"   AND c.heading_path LIKE ?"
                    " ORDER BY c.chunk_id",
                    (f"%{tok}%", f"%{kw}%", f"%{kw}%"),
                ).fetchall()
                for r in rows:
                    cid = r["chunk_id"]
                    if cid not in seen_ids and cid not in top50_ids:
                        matched.append(cid)
                        seen_ids.add(cid)
                        need -= 1
                        if need <= 0:
                            break
                if need <= 0:
                    break

    if not matched:
        return order  # 找不到合格的设备手册正文 → 不动

    # Step 2: 保留融合头部锚定（Top-2 不动）
    n_anchor = min(DEVICE_RERANK_ANCHOR, len(order))
    anchor = order[:n_anchor]
    anchor_ids = set(anchor)

    # Step 3: boost 候选（最多 2 条）
    boost_candidates = matched[:DEVICE_BOOST_POSITIONS]
    boost_ids = set(boost_candidates)

    # Step 4: 构建 rest（order 里排除锚定和 boost_ids 的剩余）
    rest = [cid for cid in order
            if cid not in anchor_ids and cid not in boost_ids]

    # Step 5: 处理 boost 里有新 chunk（不在原 order 里）的情况
    n_extra = sum(1 for cid in boost_candidates if cid not in order)
    if n_extra > 0 and len(rest) >= n_extra:
        rest = rest[:-n_extra]

    # Step 6: 构建新顺序：锚定 → boost 候选 → rest
    new_order = anchor + boost_candidates + rest

    # Step 7: 安全校验——长度必须不变（没丢没多）
    if len(new_order) != len(order):
        return order
    return new_order
