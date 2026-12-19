# -*- coding: utf-8 -*-
"""pytest 共享配置：把 backend/ 加入导包路径，使测试可直接 import app、scripts 模块。

向量桩口径（T-11）：
  - 默认给 embed.embed_texts 打确定性假向量桩（同一文本恒定向量，快、可复现），
    避免既有测试被真实模型拖慢；
  - 需要真实 bge-m3 的测试（黄金回归、模型配置错误等）请求 real_embed 夹具，
    该夹具用真实模型并按文本缓存向量（同一问题跨测试只编码一次）。
"""
import hashlib
import math
import os
import random
import sqlite3
import struct
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "scripts"))


def _isolate_default_database() -> None:
    """整个 pytest 进程使用开发库的一次性一致性副本，禁止默认路径写开发库。

    必须在测试模块导入 app.main 之前执行：模块级 `app = create_app()` 会固定
    db_path。显式传入 tmp_path 的测试不受影响；真实冒烟同样只能写副本。
    """
    # 即使外部 shell 已把 MEDTECH_DB_PATH 指向开发库，pytest 也强制改用副本。
    source = ROOT / "data" / "medtech.db"
    if not source.exists():
        return
    runtime_dir = ROOT / "backup" / "pytest-runtime" / (
        datetime.now().strftime("%Y%m%d_%H%M%S_%f") + f"_{os.getpid()}")
    runtime_dir.mkdir(parents=True, exist_ok=False)
    target = runtime_dir / "medtech.db"
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"pytest 隔离副本完整性检查失败：{result}")
    finally:
        dst.close()
        src.close()
    os.environ["MEDTECH_DB_PATH"] = str(target)
    print(f"[pytest-db] isolated copy -> {target}")


_isolate_default_database()


def _sync_user_env() -> None:
    r"""Windows：把主机用户级环境变量（注册表 HKCU:\Environment）的模型接入配置
    同步到当前进程（权威来源，API KEY 使用规则见 docs/deployment.md）。

    根因（真实前科 T-30/T-52）：测试进程可能继承 IDE 的失效旧密钥副本（401 auth），
    用户级注册表值才是负责人维护的权威值。仅在存在用户级值时覆盖；非 Windows 或
    读取失败时静默跳过（不影响任何既有测试）。"""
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


_sync_user_env()


def _fake_embed_texts(texts, is_query=False, dim=1024):
    """确定性假向量：md5 播种随机数→归一化→float32 字节串（与真实口径同格式）。"""
    out = []
    for t in texts:
        seed = int(hashlib.md5(t.encode("utf-8")).hexdigest(), 16)
        rng = random.Random(seed)
        vals = [rng.uniform(-1.0, 1.0) for _ in range(dim)]
        norm = math.sqrt(sum(v * v for v in vals)) or 1.0
        out.append(struct.pack("f" * dim, *[v / norm for v in vals]))
    return out


@pytest.fixture(scope="session")
def real_embed():
    """使用真实向量模型（按文本缓存）。请求本夹具的测试不会被打假向量桩。"""
    from app.ai import embed as embed_mod

    original = embed_mod.embed_texts
    memo = {}

    def cached(texts, is_query=False):
        missing = [t for t in texts if (t, is_query) not in memo]
        if missing:
            for key, vec in zip(
                [(t, is_query) for t in missing], original(missing, is_query=is_query)
            ):
                memo[key] = vec
        return [memo[(t, is_query)] for t in texts]

    embed_mod.embed_texts = cached
    yield True
    embed_mod.embed_texts = original


@pytest.fixture(scope="session")
def real_rerank():
    """使用真实重排打分（不打桩）。请求本夹具的测试不会被打假打分桩。"""
    yield True


@pytest.fixture(autouse=True)
def _stub_reranker(request, monkeypatch):
    """默认给 reranker.score_pairs 打保序假打分（快、可复现，不加载真模型）。

    保序口径：分数随候选位次递减，重排后顺序与 RRF 融合顺序一致，
    既有测试行为零变化；需要真实重排的测试请求 real_rerank 夹具。
    """
    if "real_rerank" in request.fixturenames:
        yield
        return
    from app.ai import reranker as reranker_mod

    def _fake_score_pairs(query, texts):
        return [float(len(texts) - i) for i in range(len(texts))]

    monkeypatch.setattr(reranker_mod, "score_pairs", _fake_score_pairs)
    yield


@pytest.fixture(autouse=True)
def _stub_embed(request, monkeypatch):
    """默认打假向量桩；请求 real_embed 的测试保持真实模型。"""
    if "real_embed" in request.fixturenames:
        yield
        return
    from app.ai import embed as embed_mod

    monkeypatch.setattr(embed_mod, "embed_texts", _fake_embed_texts)
    yield


@pytest.fixture(autouse=True)
def _reset_lora_breaker_state():
    """iter-v4：每个测试前后清空 LoRA 熔断器，避免跨测试状态污染。"""
    from app.svc import wo as wo_mod
    wo_mod._reset_lora_breaker()
    yield
    wo_mod._reset_lora_breaker()


@pytest.fixture(autouse=True)
def _isolate_provider_from_dotenv(monkeypatch):
    """测试隔离：固定 LLM_PROVIDER=dashscope，避免生产 .env 设 lora 时，
    不传 provider 的测试去打真实 LoRA 端点（2026-12-12 真实前科：.env 配
    lora 后 6 个 legacy 默认路径测试被污染）。需要 lora 的测试显式传
    provider="lora" 或注入 lora_gateway，不受本 fixture 影响（显式参数优先）。"""
    monkeypatch.setenv("LLM_PROVIDER", "dashscope")
    yield
