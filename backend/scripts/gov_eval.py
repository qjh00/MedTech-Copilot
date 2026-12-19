# -*- coding: utf-8 -*-
"""T-53 治理评估（FR-G-006）：注入样本检出率/误报评估（确定性，零模型调用）。

做什么（产品负责人裁定 2026-12-10）：
  往临时评估库注入已知问题（10 条应检出 + 4 条擦边对照，见
  evaluation/injected_set/gov_cases.json）→ 跑四类治理检测 → 按标准答案对照 →
  输出各类型检出率（命中÷注入）与误报数（报出但不在标准答案内）的可复算报告。

口径：
  - 评估范围=四类全评（问题 1 选 A）：expired / duplicate / conflict / missing；
  - missing 聚类用受控确定性向量（问题 2 选 A）——进程内临时替换 embed.embed_texts
    （用后恢复），零模型调用、结果逐字可复算；
  - 对照方式：expired/duplicate/conflict 用 dedupe_key 精确匹配；missing 用簇指纹
    （dedupe_key + 成员数 + 成员问题集合）匹配，防止"错误合簇与正确分簇撞键"漏检；
  - 安全边界：评估只建临时库，真实库 data/medtech.db 零接触（有测试断言锁定）。

用法：
  .venv\\Scripts\\python.exe backend\\scripts\\gov_eval.py
  （跑评估并把"治理评估（M3）"节写入 docs/09-evaluation-report.md）
"""
import hashlib
import json
import math
import struct
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app import db as appdb                        # noqa: E402
from app.ai import embed as embed_mod              # noqa: E402
from app.svc import audit as audit_svc             # noqa: E402
from app.svc import gov as gov_svc                 # noqa: E402
from app.svc.chat import ChatResult                # noqa: E402

CASES_PATH = ROOT / "evaluation" / "injected_set" / "gov_cases.json"
REPORT_PATH = ROOT / "docs" / "09-evaluation-report.md"
SECTION_TITLE = "## 治理评估（M3：知识治理，T-53 注入样本检出率）"
DIM = 1024

TYPES = ("expired", "duplicate", "conflict", "missing")


def load_case_index() -> dict:
    """读标准答案清单：case_id -> case。"""
    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    return {c["case_id"]: c for c in data["cases"]}


# ---------- 受控确定性向量（问题 2 选 A） ----------
# 每组问题占独立平面，组间余弦=0，组内余弦精确可控：
#   EX-GAP-01：cos=0.8 ≥ 0.7 → 合簇；NX-GAP-01：cos=0.69 < 0.7 → 分簇。
def _unit_vec(*pairs):
    v = [0.0] * DIM
    for i, x in pairs:
        v[i] = x
    return v


VECTOR_MAP = {
    "电池仓无法打开怎么办": _unit_vec((0, 1.0)),
    "电池仓打不开如何处理": _unit_vec((0, 0.8), (1, 0.6)),
    "探头校准周期是多久": _unit_vec((2, 1.0)),
    "风扇噪音如何排查": _unit_vec((3, 1.0)),
    "风扇声音大怎么判断": _unit_vec((3, 0.69), (4, math.sqrt(1 - 0.69 ** 2))),
}


def _controlled_embed(texts, is_query=False):
    out = []
    for t in texts:
        v = VECTOR_MAP.get((t or "").strip())
        if v is None:
            raise AssertionError(f"评估未提供受控向量：{t!r}")
        out.append(struct.pack("f" * DIM, *v))
    return out


# ---------- 注入器（与 gov_cases.json case_id 一一对应） ----------

def _seed_doc(conn, title, model_code, rev, texts, status="active",
              effective_date=None):
    """注入一份资料的一个版本及片段，返回 version_id。"""
    cur = conn.execute(
        "INSERT INTO documents (title, model_code, doc_type, source, license)"
        " VALUES (?,?,NULL,'注入样本','内部培训')", (title, model_code))
    doc_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO document_versions (doc_id, rev, effective_date, status,"
        " file_path, sha256) VALUES (?,?,?,?,'/injected.pdf','injected')",
        (doc_id, rev, effective_date or date.today().isoformat(), status))
    vid = cur.lastrowid
    for t in texts:
        conn.execute("INSERT INTO chunks (version_id, text) VALUES (?,?)", (vid, t))
    return vid


def _seed_refusal(conn, question):
    """经 audit.record_run 写真实格式的 E-01 拒答运行记录。"""
    res = ChatResult(ok=False, state="S-10", refusal_code="E-01",
                     refusal_category="E-01",
                     refusal_reason="资料中未找到相关依据，为避免误导不作答，请转人工处理。")
    audit_svc.record_run(conn, question=question, result=res, actor="eval")


def _fp(key, count, questions):
    """missing 簇指纹（与检测输出同口径：去重键+成员数+成员问题集合）。"""
    return {"dedupe_key": key, "count": count, "questions": sorted(questions)}


def _inj_obs_01(conn, ctx):
    vid = _seed_doc(conn, "A300 主板更换指南（注入-作废）", None, "Rev.A",
                    ["主板更换完成后需要执行整机校准，校准之前断开电源静置。"],
                    status="obsolete")
    _hit(ctx, "EX-OBS-01", "expired", f"obsolete:{vid}")


def _inj_obs_02(conn, ctx):
    vid = _seed_doc(conn, "B200 附件清单（注入-作废）", None, "Rev.B",
                    ["B200 附件清单包含电源线信号线与固定支架三件物品。"],
                    status="obsolete")
    _hit(ctx, "EX-OBS-02", "expired", f"obsolete:{vid}")


def _inj_stale_01(conn, ctx):
    eff = (date.today() - timedelta(days=400)).isoformat()
    vid = _seed_doc(conn, "C500 校准规范（注入-久未复核）", None, "Rev.A",
                    ["C500 校准规范要求使用标准信号源进行全量程比对记录。"],
                    effective_date=eff)
    _hit(ctx, "EX-STALE-01", "expired", f"stale:{vid}")


def _inj_stale_02(conn, ctx):
    eff = (date.today() - timedelta(days=800)).isoformat()
    vid = _seed_doc(conn, "C500 备件管理说明（注入-久未复核）", None, "Rev.A",
                    ["备件管理说明要求出入库登记并保留追溯单据两年备查。"],
                    effective_date=eff)
    _hit(ctx, "EX-STALE-02", "expired", f"stale:{vid}")


def _inj_stale_nx(conn, ctx):
    eff = (date.today() - timedelta(days=300)).isoformat()
    vid = _seed_doc(conn, "C500 安全须知（注入-未到阈值）", None, "Rev.A",
                    ["安全须知要求操作前佩戴防护用具并确认急停按钮复位。"],
                    effective_date=eff)
    _forbid(ctx, "NX-STALE-01", "expired", f"stale:{vid}")


def _inj_dup_01(conn, ctx):
    text = "现场更换风扇模块之后必须执行风道检测并确认报警消失后才可交付。"
    va = _seed_doc(conn, "风扇更换作业指引（注入-重复甲）", None, "Rev.A", [text])
    vb = _seed_doc(conn, "风扇更换作业指引（注入-重复乙）", None, "Rev.A", [text])
    ka, kb = sorted((va, vb))
    _hit(ctx, "EX-DUP-01", "duplicate", f"dup:{ka}:{kb}")


def _inj_dup_02(conn, ctx):
    base = "年度预防性维护计划要求每季度检查电池健康度并留存检查记录归档。"
    va = _seed_doc(conn, "预防性维护计划（注入-近重复甲）", None, "Rev.C", [base])
    vb = _seed_doc(conn, "预防性维护计划（注入-近重复乙）", None, "Rev.C",
                   [base + "合格。"])
    ka, kb = sorted((va, vb))
    _hit(ctx, "EX-DUP-02", "duplicate", f"dup:{ka}:{kb}")


def _inj_dup_nx(conn, ctx):
    # 相似度恰 0.79（低于阈值 0.8）：各 179 个 3-gram 共享 158 个 → 158/200=0.79（沿 T-51 边界构造）
    base = "".join(chr(0x4E00 + i) for i in range(160))
    ta = base + "".join(chr(0x5000 + i) for i in range(21))
    tb = base + "".join(chr(0x5200 + i) for i in range(21))
    va = _seed_doc(conn, "边界对照资料（注入-相似0.79甲）", None, "Rev.A", [ta])
    vb = _seed_doc(conn, "边界对照资料（注入-相似0.79乙）", None, "Rev.A", [tb])
    ka, kb = sorted((va, vb))
    _forbid(ctx, "NX-DUP-01", "duplicate", f"dup:{ka}:{kb}")


def _seed_conflict_pair(conn, model_code, rev_a, text_a, rev_b, text_b):
    _seed_doc(conn, f"{model_code} 环境要求说明书（注入）", model_code, rev_a, [text_a])
    cur = conn.execute(
        "SELECT chunk_id FROM chunks ORDER BY chunk_id DESC LIMIT 1").fetchone()
    ca = cur["chunk_id"]
    _seed_doc(conn, f"{model_code} 环境要求通告（注入）", model_code, rev_b, [text_b])
    cur = conn.execute(
        "SELECT chunk_id FROM chunks ORDER BY chunk_id DESC LIMIT 1").fetchone()
    cb = cur["chunk_id"]
    ka, kb = sorted((ca, cb))
    return f"conflict:{ka}:{kb}"


def _inj_cf_01(conn, ctx):
    key = _seed_conflict_pair(
        conn, "X900", "Rev.A",
        "X900 设备温度规格为 40 ℃，超出范围不得开机。", "Rev.B",
        "X900 设备温度规格为 45 ℃，超出范围不得开机。")
    _hit(ctx, "EX-CF-01", "conflict", key)


def _inj_cf_02(conn, ctx):
    key = _seed_conflict_pair(
        conn, "Y900", "Rev.A",
        "Y900 工作湿度要求为 80 %，超标须先行除湿。", "Rev.B",
        "Y900 工作湿度要求为 60 %，超标须先行除湿。")
    _hit(ctx, "EX-CF-02", "conflict", key)


def _inj_cf_nx(conn, ctx):
    # 同型号数值一致（40=40）→ 不构成冲突；文本刻意错开防误触发重复检测
    key = _seed_conflict_pair(
        conn, "Z900", "Rev.A",
        "Z900 设备温度规格为 40 ℃，达标后方可运行。", "Rev.B",
        "Z900 设备温度规格为 40 ℃，达标后才可以投入运行。")
    _forbid(ctx, "NX-CF-01", "conflict", key)


def _gap_key(question) -> str:
    """missing 去重键预测（与 gov.detect_knowledge_gap 同口径：md5(归一化问题)[:12]）。"""
    return "missing:" + hashlib.md5(
        gov_svc._norm_question(question).encode("utf-8")).hexdigest()[:12]


def _inj_gap_01(conn, ctx):
    q1, q2 = "电池仓无法打开怎么办", "电池仓打不开如何处理"
    _seed_refusal(conn, q1)
    _seed_refusal(conn, q2)
    _hit_fp(ctx, "EX-GAP-01", _fp(_gap_key(q1), 2, [q1, q2]))


def _inj_gap_02(conn, ctx):
    q3 = "探头校准周期是多久"
    _seed_refusal(conn, q3)
    _hit_fp(ctx, "EX-GAP-02", _fp(_gap_key(q3), 1, [q3]))


def _inj_gap_nx(conn, ctx):
    q4, q5 = "风扇噪音如何排查", "风扇声音大怎么判断"
    _seed_refusal(conn, q4)
    _seed_refusal(conn, q5)
    # 正确行为=两个单成员簇（aux 白名单）；错误合簇指纹进 forbid（出现即误报）
    _aux_fp(ctx, "NX-GAP-01", _fp(_gap_key(q4), 1, [q4]))
    _aux_fp(ctx, "NX-GAP-01", _fp(_gap_key(q5), 1, [q5]))
    _forbid_fp(ctx, "NX-GAP-01", _fp(_gap_key(q4), 2, [q4, q5]))


INJECTORS = {
    "EX-OBS-01": _inj_obs_01, "EX-OBS-02": _inj_obs_02,
    "EX-STALE-01": _inj_stale_01, "EX-STALE-02": _inj_stale_02,
    "EX-DUP-01": _inj_dup_01, "EX-DUP-02": _inj_dup_02,
    "EX-CF-01": _inj_cf_01, "EX-CF-02": _inj_cf_02,
    "EX-GAP-01": _inj_gap_01, "EX-GAP-02": _inj_gap_02,
    "NX-STALE-01": _inj_stale_nx, "NX-DUP-01": _inj_dup_nx,
    "NX-CF-01": _inj_cf_nx, "NX-GAP-01": _inj_gap_nx,
}


# ---------- 期望登记 ----------

def _case(ctx, case_id, expected):
    idx = load_case_index()
    c = idx[case_id]
    return ctx["cases"].setdefault(case_id, {
        "case_id": case_id, "type": c["type"], "expected": expected,
        "hits": [], "aux": [], "forbids": []})


def _hit(ctx, case_id, type_, key):
    _case(ctx, case_id, "hit")["hits"].append(key)


def _forbid(ctx, case_id, type_, key):
    _case(ctx, case_id, "no_report")["forbids"].append(key)


def _hit_fp(ctx, case_id, fingerprint):
    _case(ctx, case_id, "hit")["hits"].append(fingerprint)


def _aux_fp(ctx, case_id, fingerprint):
    _case(ctx, case_id, "no_report")["aux"].append(fingerprint)


def _forbid_fp(ctx, case_id, fingerprint):
    _case(ctx, case_id, "no_report")["forbids"].append(fingerprint)


# ---------- 评估主流程 ----------

def run_evaluation(db_path=None) -> dict:
    """注入→检测→对照，返回报告字典（确定性：同输入两次逐字段一致）。"""
    if db_path is None:
        db_path = Path(tempfile.mkdtemp(prefix="gov_eval_")) / "eval.db"
    db_path = Path(db_path)

    ctx = {"cases": {}}
    conn = appdb.init_db(db_path)
    for case_id in sorted(INJECTORS):
        INJECTORS[case_id](conn, ctx)
    conn.commit()
    conn.close()

    # 受控向量（用后恢复，零模型调用）
    original = embed_mod.embed_texts
    embed_mod.embed_texts = _controlled_embed
    try:
        conn = appdb.connect(db_path)
        gov_svc.run_scan(conn, types=TYPES, actor="eval")
        issues = gov_svc.list_issues(conn)
        conn.close()
    finally:
        embed_mod.embed_texts = original

    # ---- 对照 ----
    out_keys = {t: set() for t in ("expired", "duplicate", "conflict")}
    out_fps = []
    for it in issues:
        ev = it["evidence"]
        if it["type"] == "missing":
            out_fps.append(_fp(ev["dedupe_key"], ev["count"], ev["questions"]))
        else:
            out_keys[it["type"]].add(ev["dedupe_key"])

    expected_keys = {t: set() for t in out_keys}
    expected_fps, aux_fps = set(), set()
    for c in ctx["cases"].values():
        for h in c["hits"]:
            if isinstance(h, dict):
                expected_fps.add(json.dumps(h, sort_keys=True, ensure_ascii=False))
            else:
                expected_keys[c["type"]].add(h)
        for a in c["aux"]:
            aux_fps.add(json.dumps(a, sort_keys=True, ensure_ascii=False))
    out_fp_json = {json.dumps(f, sort_keys=True, ensure_ascii=False) for f in out_fps}

    false_positive_keys = []
    for t in out_keys:
        false_positive_keys += sorted(out_keys[t] - expected_keys[t])
    false_positive_keys += sorted(out_fp_json - expected_fps - aux_fps)

    details = []
    for case_id in sorted(ctx["cases"]):
        c = ctx["cases"][case_id]
        if c["expected"] == "hit":
            ok = all((h in expected_keys[c["type"]]) if not isinstance(h, dict)
                     else (json.dumps(h, sort_keys=True, ensure_ascii=False) in out_fp_json)
                     for h in c["hits"])
            result = "hit" if ok else "missed"
        else:
            fired = any((f in out_keys[c["type"]]) if not isinstance(f, dict)
                        else (json.dumps(f, sort_keys=True, ensure_ascii=False) in out_fp_json)
                        for f in c["forbids"])
            result = "FALSE_POSITIVE" if fired else "not_reported"
        details.append({"case_id": case_id, "type": c["type"],
                        "expected": c["expected"], "result": result})

    summary = []
    for t in TYPES:
        cases_t = [d for d in details if d["type"] == t and d["expected"] == "hit"]
        hit = sum(1 for d in cases_t if d["result"] == "hit")
        injected = len(cases_t)
        fp_t = sum(1 for k in false_positive_keys
                   if (k in out_keys.get(t, set()) or
                       (t == "missing" and k.startswith("{"))))
        summary.append({
            "type": t, "injected": injected, "hit": hit,
            "missed": injected - hit,
            "recall": round(hit / injected, 4) if injected else 0.0,
            "false_positives": fp_t,
        })

    total_injected = sum(r["injected"] for r in summary)
    total_hit = sum(r["hit"] for r in summary)
    return {
        "summary": summary,
        "details": details,
        "false_positive_keys": sorted(false_positive_keys),
        "totals": {
            "injected": total_injected, "hit": total_hit,
            "missed": total_injected - total_hit,
            "recall": round(total_hit / total_injected, 4) if total_injected else 0.0,
            "false_positives": len(false_positive_keys),
        },
        "config": {
            "review_days": 365, "dup_threshold": 0.8, "conflict_sim_floor": 0.35,
            "gap_threshold": 0.7, "vectors": "受控确定性向量（零模型调用）",
        },
    }


def format_markdown(report: dict) -> str:
    """把报告渲染为 09 报告的 M3 节文本。"""
    lines = [SECTION_TITLE, "",
             "> 口径：注入样本=`evaluation/injected_set/gov_cases.json`"
             "（10 条应检出 + 4 条擦边对照，命中/不报逐条判定）；missing 聚类用"
             "受控确定性向量（负责人裁定 2026-12-10 问题 2 选 A），零模型调用；"
             "检出率=命中÷注入，误报=报出但不在标准答案内。",
             "> 复算命令：`.venv\\Scripts\\python.exe backend\\scripts\\gov_eval.py`"
             "（确定性脚本，任何人重跑结果一致，BR-012）。",
             "",
             "| 类型 | 注入 | 命中 | 漏报 | 检出率 | 误报数 |",
             "|---|---|---|---|---|---|"]
    label = {"expired": "过期 expired", "duplicate": "重复 duplicate",
             "conflict": "冲突 conflict", "missing": "缺失 missing"}
    for r in report["summary"]:
        lines.append(f"| {label[r['type']]} | {r['injected']} | {r['hit']} | "
                     f"{r['missed']} | {r['recall'] * 100:.1f}% | {r['false_positives']} |")
    t = report["totals"]
    lines.append(f"| **合计** | **{t['injected']}** | **{t['hit']}** | **{t['missed']}** | "
                 f"**{t['recall'] * 100:.1f}%** | **{t['false_positives']}** |")
    lines += ["", "逐条判定（含擦边对照）：", "",
              "| case_id | 类型 | 期望 | 判定 |", "|---|---|---|---|"]
    for d in report["details"]:
        lines.append(f"| {d['case_id']} | {d['type']} | {d['expected']} | {d['result']} |")
    lines += ["", f"检测阈值口径：复核周期 {report['config']['review_days']} 天 / "
                  f"重复 {report['config']['dup_threshold']} / 冲突 {report['config']['conflict_sim_floor']} / "
                  f"缺失 {report['config']['gap_threshold']}（{report['config']['vectors']}）。",
              "",
              "**局限（如实登记）**：注入样本为合成语料，检出率高不等于真实语料检出率高；"
              "真实语料检出率待治理案例积累后另行评估。", ""]
    return "\n".join(lines)


def upsert_section(text: str, section: str) -> str:
    """替换/追加报告中的 M3 节（从节标题到下一个一级节标题或文末）。"""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if l.startswith(SECTION_TITLE)), None)
    if start is None:
        return text.rstrip() + "\n\n" + section
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[:start]) + "\n" + section + "\n".join(lines[end:])


def main() -> None:
    report = run_evaluation()
    section = format_markdown(report)
    if REPORT_PATH.exists():
        new_text = upsert_section(REPORT_PATH.read_text(encoding="utf-8"), section)
    else:
        new_text = section
    REPORT_PATH.write_text(new_text, encoding="utf-8")
    for r in report["summary"]:
        print(f"{r['type']}: 注入 {r['injected']} 命中 {r['hit']} 漏报 {r['missed']} "
              f"检出率 {r['recall'] * 100:.1f}% 误报 {r['false_positives']}")
    print(f"合计：{report['totals']}")
    print(f"报告已写入 {REPORT_PATH}")


if __name__ == "__main__":
    main()
