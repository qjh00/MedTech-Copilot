# -*- coding: utf-8 -*-
"""配置管理（T-01）。

只从环境变量（或工作区 .env 文件）读取配置，密钥不写代码（NFR-006）。
备份目录强制落在工作区 backup/，拒绝 C 盘路径（用户规则一）。
"""
import os
from dataclasses import dataclass
from pathlib import Path

# backend/app/config.py -> parents[2] = 项目根目录
PROJECT_ROOT = Path(__file__).resolve().parents[2]

ENV_DB_PATH = "MEDTECH_DB_PATH"
ENV_BACKUP_DIR = "MEDTECH_BACKUP_DIR"

# P0/D22：LoRA 微调模型端点（G3，无 RAG）。与 dashscope 配置分离，便于并存与回退。
ENV_LLM_PROVIDER = "LLM_PROVIDER"          # dashscope | lora（默认 dashscope，验证后切 lora）
ENV_LORA_BASE_URL = "LLM_LORA_BASE_URL"    # LoRA OpenAI 兼容端点 base（如 AutoDL SSH 转发 http://127.0.0.1:18000/v1）
ENV_LORA_MODEL = "LLM_LORA_MODEL"          # 端点服务的模型名
ENV_LORA_TIMEOUT = "LLM_LORA_TIMEOUT"      # LoRA 调用超时秒（默认 15，比 dashscope 短以便快速回退）
ENV_LORA_API_KEY = "LLM_LORA_API_KEY"      # 可选；LLaMA-Factory 本地端点通常无需，留空则不发鉴权头
# iter-v4 C6：LoRA 失败重试预算与熔断（连续失败后短时间直接回退备用模型）
ENV_LORA_MAX_RETRIES = "LLM_LORA_MAX_RETRIES"            # 默认 1（最多 2 次尝试）
ENV_LORA_BREAKER_THRESHOLD = "LLM_LORA_BREAKER_THRESHOLD"  # 默认 3 次连续失败触发；设 0 关闭熔断
ENV_LORA_BREAKER_COOLDOWN = "LLM_LORA_BREAKER_COOLDOWN"    # 熔断冷却秒，默认 300

# iter-v1 新增：检索参数可配置（§3.1 Spec）
ENV_RRF_K = "MEDTECH_RRF_K"                # RRF 融合 k（默认 60）
ENV_RERANK_CANDIDATES = "MEDTECH_RERANK_CANDIDATES"  # 重排窗口（默认 70）
ENV_ENABLE_RERANK = "MEDTECH_ENABLE_RERANK"         # 真重排开关（默认 true）

# R2-2：Query Rewriting 查询改写开关（默认 true；rewrite 失败自动降级，零影响）
ENV_ENABLE_REWRITE = "MEDTECH_ENABLE_REWRITE"       # 查询改写开关（默认 true）

DEFAULT_LLM_PROVIDER = "dashscope"
DEFAULT_LORA_TIMEOUT = 15.0
DEFAULT_LORA_MAX_RETRIES = 1
DEFAULT_LORA_BREAKER_THRESHOLD = 3
DEFAULT_LORA_BREAKER_COOLDOWN_S = 300.0
DEFAULT_RRF_K = 60
# iter-v4 T7 实证（2026-12-19）：
# - 10 题全链路（80→30）：hit_rate@5 1.0 不降，answer_expected_correct 3/8（基线 2/8），
#   retrieve p50 11231→6017ms（-46.4%）；retrieval-only 扫描 p50 16.1s→4.4s（-72%）。
# - 20 候选更快但更保守选 30。仍可用环境变量 MEDTECH_RERANK_CANDIDATES 覆盖。
DEFAULT_RERANK_CANDIDATES = 30
DEFAULT_ENABLE_RERANK = True
# R2-2：Query Rewriting 查询改写开关
# 实测评估（2026-12-18 golden_set 30 题对照）：rewrite 对检索命中率零增益（100%=100%），
# body_hit_rate 反降 3.4%，拒答题多 1 道。默认关闭，用户可通过环境变量 MEDTECH_ENABLE_REWRITE=true 开启。
DEFAULT_ENABLE_REWRITE = False


@dataclass(frozen=True)
class Settings:
    """运行配置（不可变对象，避免运行中被误改）。"""

    project_root: Path
    db_path: Path
    backup_dir: Path
    llm_provider: str
    lora_base_url: str | None
    lora_model: str | None
    lora_timeout: float
    lora_api_key: str
    lora_max_retries: int = 1
    lora_breaker_threshold: int = 3
    lora_breaker_cooldown_s: float = 300.0
    rrf_k: int = 60
    rerank_candidates: int = 70
    enable_rerank: bool = True
    enable_rewrite: bool = False  # R2-2：查询改写开关（默认关闭）
    external_push_adapter: str = "mock"  # T-Push-1：外部工单系统适配器名


def _load_dotenv(root: Path) -> dict:
    """极简 .env 解析：KEY=VALUE 行，# 注释；不引第三方依赖。"""
    values = {}
    env_file = root / ".env"
    if not env_file.exists():
        return values
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def _is_c_drive(path: Path) -> bool:
    return str(path.resolve()).lower().startswith("c:")


def load_settings(env: dict | None = None) -> Settings:
    """组装配置。优先级：显式 env 参数 > 环境变量 > .env 文件 > 默认值。

    异常与安全边界：备份目录位于 C 盘时抛 ValueError（拒绝执行）。
    """
    merged = dict(_load_dotenv(PROJECT_ROOT))
    merged.update(os.environ if env is None else env)

    db_path = Path(merged.get(ENV_DB_PATH) or PROJECT_ROOT / "data" / "medtech.db")
    backup_dir = Path(merged.get(ENV_BACKUP_DIR) or PROJECT_ROOT / "backup")

    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path
    if not backup_dir.is_absolute():
        backup_dir = PROJECT_ROOT / backup_dir

    if _is_c_drive(backup_dir):
        raise ValueError(
            f"备份目录禁止位于 C 盘: {backup_dir}（须使用工作区 backup/）"
        )

    provider = (merged.get(ENV_LLM_PROVIDER) or DEFAULT_LLM_PROVIDER).strip().lower()
    if provider not in ("dashscope", "lora"):
        provider = DEFAULT_LLM_PROVIDER
    lora_base_url = (merged.get(ENV_LORA_BASE_URL) or "").strip().rstrip("/") or None
    lora_model = (merged.get(ENV_LORA_MODEL) or "").strip() or None
    try:
        lora_timeout = float(merged.get(ENV_LORA_TIMEOUT) or DEFAULT_LORA_TIMEOUT)
    except (TypeError, ValueError):
        lora_timeout = DEFAULT_LORA_TIMEOUT
    lora_api_key = (merged.get(ENV_LORA_API_KEY) or "").strip()

    try:
        lora_max_retries = max(0, int(merged.get(ENV_LORA_MAX_RETRIES)
                                     if merged.get(ENV_LORA_MAX_RETRIES) not in (None, "")
                                     else DEFAULT_LORA_MAX_RETRIES))
    except (TypeError, ValueError):
        lora_max_retries = DEFAULT_LORA_MAX_RETRIES
    try:
        lora_breaker_threshold = max(0, int(merged.get(ENV_LORA_BREAKER_THRESHOLD)
                                           if merged.get(ENV_LORA_BREAKER_THRESHOLD) not in (None, "")
                                           else DEFAULT_LORA_BREAKER_THRESHOLD))
    except (TypeError, ValueError):
        lora_breaker_threshold = DEFAULT_LORA_BREAKER_THRESHOLD
    try:
        lora_breaker_cooldown_s = max(0.0, float(merged.get(ENV_LORA_BREAKER_COOLDOWN)
                                                 if merged.get(ENV_LORA_BREAKER_COOLDOWN) not in (None, "")
                                                 else DEFAULT_LORA_BREAKER_COOLDOWN_S))
    except (TypeError, ValueError):
        lora_breaker_cooldown_s = DEFAULT_LORA_BREAKER_COOLDOWN_S

    try:
        rrf_k = int(merged.get(ENV_RRF_K) or DEFAULT_RRF_K)
    except (TypeError, ValueError):
        rrf_k = DEFAULT_RRF_K
    try:
        rerank_candidates = int(merged.get(ENV_RERANK_CANDIDATES) or DEFAULT_RERANK_CANDIDATES)
    except (TypeError, ValueError):
        rerank_candidates = DEFAULT_RERANK_CANDIDATES
    enable_rerank_raw = (merged.get(ENV_ENABLE_RERANK) or "").strip().lower()
    if enable_rerank_raw in ("1", "true", "yes", "on"):
        enable_rerank = True
    elif enable_rerank_raw in ("0", "false", "no", "off"):
        enable_rerank = False
    else:
        enable_rerank = DEFAULT_ENABLE_RERANK
    enable_rewrite_raw = (merged.get(ENV_ENABLE_REWRITE) or "").strip().lower()
    if enable_rewrite_raw in ("1", "true", "yes", "on"):
        enable_rewrite = True
    elif enable_rewrite_raw in ("0", "false", "no", "off"):
        enable_rewrite = False
    else:
        enable_rewrite = DEFAULT_ENABLE_REWRITE

    return Settings(
        project_root=PROJECT_ROOT,
        db_path=db_path.resolve(),
        backup_dir=backup_dir.resolve(),
        llm_provider=provider,
        lora_base_url=lora_base_url,
        lora_model=lora_model,
        lora_timeout=lora_timeout,
        lora_api_key=lora_api_key,
        lora_max_retries=lora_max_retries,
        lora_breaker_threshold=lora_breaker_threshold,
        lora_breaker_cooldown_s=lora_breaker_cooldown_s,
        rrf_k=rrf_k,
        rerank_candidates=rerank_candidates,
        enable_rerank=enable_rerank,
        enable_rewrite=enable_rewrite,
    )
