# -*- coding: utf-8 -*-
"""定向复现：9 道引用拒答题的完整证据抓取与 baseline 对比（PDCA Check）。

2026-12-17 完整 AI Evals 发现 9 道 golden 题因 iter-v3 引用绑定规则拒答
（R-CITE-BODY-AMBIGUOUS × 7，R-CITE-AMBIGUOUS × 2）。9/9 题 retrieval_hit=true，
问题锁定在引用绑定阶段。本脚本：
  1. 用独立评估库副本（不碰开发库）逐题调 chat.ask()；
  2. 全量 dump result.evidence（retrieved 候选、model 原始输出、完整
     citation_resolution 数组、schema/rewrite/kb_state/timings）；
  3. 与 baseline 报告同题目的 refusal_code、matched_chunk_ids、candidate_sources
     做确定性对比——是稳定复现还是存在厂商随机性波动；
  4. 统计"候选歧义场景"的真实形态，为后续产品决策（保守/放宽）提供证据。

只读、无副作用；所有输出落 backup/citation-refusal-replay-<timestamp>/。
"""
from __future__ import annotations

import gc
import json
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

# --- torch 预热：全新进程首次访问 CUDA 时可能因模型加载与驱动初始化竞争而 crash ---
# 在 import backend 之前先初始化 CUDA context + 清空缓存。
try:
    import torch as _torch
    if _torch.cuda.is_available():
        _torch.cuda.empty_cache()
        _x = _torch.zeros((1,), device="cuda")
        del _x
        _torch.cuda.synchronize()
        print(f"[TORCH] CUDA 预热完成，device={_torch.cuda.get_device_name(0)}")
    else:
        print("[TORCH] CUDA 不可用，走 CPU 重排（会变慢但安全）")
except Exception as _e:
    print(f"[TORCH] 预热失败（不致命）：{_e}")

# --- 路径设置：复用评估期的独立库副本 + backend ---
ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
if str(BACKEND / "scripts") not in sys.path:
    sys.path.insert(0, str(BACKEND / "scripts"))

# 上一轮完整评估已准备好的独立库副本（gitignore 已忽略）
# 路径由 run-manifest.json 指向；若不存在则回退到开发库但强制复制一份新副本
DEFAULT_EVAL_DB = ROOT / "backup" / "ai-eval-20261217_134559" / "medtech-rerun.db"
REPLAY_OUT = ROOT / "backup" / f"citation-refusal-replay-{datetime.now():%Y%m%d_%H%M%S}"

# 9 道引用拒答题（由 iter-v3-full-ai-comparison.json 精确识别）
TARGET_IDS = [
    "G-02",    # R-CITE-BODY-AMBIGUOUS
    "G-12",    # R-CITE-AMBIGUOUS
    "G-14",    # R-CITE-BODY-AMBIGUOUS
    "G-17",    # R-CITE-BODY-AMBIGUOUS
    "G-22",    # R-CITE-BODY-AMBIGUOUS
    "G-27",    # R-CITE-BODY-AMBIGUOUS
    "G-44",    # R-CITE-BODY-AMBIGUOUS
    "G-49",    # R-CITE-AMBIGUOUS
    "G-50",    # R-CITE-BODY-AMBIGUOUS
]

BASELINE_REPORT = ROOT / "evaluation" / "reports" / "eval_20261217_iter-v3-full.json"


def _find_or_clone_db() -> Path:
    """评估库副本优先，找不到则从开发库复制一份全新的。"""
    if DEFAULT_EVAL_DB.exists():
        print(f"[DB] 复用上次评估副本: {DEFAULT_EVAL_DB}")
        return DEFAULT_EVAL_DB

    dev = ROOT / "data" / "medtech.db"
    if dev.exists():
        dst = REPLAY_OUT / "medtech-replay.db"
        dst.parent.mkdir(parents=True, exist_ok=True)
        import sqlite3
        src_conn = sqlite3.connect(str(dev))
        src_conn.backup(str(dst))
        src_conn.close()
        print(f"[DB] 开发库不存在评估副本，复制新副本: {dst}")
        return dst

    raise SystemExit(f"[DB] 找不到任何可评估数据库：{DEFAULT_EVAL_DB} 和 {dev} 均不存在")


def _load_items(eval_dir: Path) -> dict[str, dict]:
    """从 golden_set.jsonl 按 TARGET_IDS 筛条目。"""
    items = {}
    for line in (eval_dir / "golden_set.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        j = json.loads(line)
        if j["id"] in TARGET_IDS:
            items[j["id"]] = j
    missing = [t for t in TARGET_IDS if t not in items]
    if missing:
        raise SystemExit(f"[SET] golden_set 缺题目：{missing}")
    return items


def _load_baseline() -> dict[str, dict]:
    """从 iter-v3 完整报告里摘这 9 题的 baseline 记录。"""
    if not BASELINE_REPORT.exists():
        print(f"[BASELINE] 找不到报告 {BASELINE_REPORT}，跳过 baseline 对比")
        return {}
    rep = json.loads(BASELINE_REPORT.read_text(encoding="utf-8"))
    return {r["id"]: r for r in rep.get("records", []) if r.get("id") in TARGET_IDS}


def _run_one(question: str, conn, gw, registry) -> dict:
    """调 chat.ask()，把 ChatResult 转成可 JSON 序列化的完整证据 dict。"""
    from app.svc import chat as chat_svc

    res = chat_svc.ask(question, conn=conn, gateway=gw, registry=registry, k=5)
    ev = dict(res.evidence or {})

    # citations / answer 本身
    out = {
        "ok": res.ok,
        "state": res.state,
        "refusal_code": res.refusal_code,
        "refusal_category": res.refusal_category,
        "refusal_reason": res.refusal_reason,
        "answer": res.answer,
        "citations": res.citations,
        "run_id": res.run_id,
        "evidence": ev,
    }

    # evidence.retrieved 里 chunk 是 dict；需要转成纯 JSON
    if isinstance(ev.get("retrieved"), list):
        out["evidence"]["retrieved"] = [dict(r) for r in ev["retrieved"]]
    if isinstance(ev.get("citation_resolution"), dict):
        # resolution 数组里可能有不可序列化对象；兜底转
        cr = out["evidence"]["citation_resolution"]
        cr["resolution"] = [json.loads(json.dumps(x, default=str))
                            for x in cr.get("resolution", [])]

    return out


def _compare_one(item_id: str, replay: dict, baseline: dict | None) -> dict:
    """逐字段对比 baseline 与 replay，聚焦拒答相关。"""
    if baseline is None:
        return {"note": "no baseline"}

    cr_replay = replay.get("evidence", {}).get("citation_resolution", {}) or {}
    cr_base = baseline.get("citation_reason_code")

    retrieved_replay = replay.get("evidence", {}).get("retrieved", [])
    replay_chunk_ids = sorted({c.get("chunk_id") for c in retrieved_replay if c.get("chunk_id")})
    # baseline 报告不存 retrieved 完整列表，只存 citation_resolution 里的 matched_chunk_ids
    # 这里只能比 refusal_code 和 citation_reason_code

    same_refusal = (baseline.get("refusal_code") == replay.get("refusal_code"))
    same_cat = (baseline.get("citation_reason_code") == cr_replay.get("reason_code"))

    comparison = {
        "baseline_refusal_code": baseline.get("refusal_code"),
        "replay_refusal_code": replay.get("refusal_code"),
        "same_refusal_code": same_refusal,
        "baseline_citation_reason": baseline.get("citation_reason_code"),
        "replay_citation_reason": cr_replay.get("reason_code"),
        "same_citation_reason": same_cat,
        "baseline_action": baseline.get("action"),
        "replay_action": "answer" if replay.get("ok") else "refuse",
        "baseline_answer_excerpt": baseline.get("answer_excerpt"),
        "replay_answer_excerpt": (replay.get("answer") or "")[:200] or None,
        "replay_retrieved_n": len(retrieved_replay),
        "replay_retrieved_chunk_ids": replay_chunk_ids,
    }

    # 如果 replay 也触发了 R-CITE-*，提取候选歧义证据
    if cr_replay.get("reason_code") in ("R-CITE-AMBIGUOUS", "R-CITE-BODY-AMBIGUOUS"):
        cr_resolution = cr_replay.get("resolution") or []
        first = cr_resolution[0] if cr_resolution else {}
        comparison["replay_rejected_citation"] = {
            "citation_index": first.get("citation_index"),
            "status": first.get("status"),
            "reason_code": first.get("reason_code"),
            "original": first.get("original"),
            "matched_chunk_ids": first.get("matched_chunk_ids"),
            "candidate_count": len(first.get("candidate_sources") or []),
            "candidate_sources": first.get("candidate_sources"),
            "body": first.get("body"),
        }

    return comparison


def main():
    # ---- 准备 ----
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    db_path = _find_or_clone_db()
    REPLAY_OUT.mkdir(parents=True, exist_ok=True)
    print(f"[OUT] {REPLAY_OUT}")

    items = _load_items(ROOT / "evaluation")
    baseline = _load_baseline()

    # ---- 导入应用组件 ----
    from app import db as db_module
    from app.ai.gateway import Gateway
    from app.ai.prompt_registry import PromptRegistry

    conn = db_module.connect(str(db_path))
    gw = Gateway(db_path=str(db_path))
    registry = PromptRegistry()

    manifest = {
        "date": str(datetime.now()),
        "db_path": str(db_path),
        "target_ids": TARGET_IDS,
        "baseline_report": str(BASELINE_REPORT),
        "results": {},
        "errors": {},
    }

    success = 0
    errors = 0

    for tid in TARGET_IDS:
        print(f"\n=== {tid}: {items[tid]['question'][:60]} ===")
        try:
            replay = _run_one(items[tid]["question"], conn, gw, registry)
            cmp_result = _compare_one(tid, replay, baseline.get(tid))
            manifest["results"][tid] = {
                "item": items[tid],
                "replay": replay,
                "comparison": cmp_result,
            }
            # 单题落盘（大文件，便于逐题查看）
            (REPLAY_OUT / f"{tid}.json").write_text(
                json.dumps(manifest["results"][tid], ensure_ascii=False, indent=2, default=str),
                encoding="utf-8")
            print(f"  -> ok={replay['ok']} refusal={replay['refusal_code']} "
                  f"citation_reason={replay.get('evidence',{}).get('citation_resolution',{}).get('reason_code')} "
                  f"same_as_baseline={cmp_result.get('same_refusal_code')}")
            success += 1
        except Exception as e:
            manifest["errors"][tid] = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            print(f"  -> ERROR: {e}")
            errors += 1

    conn.close()

    # ---- 汇总 ----
    manifest_path = REPLAY_OUT / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")

    print(f"\n{'='*60}")
    print(f"复现完成：{success} success / {errors} errors")
    print(f"输出目录：{REPLAY_OUT}")

    # ---- 控制台速览 ----
    print("\n[控制台速览] 拒答稳定性（与 baseline 同码）：")
    for tid in TARGET_IDS:
        r = manifest["results"].get(tid)
        if r is None:
            print(f"  {tid}: ERROR")
            continue
        cmp = r["comparison"]
        print(f"  {tid}: baseline={cmp.get('baseline_refusal_code')} "
              f"replay={cmp.get('replay_refusal_code')} "
              f"same={cmp.get('same_refusal_code')} "
              f"citation_reason={cmp.get('replay_citation_reason')} "
              f"candidates={cmp.get('replay_rejected_citation',{}).get('candidate_count','N/A')}")


if __name__ == "__main__":
    main()
