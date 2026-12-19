# -*- coding: utf-8 -*-
"""向量嵌入（T-11，FR-A-003）：把文本编码为归一化稠密向量（默认 bge-m3，1024 维）。

职责与口径（方案经产品负责人确认，2026-12-09）：
  1. 懒加载单例：首次调用才加载模型（AutoTokenizer + AutoModel），进程内按配置只加载一次；
  2. mean 池化（对所有 token 的隐状态取均值）+ L2 归一化（向量长度=1，余弦相似度=内积）；
  3. 查询前缀默认为空（TV-02 口径：bge-m3 不加指令前缀；换带前缀的模型时只改配置）；
  4. 模型 id / 池化方式 / 查询前缀 / 维度全走配置（环境变量或 .env），
     换模型只改配置不改业务代码（P4）；
  5. 输出 float32 字节串（sqlite-vec vec0 直接写入格式）。

安全边界：本模块不做提示词拼接；模型加载失败/维度不符抛 EmbedError（报错不静默）。
"""
import os
import struct
import threading

from app.config import PROJECT_ROOT, _load_dotenv

ENV_MODEL = "MEDTECH_EMBED_MODEL"
ENV_POOLING = "MEDTECH_EMBED_POOLING"
ENV_QUERY_PREFIX = "MEDTECH_EMBED_QUERY_PREFIX"
ENV_DIM = "MEDTECH_EMBED_DIM"

DEFAULT_MODEL = "BAAI/bge-m3"
DEFAULT_POOLING = "mean"  # mean 池化：TV-02 实测口径（bge-m3 无 CLS 语义，取均值）
DEFAULT_QUERY_PREFIX = ""  # TV-02 口径：bge-m3 查询不加前缀
DEFAULT_DIM = 1024

_DOTENV = _load_dotenv(PROJECT_ROOT)
_lock = threading.Lock()
_state = {"cfg": None, "tokenizer": None, "model": None, "torch": None}


class EmbedError(RuntimeError):
    """向量模型配置/加载/编码失败（消息可直接展示排查）。"""


def _env(key, default):
    return os.environ.get(key) or _DOTENV.get(key) or default


def _cfg() -> dict:
    """读取当前嵌入配置（环境变量 > .env > 默认值）。"""
    pooling = _env(ENV_POOLING, DEFAULT_POOLING)
    if pooling not in ("mean", "cls"):
        raise EmbedError(f"池化方式配置非法: {pooling}（仅支持 mean/cls），请检查 {ENV_POOLING}")
    try:
        dim = int(_env(ENV_DIM, str(DEFAULT_DIM)))
    except ValueError as exc:
        raise EmbedError(f"向量维度配置非法，请检查 {ENV_DIM}") from exc
    return {
        "model": _env(ENV_MODEL, DEFAULT_MODEL),
        "pooling": pooling,
        "prefix": _env(ENV_QUERY_PREFIX, DEFAULT_QUERY_PREFIX),
        "dim": dim,
    }


def _load() -> dict:
    """懒加载模型单例：配置不变复用已加载模型，配置变（如换模型）才重新加载。

    加载策略：缓存优先（local_files_only=True，命中本地缓存不发起任何网络请求，
    离线/弱网环境稳定且版本可复现）；缓存未命中才走网络下载。
    """
    cfg = _cfg()
    with _lock:
        if _state["cfg"] == cfg:
            return _state
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer
        except Exception as exc:  # noqa: BLE001
            raise EmbedError(f"transformers/torch 未安装或导入失败: {exc}") from exc
        try:
            tokenizer = AutoTokenizer.from_pretrained(cfg["model"], local_files_only=True)
            model = AutoModel.from_pretrained(cfg["model"], local_files_only=True)
        except Exception:  # noqa: BLE001 —— 缓存未命中，回退网络下载
            try:
                tokenizer = AutoTokenizer.from_pretrained(cfg["model"])
                model = AutoModel.from_pretrained(cfg["model"])
            except Exception as exc:  # noqa: BLE001 —— 任何加载失败都要转成可读错误
                raise EmbedError(
                    f"向量模型加载失败（model={cfg['model']}）: {exc}。"
                    f"请检查 {ENV_MODEL} 配置、模型是否已本地缓存，或网络/镜像（HF_ENDPOINT）"
                ) from exc
        model.eval()
        _state.update(cfg=cfg, tokenizer=tokenizer, model=model, torch=torch)
        return _state


def _encode(texts) -> list:
    """底层编码：tokenize → 模型前向 → 池化 → L2 归一化 → Python 浮点列表。"""
    st = _load()
    torch = st["torch"]
    vecs = []
    with torch.no_grad():
        for t in texts:
            x = st["tokenizer"](t, return_tensors="pt", truncation=True, max_length=512)
            h = st["model"](**x).last_hidden_state
            v = h[:, 0, :] if st["cfg"]["pooling"] == "cls" else h.mean(dim=1)
            v = torch.nn.functional.normalize(v, dim=-1)
            vecs.append(v[0].tolist())
    return vecs


def embed_texts(texts, is_query=False) -> list:
    """把文本编码为 float32 字节串列表（sqlite-vec 写入格式）。

    is_query=True 时附加查询前缀（默认空串，TV-02 口径）。
    异常与安全边界：模型输出维度与配置不符 → EmbedError（拒绝产出错误向量）。
    """
    if not texts:
        return []
    cfg = _cfg()
    prefix = cfg["prefix"] if is_query else ""
    out = []
    for vec in _encode([prefix + t for t in texts]):
        if len(vec) != cfg["dim"]:
            raise EmbedError(
                f"向量维度不符：模型输出 {len(vec)} 维，配置为 {cfg['dim']} 维。"
                f"请检查 {ENV_MODEL} 与 {ENV_DIM} 配置一致性"
            )
        out.append(struct.pack("f" * len(vec), *vec))
    return out
