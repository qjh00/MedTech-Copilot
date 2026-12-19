# -*- coding: utf-8 -*-
"""SVC-GOV 治理编排（T-50/51，FR-G-001/002/003/005）。

职责：
  - 过期检测（FR-G-001）：RULE-VERSION 台账比对，纯程序零模型：
    规则 A「作废仍在库」判定依据=台账状态；规则 B「久未复核」判定依据=生效日期（阈值可配）；
  - 重复检测（FR-G-002，T-51）：资料级文本相似度（字符 3-gram Jaccard，沿 T-40 口径）
    ≥ 阈值（默认 0.8，env MEDTECH_GOV_DUP_THRESHOLD）→ 疑似重复；
  - 冲突检测（FR-G-003，T-51）：片段级——同型号（model_code 同且非空）不同版本片段
    相似度 ≥ 0.35 且双方数值集合不一致 → 冲突嫌疑；纯语义冲突无法由确定性程序识别，
    如实登记为局限，不借模型（负责人裁定 2026-12-10）；
  - 缺失检测（FR-G-004，T-52）：E-01（证据不足）拒答问题语义聚类（向量余弦相似度，
    bge-m3 编码，embed 模块）→ 高频无答案主题清单作缺失线索；补不补知识条目永远
    人工决定（系统不代写）；仅用向量编码，不调用生成模型（负责人裁定 2026-12-10）；
  - 治理清单（FR-G-005）：只读清单（类型/资料/判定依据/建议动作/处理状态）+ 导出；
  - 人工处理留痕（BR-009）：open→processing→done 步留痕（谁/何时/动作/备注），
    **系统永不自动置 done**；
  - 安全边界（BR-008）：本模块对知识库（documents/document_versions/chunks）**只读**，
    作废/修改知识库永远留人工执行，无任何代执行路径。

去重口径（负责人裁定 2026-12-10）：同一问题（evidence.dedupe_key）重复扫描不重复开单，
且不重置已有状态——done 的问题条件仍在时不自动重开，留痕可查。
输出口径（BR-006/008）：检测结果一律为"嫌疑/建议，判定留人工"。
"""
import hashlib
import json
import math
import os
import re
import struct
from datetime import date

from app.ai import embed

DEFAULT_REVIEW_DAYS = 365
DEFAULT_DUP_THRESHOLD = 0.8      # 重复阈值（沿 T-40 近重复口径）
CONFLICT_SIM_FLOOR = 0.35        # 冲突候选相似度下限（低于此不构成"说的是同一件事"）
DEFAULT_GAP_THRESHOLD = 0.7      # 缺失聚类余弦相似度阈值（问题 2 选 A，2026-12-10）
TYPES = ("expired", "duplicate", "conflict", "missing")
IMPLEMENTED_TYPES = ("expired", "duplicate", "conflict", "missing")
VALID_ACTIONS = ("start", "done")

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
# 日期模式（整体剔除，防"2024-03-01"被切成 2024/03/01 三个数值噪声）：
# 2024-03-01 / 2024年3月1日 / 2024-03 / 2024 年 6 月 / 3 月 5 日
_DATE_RES = (
    re.compile(r"\d{4}\s*[-/年.]\s*\d{1,2}\s*[-/月.]\s*\d{1,2}\s*日?"),
    re.compile(r"\d{4}\s*[-/年.]\s*\d{1,2}\s*月?"),
    re.compile(r"\d{1,2}\s*月\s*\d{1,2}\s*日"),
)
_YEAR_RE = re.compile(r"\d{4}")
# 量纲/量词白名单（参数类数值判定，负责人裁定 2026-12-10"只比参数类数值"）。
# 中文单字量词分两类防"词首字误配"（如"档"案、"台"账被误认量词）：
#   可后接名词的量词（个/颗/台……）直接匹配；
#   易混单字（度/档/年……）要求后面不是汉字；
# 字母紧邻的型号/编号字样（A300、ISO13485）单独排除。
_UNIT_MULTI_RE = re.compile(
    r"\s*(℃|°C|N·m|Nm|L/min|kPa|MPa|kV|mV|mA|kHz|MHz|Hz|mm|cm|km|mL|mg|kg"
    r"|kW|ms|min|秒|分钟|小时|个月|英寸|通道|rpm|ppm|lux|dB|Ω|欧|°|%)",
    re.IGNORECASE)
_UNIT_CLASSIFIER_RE = re.compile(r"\s*([个颗枚根台次倍寸])")
_UNIT_AMBIG_RE = re.compile(r"\s*([度级路档天周年])(?![一-鿿])")
_UNIT_AMBIG_LATIN_RE = re.compile(r"\s*([VALgWsNm])(?![A-Za-z])", re.IGNORECASE)
_RANGE_RE = re.compile(r"\s*[至~±]")
_LETTER_BEFORE_RE = re.compile(r"[A-Za-z]$")


class GovError(Exception):
    """治理操作错误：携带错误码与 HTTP 态码，由 API 层渲染统一错误信封。"""

    def __init__(self, code, status, message, detail=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message
        self.detail = detail or {}


def _review_days() -> int:
    """复核周期阈值（天）：MEDTECH_GOV_REVIEW_DAYS 可配，默认 365。"""
    raw = os.environ.get("MEDTECH_GOV_REVIEW_DAYS", "").strip()
    try:
        return int(raw) if raw else DEFAULT_REVIEW_DAYS
    except ValueError:
        return DEFAULT_REVIEW_DAYS


def _dup_threshold() -> float:
    """重复相似度阈值：MEDTECH_GOV_DUP_THRESHOLD 可配，默认 0.8（沿 T-40 口径）。"""
    raw = os.environ.get("MEDTECH_GOV_DUP_THRESHOLD", "").strip()
    try:
        return float(raw) if raw else DEFAULT_DUP_THRESHOLD
    except ValueError:
        return DEFAULT_DUP_THRESHOLD


def _gap_threshold() -> float:
    """缺失聚类相似度阈值：MEDTECH_GOV_GAP_THRESHOLD 可配，默认 0.7。"""
    raw = os.environ.get("MEDTECH_GOV_GAP_THRESHOLD", "").strip()
    try:
        return float(raw) if raw else DEFAULT_GAP_THRESHOLD
    except ValueError:
        return DEFAULT_GAP_THRESHOLD


# ---------- 相似度工具（字符 3-gram Jaccard，与 T-40 近重复口径一致） ----------

def _trigrams(text) -> set:
    t = re.sub(r"\s+", "", text or "")          # 去空白归一化（排版差异不算差异）
    return {t[i:i + 3] for i in range(len(t) - 2)} if len(t) >= 3 else {t}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def text_similarity(a: str, b: str) -> float:
    """字符 3-gram Jaccard 相似度：文本切连续 3 字碎片集合，交集/并集。"""
    return _jaccard(_trigrams(a), _trigrams(b))


def param_tokens(text) -> list:
    """参数类数值 token（冲突比对口径，负责人裁定 2026-12-10：只比参数类数值）。

    剔除：日期整体（年月日成分一并消失）、孤立年份（1900-2100）、型号/编号字样
    （字母紧邻如 A300）、一切裸数值（章节/步骤编号、条款号、行号、页码偏移等
    无数纲数值天然不参与比对）。
    参数类判定（满足其一）：紧邻量纲/量词（℃、N·m、%、个、颗……）；紧邻区间符
    （至/~/±）。"40" 与 "40.0" 后续按 float 归一比对。
    """
    t = text or ""
    for p in _DATE_RES:
        t = p.sub(" ", t)
    out = []
    for m in _NUM_RE.finditer(t):
        tok = m.group(0)
        if _YEAR_RE.fullmatch(tok) and 1900 <= int(tok) <= 2100:
            continue                                   # 孤立年份
        if m.start() > 0 and _LETTER_BEFORE_RE.match(t[:m.start()]):
            continue                                   # 型号/编号字样：A300、ISO13485
        tail = t[m.end():]
        if (_UNIT_MULTI_RE.match(tail) or _UNIT_CLASSIFIER_RE.match(tail)
                or _UNIT_AMBIG_RE.match(tail) or _UNIT_AMBIG_LATIN_RE.match(tail)
                or _RANGE_RE.match(tail)
                or (m.start() > 0 and t[m.start() - 1] == "±")):
            out.append(tok)                            # 参数类数值（紧邻量纲/区间符）
    return out


def param_numbers(text) -> set:
    """参数类数值集合（float 归一，用于冲突比对）。"""
    return {float(x) for x in param_tokens(text)}


def validate_types(types) -> tuple:
    types = tuple(types or ("expired",))
    for t in types:
        if t not in TYPES:
            raise GovError("R-GOV-TYPE", 400, f"未知检测类型：{t}", {"type": t})
        if t not in IMPLEMENTED_TYPES:
            raise GovError("R-GOV-TYPE", 400,
                           f"检测类型 {t} 尚未实现（T-52 扩展）", {"type": t})
    return types


# ---------- 测规则（确定性，纯程序，只读知识库） ----------

def detect_obsolete_in_store(conn) -> list:
    """规则 A：已作废版本的片段仍在知识库（台账状态比对，FR-G-001 收①）。"""
    rows = conn.execute(
        "SELECT v.version_id, v.doc_id, v.rev, v.effective_date, v.status,"
        " d.title, COUNT(c.chunk_id) AS chunk_count"
        " FROM document_versions v"
        " JOIN documents d ON d.doc_id = v.doc_id"
        " JOIN chunks c ON c.version_id = v.version_id"
        " WHERE v.status = 'obsolete'"
        " GROUP BY v.version_id").fetchall()
    out = []
    for r in rows:
        out.append({
            "type": "expired",
            "evidence": {
                "rule": "obsolete_in_store", "version_id": r["version_id"],
                "doc_id": r["doc_id"], "title": r["title"], "rev": r["rev"],
                "status": r["status"], "effective_date": r["effective_date"],
                "chunk_count": r["chunk_count"],
                "dedupe_key": f"obsolete:{r['version_id']}",
            },
            "suggestion": "作废（人工确认后回收作废内容/发更正通知，系统不代执行）",
        })
    return out


def detect_stale_active(conn, review_days=None) -> list:
    """规则 B：生效版本久未复核（判定依据=生效日期；无日期不臆断，跳过）。"""
    review_days = review_days if review_days is not None else _review_days()
    today = date.today()
    rows = conn.execute(
        "SELECT v.version_id, v.doc_id, v.rev, v.effective_date, v.status, d.title"
        " FROM document_versions v"
        " JOIN documents d ON d.doc_id = v.doc_id"
        " WHERE v.status = 'active'").fetchall()
    out = []
    for r in rows:
        eff = r["effective_date"]
        if not eff:
            continue
        try:
            eff_date = date.fromisoformat(str(eff)[:10])
        except ValueError:
            continue
        age = (today - eff_date).days
        if age > review_days:
            out.append({
                "type": "expired",
                "evidence": {
                    "rule": "stale_review", "version_id": r["version_id"],
                    "doc_id": r["doc_id"], "title": r["title"], "rev": r["rev"],
                    "status": r["status"], "effective_date": str(eff),
                    "age_days": age, "review_days": review_days,
                    "dedupe_key": f"stale:{r['version_id']}",
                },
                "suggestion": "更新（人工复核资料时效性）",
            })
    return out


def detect_duplicate(conn, threshold=None) -> list:
    """规则 C：疑似重复（FR-G-002，资料级）——两版本全文相似度 ≥ 阈值。

    每版本全片段拼接 → 字符 3-gram 集合 → 两两 Jaccard；同版本不自比；
    剪枝：两集合大小比 < 阈值时 Jaccard 必然不足阈值，直接跳过。
    """
    threshold = threshold if threshold is not None else _dup_threshold()
    rows = conn.execute(
        "SELECT c.version_id, c.text, v.doc_id, v.rev, d.title"
        " FROM chunks c"
        " JOIN document_versions v ON v.version_id = c.version_id"
        " JOIN documents d ON d.doc_id = v.doc_id"
        " ORDER BY v.version_id, c.chunk_id").fetchall()
    texts, meta = {}, {}
    for r in rows:
        vid = r["version_id"]
        texts[vid] = texts.get(vid, "") + r["text"]
        meta[vid] = (r["doc_id"], r["title"], r["rev"])
    grams = {vid: _trigrams(t) for vid, t in texts.items() if t.strip()}
    out = []
    vids = sorted(grams)
    for i, va in enumerate(vids):
        for vb in vids[i + 1:]:
            ga, gb = grams[va], grams[vb]
            if min(len(ga), len(gb)) / max(len(ga), len(gb)) < threshold:
                continue                                  # 剪枝：相似度上界不足阈值
            sim = _jaccard(ga, gb)
            if sim < threshold:
                continue
            ka, kb = sorted((va, vb))
            doc_a, title_a, rev_a = meta[va]
            doc_b, title_b, rev_b = meta[vb]
            out.append({
                "type": "duplicate",
                "evidence": {
                    "rule": "dup_similar", "dedupe_key": f"dup:{ka}:{kb}",
                    "version_id_a": va, "version_id_b": vb,
                    "doc_id_a": doc_a, "doc_id_b": doc_b,
                    "title_a": title_a, "title_b": title_b,
                    "rev_a": rev_a, "rev_b": rev_b,
                    "similarity": round(sim, 4), "threshold": threshold,
                },
                "suggestion": ("疑似重复（判定留人工）：建议人工核对两份资料内容，"
                               "确认后保留其一、作废另一份（系统不代执行）"),
            })
    return out


# 来源优先级容错关键词映射（负责人裁定 2026-12-10，建议生效方口径，非行业标准）：
# 1=受控正式文件（说明书/manual）> 2=正式发布通告（通告/service_bulletin）> 3=培训材料/FAQ
_SOURCE_PRIORITY = (
    (1, ("说明书", "manual"), "受控正式文件"),
    (2, ("通告", "service_bulletin"), "正式发布通告"),
    (3, ("培训", "training", "faq"), "培训材料/FAQ"),
)


def _source_priority(doc_type):
    """doc_type 容错映射到（优先级, 说明）；映射不到返回 None（不臆断）。"""
    if not doc_type:
        return None
    low = str(doc_type).lower()
    for prio, keys, label in _SOURCE_PRIORITY:
        if any(k.lower() in low for k in keys):
            return (prio, label)
    return None


def _conflict_suggestion(ev) -> str:
    """冲突建议动作：优先级高者为建议生效方；同级/映射不到 → 人工裁决不指名。
    固定附"建议口径（非行业标准），最终裁决留人工"（BR-006/008）。"""
    fixed = "建议口径（非行业标准），最终裁决留人工"
    pa, pb = _source_priority(ev.get("doc_type_a")), _source_priority(ev.get("doc_type_b"))
    if pa and pb and pa[0] != pb[0]:
        win_is_a = pa[0] < pb[0]
        win = pa if win_is_a else pb
        title = ev["title_a"] if win_is_a else ev["title_b"]
        rev = ev["rev_a"] if win_is_a else ev["rev_b"]
        return (f"冲突嫌疑（判定留人工）：建议以《{title}》{rev} 为建议生效口径"
                f"（依据来源优先级：{win[1]}；{fixed}）")
    return f"冲突嫌疑（判定留人工）：来源同级或无法排序，建议人工裁决（{fixed}）"


def detect_conflict(conn) -> list:
    """规则 D：冲突嫌疑（FR-G-003，片段级）——同型号不同版本片段相似且数值不一致。

    候选=不同版本的 chunk 对且两文档 model_code 同且非空；
    判定=相似度 ≥ 0.35 且双方都有参数类数值且参数数值集合不一致
    （数值比对排除编号/日期/年份噪声，见 param_tokens；负责人裁定 2026-12-10）。
    局限（如实登记）：纯语义冲突（无数字口径差异）无法确定性识别，留人工复核。
    """
    rows = conn.execute(
        "SELECT c.chunk_id, c.version_id, c.text,"
        " v.doc_id, v.rev, d.title, d.model_code, d.doc_type"
        " FROM chunks c"
        " JOIN document_versions v ON v.version_id = c.version_id"
        " JOIN documents d ON d.doc_id = v.doc_id"
        " WHERE d.model_code IS NOT NULL AND TRIM(d.model_code) != ''"
        " ORDER BY c.chunk_id").fetchall()
    items = [r for r in rows if param_numbers(r["text"])]   # 双方都要有参数类数值（硬条件）
    out = []
    for i, ra in enumerate(items):
        for rb in items[i + 1:]:
            if ra["version_id"] == rb["version_id"]:
                continue                                  # 同版本不互比
            if ra["model_code"] != rb["model_code"]:
                continue                                  # 只比同型号
            na, nb = param_numbers(ra["text"]), param_numbers(rb["text"])
            if na == nb:
                continue                                  # 数值一致不构成冲突
            ga, gb = _trigrams(ra["text"]), _trigrams(rb["text"])
            if min(len(ga), len(gb)) / max(len(ga), len(gb)) < CONFLICT_SIM_FLOOR:
                continue                                  # 剪枝
            sim = _jaccard(ga, gb)
            if sim < CONFLICT_SIM_FLOOR:
                continue
            ka, kb = sorted((ra["chunk_id"], rb["chunk_id"]))
            ev = {
                "rule": "conflict_numbers", "dedupe_key": f"conflict:{ka}:{kb}",
                "chunk_id_a": ra["chunk_id"], "chunk_id_b": rb["chunk_id"],
                "version_id_a": ra["version_id"], "version_id_b": rb["version_id"],
                "doc_id_a": ra["doc_id"], "doc_id_b": rb["doc_id"],
                "title_a": ra["title"], "title_b": rb["title"],
                "rev_a": ra["rev"], "rev_b": rb["rev"],
                "doc_type_a": ra["doc_type"], "doc_type_b": rb["doc_type"],
                "model_code": ra["model_code"],
                "similarity": round(sim, 4),
                "numbers_a": sorted(set(param_tokens(ra["text"]))),
                "numbers_b": sorted(set(param_tokens(rb["text"]))),
            }
            out.append({"type": "conflict", "evidence": ev,
                        "suggestion": _conflict_suggestion(ev)})
    return out


# ---------- 缺失检测（FR-G-004，T-52） ----------

def _norm_question(q) -> str:
    """问题归一化（去空白/常见标点、小写）——仅用于 dedupe_key 指纹，排版差异不算差异。"""
    t = (q or "").lower()
    return re.sub(r"[\s，。！？、,.!?;；:：'\"“”‘’（）()《》〈〉\[\]【】\-_/]+", "", t)


def _vec_of(blob) -> tuple:
    """向量字节串（embed float32 格式）→ 浮点元组；兼容直接给浮点序列的实现。"""
    if isinstance(blob, (bytes, bytearray)):
        return struct.unpack(f"{len(blob) // 4}f", blob)
    return tuple(float(x) for x in blob)


def _cosine(a: tuple, b: tuple) -> float:
    """余弦相似度（向量夹角余弦，-1~1，语义越相近越接近 1）。"""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def detect_knowledge_gap(conn, threshold=None) -> list:
    """规则 E：知识缺失线索（FR-G-004，TD-08）——E-01 拒答问题语义聚类。

    口径（产品负责人裁定 2026-12-10）：
      - 仅 E-01（证据不足）拒答计入（问题 1 选 A）——红线（E-02）/版本（E-03）/
        故障（E-10）/输入不合法不是知识缺失，不计；
      - 相似度 = 问题向量余弦（问题 2 选 A，bge-m3 编码），分组 = 贪心代表制：
        簇代表 = 最早成员，新问题与代表相似度 ≥ 阈值归同簇，否则新开簇；
      - evidence 为开单时快照，新拒答归同簇不刷新（问题 3，与 T-51 去重裁定一致）；
      - 输出为缺失线索，补不补知识条目永远人工决定（系统不代写，BR-008）。
    数据来源：audit_logs 问答运行记录（T-23），本模块只读。
    """
    threshold = threshold if threshold is not None else _gap_threshold()
    rows = conn.execute(
        "SELECT audit_id, created_at, detail_json FROM audit_logs"
        " WHERE entity_type = 'chat_message' AND action = 'query'"
        " ORDER BY audit_id").fetchall()
    items = []
    for r in rows:
        d = json.loads(r["detail_json"] or "{}")
        if d.get("ok") or d.get("refusal_category") != "E-01":
            continue
        q = (d.get("question") or "").strip()
        if not q:
            continue
        items.append({
            "question": q, "audit_id": r["audit_id"],
            # 消息标识沿 record_run 格式 r-<日期>-<审计行号>；溯源以尾号为准（load_run 按尾号定位）
            "run_id": f"r-{str(r['created_at'])[:10]}-{r['audit_id']:04d}",
        })
    if not items:
        return []
    try:
        blobs = embed.embed_texts([it["question"] for it in items])
    except embed.EmbedError as exc:
        raise GovError("R-GOV-EMBED", 500,
                       f"向量模型不可用，缺失聚类无法执行：{exc}") from exc

    clusters = []                       # 贪心代表制：每簇 {vec, members}
    for it, blob in zip(items, blobs):
        v = _vec_of(blob)
        best, best_sim = None, -1.0
        for c in clusters:
            s = _cosine(v, c["vec"])
            if s > best_sim:
                best, best_sim = c, s
        if best is not None and best_sim >= threshold:
            best["members"].append(it)
        else:
            clusters.append({"vec": v, "members": [it]})

    out = []
    for c in clusters:
        members = c["members"]
        leader = members[0]             # 簇代表=最早成员（运行记录只追加，代表稳定）
        n = len(members)
        out.append({
            "type": "missing",
            "evidence": {
                "rule": "gap_cluster",
                "dedupe_key": f"missing:{hashlib.md5(_norm_question(leader['question']).encode('utf-8')).hexdigest()[:12]}",
                "leader_question": leader["question"],
                "questions": [m["question"] for m in members],
                "run_ids": [m["run_id"] for m in members],
                "audit_ids": [m["audit_id"] for m in members],
                "count": n,
                "threshold": threshold,
                "refusal_category": "E-01",
            },
            "suggestion": (f"知识缺失线索（判定留人工）：高频无答案主题"
                           f"（E-01 拒答 {n} 次），建议人工评估是否补充知识条目（系统不代写）"),
        })
    return out


# ---------- 清单 ----------

def _basis(evidence) -> str:
    """判定依据文案（FR-G-001/002/003：注明台账状态/生效日期/相似度/数值差异）。"""
    rule = evidence.get("rule")
    if rule == "obsolete_in_store":
        return (f"台账状态：已作废（{evidence.get('rev')}，"
                f"生效日期 {evidence.get('effective_date') or '未记录'}），"
                f"内容仍在库（{evidence.get('chunk_count')} 片段）")
    if rule == "dup_similar":
        return (f"文本相似度 {evidence.get('similarity')}（字符 3-gram Jaccard，"
                f"阈值 {evidence.get('threshold')}）≥ 阈值，疑似重复，判定留人工")
    if rule == "conflict_numbers":
        return (f"同型号（{evidence.get('model_code')}）相似片段参数数值不一致："
                f"{evidence.get('numbers_a')} vs {evidence.get('numbers_b')}"
                f"（相似度 {evidence.get('similarity')}），冲突嫌疑，判定留人工")
    if rule == "gap_cluster":
        return (f"无答案问题聚类（E-01 拒答 {evidence.get('count')} 次）："
                f"{evidence.get('leader_question')}"
                f"（向量余弦相似度 ≥ 阈值 {evidence.get('threshold')} 归组，"
                "消息标识 run_ids 可溯源）")
    return (f"生效日期：{evidence.get('effective_date')}，"
            f"距今 {evidence.get('age_days')} 天未复核"
            f"（阈值 {evidence.get('review_days')} 天）")


def _row_to_issue(row) -> dict:
    evidence = json.loads(row["evidence_json"] or "{}")
    if evidence.get("rule") == "gap_cluster":
        resource = f"问题：{evidence.get('leader_question', '')}"
    elif evidence.get("title_a"):
        resource = (f"{evidence.get('title_a', '')} {evidence.get('rev_a', '')} ↔ "
                    f"{evidence.get('title_b', '')} {evidence.get('rev_b', '')}")
    else:
        resource = f"{evidence.get('title', '')} {evidence.get('rev', '')}".strip()
    return {
        "issue_id": row["issue_id"],
        "type": row["type"],
        "evidence": evidence,
        "resource": resource.strip(),
        "basis": _basis(evidence),
        "suggestion": row["suggestion"],
        "status": row["status"],
        "handler": row["handler"],
        "handled_at": row["handled_at"],
        "created_at": row["created_at"],
    }


def list_issues(conn, type=None, status=None) -> list:
    sql = "SELECT * FROM governance_issues WHERE 1=1"
    args = []
    if type:
        sql += " AND type = ?"
        args.append(type)
    if status:
        sql += " AND status = ?"
        args.append(status)
    sql += " ORDER BY issue_id"
    return [_row_to_issue(r) for r in conn.execute(sql, args).fetchall()]


def export_issues(conn, type=None, status=None) -> dict:
    issues = list_issues(conn, type=type, status=status)
    exported_at = conn.execute("SELECT datetime('now') AS t").fetchone()["t"]
    return {"exported_at": exported_at, "count": len(issues), "issues": issues}


# ---------- 扫描与处理 ----------

def run_scan(conn, types=("expired",), actor="admin", task_id=None,
             review_days=None) -> dict:
    """运行检测：只读比对 → 清单登记（按 dedupe_key 去重）→ 扫描留痕。

    零生成模型调用；missing 聚类仅用向量编码（bge-m3 本地，embed 模块）。"""
    types = validate_types(types)
    found = []
    if "expired" in types:
        found += detect_obsolete_in_store(conn) + detect_stale_active(conn, review_days)
    if "duplicate" in types:
        found += detect_duplicate(conn)
    if "conflict" in types:
        found += detect_conflict(conn)
    if "missing" in types:
        found += detect_knowledge_gap(conn)

    new, existing = [], []
    for issue in found:
        ev = issue["evidence"]
        row = conn.execute(
            "SELECT issue_id, status FROM governance_issues"
            " WHERE type = ? AND json_extract(evidence_json, '$.dedupe_key') = ?",
            (issue["type"], ev.get("dedupe_key"))).fetchone()
        if row is None and ev.get("version_id") is not None and ev.get("rule"):
            # 存量行兼容（T-50 时代证据无 dedupe_key）：回退用 rule+version_id 匹配，
            # 防证据字段演进导致同一问题被重复开单（2026-12-10 冒烟回归）
            row = conn.execute(
                "SELECT issue_id, status FROM governance_issues"
                " WHERE type = ? AND json_extract(evidence_json, '$.dedupe_key') IS NULL"
                " AND json_extract(evidence_json, '$.rule') = ?"
                " AND json_extract(evidence_json, '$.version_id') = ?",
                (issue["type"], ev["rule"], ev["version_id"])).fetchone()
        if row is not None:
            existing.append({**issue, "issue_id": row["issue_id"],
                             "status": row["status"]})
            continue
        cur = conn.execute(
            "INSERT INTO governance_issues (type, evidence_json, suggestion)"
            " VALUES (?,?,?)",
            (issue["type"], json.dumps(ev, ensure_ascii=False), issue["suggestion"]))
        new.append({**issue, "issue_id": cur.lastrowid, "status": "open"})

    audit_id = _audit(conn, "governance_scan", task_id or 0, "gov_scan", actor,
                      {"types": list(types), "found": len(found),
                       "new": len(new), "existing": len(existing)})
    conn.commit()
    return {"scan_id": task_id, "found": len(found), "new": len(new),
            "existing": len(existing), "issues": new + existing,
            "audit_id": audit_id}


def handle_issue(conn, issue_id, action, note=None, actor="admin") -> dict:
    """人工处理动作（BR-009）：open→processing→done 步留痕；系统不代执行知识库变更。"""
    if action not in VALID_ACTIONS:
        raise GovError("R-GOV-ACTION", 400,
                       f"action 仅支持 {'/'.join(VALID_ACTIONS)}：{action!r}",
                       {"action": action})
    row = conn.execute("SELECT * FROM governance_issues WHERE issue_id = ?",
                       (issue_id,)).fetchone()
    if row is None:
        raise GovError("GOV-NOT-FOUND", 404, f"治理问题不存在：{issue_id}",
                       {"issue_id": issue_id})

    cur_status = row["status"]
    if action == "start":
        if cur_status != "open":
            raise GovError("R-GOV-STATE", 409,
                           f"当前状态 {cur_status} 不可开始处理（仅 open 可 start）",
                           {"status": cur_status})
        new_status = "processing"
    else:  # done
        if cur_status != "processing":
            raise GovError("R-GOV-STATE", 409,
                           ("仅 processing 可完成，请先开始处理"
                            if cur_status == "open" else
                            f"当前状态 {cur_status} 不可再完成（done 为终态）"),
                           {"status": cur_status})
        new_status = "done"

    conn.execute(
        "UPDATE governance_issues SET status = ?, handler = ?,"
        " handled_at = datetime('now') WHERE issue_id = ?",
        (new_status, actor, issue_id))
    audit_id = _audit(conn, "governance_issue", issue_id, "gov_handle", actor,
                      {"action": action, "note": note,
                       "from_status": cur_status, "to_status": new_status})
    conn.commit()
    updated = conn.execute("SELECT * FROM governance_issues WHERE issue_id = ?",
                           (issue_id,)).fetchone()
    return {"audit_id": audit_id, "issue": _row_to_issue(updated)}


def _audit(conn, entity_type, entity_id, action, actor, detail) -> int:
    cur = conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES (?,?,?,?,?)",
        (entity_type, entity_id, action, actor,
         json.dumps(detail, ensure_ascii=False)))
    return cur.lastrowid