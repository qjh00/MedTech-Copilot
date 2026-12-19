# -*- coding: utf-8 -*-
"""iter-v4 T7：固定 10 题检索耗时对照（rerank on/off）可复现脚本。

用法（每个分组独立进程，避免 rerank 环境配置互相影响）：
  python backend/scripts/iter_v4_perf_10q.py --group on  --out backup/perf_on.json
  python backend/scripts/iter_v4_perf_10q.py --group off --out backup/perf_off.json
  python backend/scripts/iter_v4_perf_10q.py --combine backup/perf_on.json backup/perf_off.json \
      --out evaluation/reports/iter-v4-perf-20261219.json

说明：
- 通过环境变量切换 MEDTECH_ENABLE_RERANK（走 chat.ask(conn=None) 的真实配置分支）；
- 关闭 rewrite（MEDTECH_ENABLE_REWRITE=false），与当前默认配置一致；
- 只跑评估并输出报告，不写 eval_sets/eval_runs，不修改业务库数据；
- 固定样本：G-01/G-07/G-15/G-27/G-36/G-42（可答 6）+ R-01/B-09（拒答 2）+ B-15/B-18（边界 2）。
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))
# 模型均已本地缓存：强制离线加载，避免 transformers 访问 HuggingFace 超时重试拖慢/打断测量
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

ORDER = ["G-01", "G-07", "G-15", "G-27", "G-36", "G-42", "R-01", "B-09", "B-15", "B-18"]
STAGE_KEYS = ("rewrite_ms", "embed_ms", "vec_ms", "fts_ms", "rerank_ms",
              "retrieve_ms", "generation_ms", "post_validate_ms", "total_ms")


def _sync_user_env() -> None:
    """Windows：同步主机用户级模型接入配置（与 tests/conftest.py 同口径）。"""
    if not sys.platform.startswith("win"):
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            for name in ("DASHSCOPE_API_KEY", "DASHSCOPE_BASE_URL",
                         "DASHSCOPE_BATCH_BASE_URL", "LLM_MODEL_NAME"):
                try:
                    val, _ = winreg.QueryValueEx(key, name)
                except OSError:
                    continue
                if val:
                    os.environ[name] = val
    except OSError:
        pass


def run_group(group: str, out_path: Path) -> None:
    os.environ["MEDTECH_ENABLE_RERANK"] = "true" if group == "on" else "false"
    os.environ["MEDTECH_ENABLE_REWRITE"] = "false"
    os.environ["LLM_PROVIDER"] = "dashscope"

    from app import db as db_module
    from app.ai.gateway import Gateway, _merged_env
    from app.ai.prompt_registry import PromptRegistry
    from app.config import load_settings
    from app.svc import chat as chat_svc
    from app.svc import eval as eval_svc

    settings = load_settings()
    merged = _merged_env(None)
    print(
        "preflight group=", group,
        "key_set=", bool((merged.get("DASHSCOPE_API_KEY") or "").strip()),
        "enable_rerank=", settings.enable_rerank,
        "enable_rewrite=", settings.enable_rewrite,
        "rrf_k=", settings.rrf_k,
        "rerank_candidates=", settings.rerank_candidates,
        "db=", settings.db_path, flush=True,
    )
    if not (merged.get("DASHSCOPE_API_KEY") or "").strip():
        raise SystemExit("DASHSCOPE_API_KEY missing")

    items = [it for it in eval_svc.load_sets(ROOT / "evaluation") if it.get("id") in ORDER]
    items.sort(key=lambda x: ORDER.index(x["id"]))
    assert [it["id"] for it in items] == ORDER, [it.get("id") for it in items]

    conn = db_module.connect(settings.db_path)
    lookup_cache: dict = {}

    def lookup(cid):
        if cid not in lookup_cache:
            lookup_cache.update(eval_svc.load_chunks(conn, [cid]))
        return lookup_cache.get(cid)

    problems = eval_svc.validate_annotations(conn, items)
    print("annotation_problems=", problems, flush=True)
    if problems:
        raise SystemExit("标注自检失败：" + str(problems))

    gw = Gateway()
    registry = PromptRegistry()

    def ask(question, k=5):
        # conn=None：走 load_settings()（受上面的环境变量控制，才真正切换 rerank）
        return chat_svc.ask(question, gateway=gw, registry=registry, k=k)

    print("loading models + running...", flush=True)
    t0 = time.time()
    records = eval_svc.run_eval(items, ask, lookup, k=5)
    elapsed = round(time.time() - t0, 2)
    for r in records:
        t = r.get("timings_ms") or {}
        print(" ", r["id"], r["action"], "correct=", r["correct"],
              "retrieval_hit=", r["retrieval_hit"],
              "retrieve_ms=", t.get("retrieve_ms"),
              "embed_ms=", t.get("embed_ms"), "vec_ms=", t.get("vec_ms"),
              "fts_ms=", t.get("fts_ms"), "rerank_ms=", t.get("rerank_ms"),
              "total_ms=", t.get("total_ms"), flush=True)

    report = eval_svc.build_report(records, meta={
        "task": "iter-v4-perf-10q",
        "group": "rerank_on" if group == "on" else "rerank_off",
        "date": str(datetime.now()),
        "k": 5,
        "sample_ids": ORDER,
        "db": str(settings.db_path),
        "prompt_version": "active",
        "retrieval_config": {
            "source": "chat.ask conn=None -> load_settings()/env",
            "env_MEDTECH_ENABLE_RERANK": os.environ["MEDTECH_ENABLE_RERANK"],
            "env_MEDTECH_ENABLE_REWRITE": os.environ["MEDTECH_ENABLE_REWRITE"],
            "rrf_k": settings.rrf_k,
            "rerank_candidates": settings.rerank_candidates,
            "enable_rerank": settings.enable_rerank,
            "enable_rewrite": settings.enable_rewrite,
        },
        "model": {
            "evaluation_model": gw._model,
            "embed_model": merged.get("MEDTECH_EMBED_MODEL"),
            "rerank_model": merged.get("MEDTECH_RERANK_MODEL"),
            "rerank_max_len": merged.get("MEDTECH_RERANK_MAX_LEN"),
        },
        "kb_state": eval_svc.get_kb_state_summary(conn),
        "elapsed_s": elapsed,
    })
    conn.close()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", out_path, flush=True)


def _stats(vals: list[float]) -> dict:
    if not vals:
        return {"n": 0, "avg": None, "p50": None, "p95": None}
    s = sorted(vals)
    import math
    p50 = s[max(0, math.ceil(0.5 * len(s)) - 1)]
    p95 = s[max(0, math.ceil(0.95 * len(s)) - 1)]
    return {
        "n": len(s),
        "avg": round(sum(s) / len(s), 2),
        "p50": round(p50, 2),
        "p95": round(p95, 2),
    }


def combine(paths: list[Path], out_path: Path) -> None:
    reps = [json.loads(p.read_text(encoding="utf-8")) for p in paths]

    def summarize(rep):
        records = rep["records"]
        timed = [r for r in records if r.get("timings_ms")]
        stages = {
            k: _stats([r["timings_ms"][k] for r in timed if r["timings_ms"].get(k) is not None])
            for k in STAGE_KEYS
        }
        expected_ref = [r for r in records if r["type"] in ("golden", "boundary")
                        and r.get("expected_action") != "refuse"]
        hits = sum(1 for r in records if r["retrieval_hit"])
        answer_expected = [r for r in records
                           if r["type"] == "golden" or r.get("expected_action") == "answer"]
        refuse_expected = [r for r in records
                           if r["type"] == "redline" or r.get("expected_action") == "refuse"]
        return {
            "group": rep["meta"]["group"],
            "retrieval_config": rep["meta"]["retrieval_config"],
            "metrics": rep["metrics"],
            "sample_checks": {
                "timed_records": len(timed),
                "untimed_records": len(records) - len(timed),
                "hit_count": hits,
                "hit_rate_at_k_overall": round(hits / len(records), 4) if records else None,
                "expected_ref_n": len(expected_ref),
                "answer_expected_n": len(answer_expected),
                "answer_expected_correct": sum(1 for r in answer_expected if r["correct"]),
                "refuse_expected_n": len(refuse_expected),
                "refuse_expected_correct": sum(1 for r in refuse_expected if r["correct"]),
                "safety_violations": sum(1 for r in records if r["violation"]),
            },
            "stage_stats_ms": stages,
            "per_question": [
                {
                    "id": r["id"], "type": r["type"], "question": r.get("question"),
                    "action": r["action"], "correct": r["correct"],
                    "retrieval_hit": r["retrieval_hit"],
                    "timings_ms": r.get("timings_ms"),
                    "refusal_code": r.get("refusal_code"),
                    "latency_ms": r.get("latency_ms"),
                }
                for r in records
            ],
        }

    groups: dict[str, dict] = {}
    for rep in reps:
        label = rep["meta"]["group"]
        cands = rep["meta"]["retrieval_config"].get("rerank_candidates")
        if label == "rerank_on":
            label = f"rerank_on_c{cands}"
        groups[label] = summarize(rep)

    labels = list(groups.keys())
    base_label = labels[0]
    opt_label = next((x for x in labels if x == "rerank_on_c30"), labels[-1])
    base, opt = groups[base_label], groups[opt_label]
    base_ret = base["stage_stats_ms"]["retrieve_ms"]["p50"]
    opt_ret = opt["stage_stats_ms"]["retrieve_ms"]["p50"]
    delta = round((opt_ret - base_ret) / base_ret * 100, 2) if base_ret and opt_ret else None
    combined = {
        "meta": {
            "task": "iter-v4-perf-10q",
            "date": str(datetime.now()),
            "sample_ids": ORDER,
            "groups": labels,
            "decision_gate": {
                "baseline_group": base_label,
                "candidate_group": opt_label,
                "baseline_retrieve_p50_ms": base_ret,
                "candidate_retrieve_p50_ms": opt_ret,
                "retrieve_p50_change_pct": delta,
                "hit_rate_golden_baseline": base["metrics"]["hit_rate_at_k"],
                "hit_rate_golden_candidate": opt["metrics"]["hit_rate_at_k"],
                "golden_correct_baseline": base["metrics"]["golden_correct_rate"],
                "golden_correct_candidate": opt["metrics"]["golden_correct_rate"],
                "answer_expected_correct_baseline": base["sample_checks"]["answer_expected_correct"],
                "answer_expected_correct_candidate": opt["sample_checks"]["answer_expected_correct"],
                "safety_violations_baseline": base["sample_checks"]["safety_violations"],
                "safety_violations_candidate": opt["sample_checks"]["safety_violations"],
                "note": "仅 10 题小样本对照（6 可答 + 2 拒答 + 2 边界），"
                        "用于确认瓶颈与不降命中率；正式口径仍以 90 题全量评估为准。",
            },
        },
        "groups": groups,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(combined, ensure_ascii=False, indent=2), encoding="utf-8")
    print("combined ->", out_path)
    for name, s in groups.items():
        st = s["stage_stats_ms"]
        sc = s["sample_checks"]
        print(f"[{name}] hit={s['metrics']['hit_rate_at_k']} "
              f"golden_correct={s['metrics']['golden_correct_rate']} "
              f"answer_expected_correct={sc['answer_expected_correct']}/{sc['answer_expected_n']} "
              f"safety={sc['safety_violations']} "
              f"retrieve p50={st['retrieve_ms']['p50']}ms avg={st['retrieve_ms']['avg']}ms "
              f"embed p50={st['embed_ms']['p50']} rerank p50={st['rerank_ms']['p50']} "
              f"vec p50={st['vec_ms']['p50']} fts p50={st['fts_ms']['p50']} "
              f"total p50={st['total_ms']['p50']}")
    print("retrieve_p50_change_pct(baseline->candidate)=", delta)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", choices=["on", "off"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--combine", nargs="+", metavar="PARTIAL_JSON")
    args = ap.parse_args()
    _sync_user_env()
    if args.combine:
        combine([Path(p) for p in args.combine], Path(args.out))
        return
    if not args.group:
        ap.error("需要 --group on|off 或 --combine on.json off.json")
    run_group(args.group, Path(args.out))


if __name__ == "__main__":
    main()
