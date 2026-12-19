# -*- coding: utf-8 -*-
"""交叉编码重排（T-32，D16 选型"仅 A"）：对（问题, 候选片段）逐对精算相关分再排序。

职责与口径（2026-12-09）：
  1. 懒加载单例（AutoModelForSequenceClassification + AutoTokenizer），配置不变复用；
  2. score_pairs(query, texts) -> 相关分列表（sigmoid 概率 0~1），顺序与 texts 一致；
  3. 模型 id / 最大输入长度走配置（环境变量 > .env > 默认值），换模型只改配置；
  4. 批量前向（BATCH_SIZE 对/批），CPU 可用；缓存优先加载（local_files_only）。

为什么用交叉编码（cross-encoder）：向量双塔把问题和段落各自编码后比距离（快但粗），
交叉编码把"问题+段落"拼在一起过模型精算（慢但准）——只对少量候选精排，
快粗召回 + 慢准精排分工，正是 T-32 根因诊断（23/26 未命中是排序问题）的对症解。

安全边界：不做提示词拼接；加载/打分失败抛 RerankError（含模型 id 与排查方向），不静默降级。
"""
import os
import threading

from app.config import PROJECT_ROOT, _load_dotenv

ENV_MODEL = "MEDTECH_RERANK_MODEL"
ENV_MAX_LEN = "MEDTECH_RERANK_MAX_LEN"

DEFAULT_MODEL = "BAAI/bge-reranker-base"
DEFAULT_MAX_LEN = 512
BATCH_SIZE = 16  # 精排批量对数（T-32 复测实证：16 较 8 提升 CPU 吞吐）

_DOTENV = _load_dotenv(PROJECT_ROOT)
_lock = threading.Lock()
_state = {"cfg": None, "tokenizer": None, "model": None, "torch": None}


class RerankError(RuntimeError):
    """重排模型配置/加载/打分失败（消息可直接展示排查）。"""


def _env(key, default):
    return os.environ.get(key) or _DOTENV.get(key) or default


def _cfg() -> dict:
    """读取当前重排配置（环境变量 > .env > 默认值）。"""
    try:
        max_len = int(_env(ENV_MAX_LEN, str(DEFAULT_MAX_LEN)))
    except ValueError as exc:
        raise RerankError(f"重排最大长度配置非法，请检查 {ENV_MAX_LEN}") from exc
    return {"model": _env(ENV_MODEL, DEFAULT_MODEL), "max_len": max_len}


def _load() -> dict:
    """懒加载模型单例：缓存优先（local_files_only）命中缓存零网络请求，未命中才下载。"""
    cfg = _cfg()
    with _lock:
        if _state["cfg"] == cfg:
            return _state
        try:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
        except Exception as exc:  # noqa: BLE001
            raise RerankError(f"transformers/torch 未安装或导入失败: {exc}") from exc
        try:
            tokenizer = AutoTokenizer.from_pretrained(cfg["model"], local_files_only=True)
            model = AutoModelForSequenceClassification.from_pretrained(
                cfg["model"], local_files_only=True)
        except Exception:  # noqa: BLE001 —— 缓存未命中，回退网络下载
            try:
                tokenizer = AutoTokenizer.from_pretrained(cfg["model"])
                model = AutoModelForSequenceClassification.from_pretrained(cfg["model"])
            except Exception as exc:  # noqa: BLE001
                raise RerankError(
                    f"重排模型加载失败（model={cfg['model']}）: {exc}。"
                    f"请检查 {ENV_MODEL} 配置、模型是否已本地缓存，或网络/镜像（HF_ENDPOINT）"
                ) from exc
        model.eval()
        _state.update(cfg=cfg, tokenizer=tokenizer, model=model, torch=torch)
        return _state


def score_pairs(query, texts) -> list:
    """对 (query, text) 逐对打相关分（sigmoid 概率 0~1），顺序与 texts 一致。"""
    if not texts:
        return []
    try:
        st = _load()
        torch = st["torch"]
        scores = []
        with torch.no_grad():
            for i in range(0, len(texts), BATCH_SIZE):
                batch = list(texts[i:i + BATCH_SIZE])
                enc = st["tokenizer"]([query] * len(batch), batch, padding=True,
                                      truncation=True, max_length=st["cfg"]["max_len"],
                                      return_tensors="pt")
                logits = st["model"](**enc).logits.view(-1)
                scores.extend(torch.sigmoid(logits).tolist())
        return [float(s) for s in scores]
    except RerankError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise RerankError(f"重排模型打分失败（model={_cfg()['model']}）: {exc}") from exc
