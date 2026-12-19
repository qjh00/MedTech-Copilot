# -*- coding: utf-8 -*-
"""PromptRegistry 提示词注册表加载器（T-03）。

职责（FR-C-002、BR-013、提示词规范）：
  1. 业务代码只传 prompt_id（+可选 version），一律经本模块加载，禁止业务代码拼接提示词；
  2. 加载即校验：文件存在性 + SHA-256 内容指纹比对（不符报错拒载，E-11 口径）；
  3. 变量白名单：渲染只接受注册表声明的变量，白名单外变量/缺失变量/模板占位符漂移均报错；
  4. 运行记录三元组：prompt_triple() 提供 prompt_id/version/sha256 供 run_logs 落库。
切换/回滚版本只改注册表 status 指针，不改本文件、不改业务代码。
"""
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

# backend/app/ai/prompt_registry.py -> parents[3] = 项目根目录
PROJECT_ROOT = Path(__file__).resolve().parents[3]

REQUIRED_FIELDS = ("prompt_id", "version", "file", "schema_version",
                   "model_family", "status", "sha256", "changelog", "updated_at")

# 仅匹配 {identifier} 占位符；JSON 示例等其他花括号内容原样保留
_PLACEHOLDER_RE = re.compile(r"(?<!\{)\{([a-z_][a-z0-9_]*)\}(?!\})")


class PromptValidationError(Exception):
    """提示词加载/渲染校验失败（E-11：加载失败报错，不调模型）。"""


@dataclass(frozen=True)
class PromptArtifact:
    """提示词产物：文本 + 可追溯三元组（prompt_id/version/sha256）。"""

    text: str
    prompt_id: str
    version: str
    sha256: str
    variables: tuple = ()


class PromptRegistry:
    """提示词注册表。registry_path 默认工作区 prompts/registry.yaml。"""

    DEFAULT_REGISTRY_PATH = PROJECT_ROOT / "prompts" / "registry.yaml"

    def __init__(self, registry_path=None):
        self.registry_path = Path(registry_path or self.DEFAULT_REGISTRY_PATH)
        if not self.registry_path.exists():
            raise PromptValidationError(f"注册表不存在: {self.registry_path}")
        self.prompts_dir = self.registry_path.parent
        self._records = self._parse_and_validate()

    def _parse_and_validate(self) -> dict:
        data = yaml.safe_load(self.registry_path.read_text(encoding="utf-8"))
        records = {}
        actives = {}
        for r in data.get("prompts", []):
            for f in REQUIRED_FIELDS:
                if r.get(f) in (None, ""):
                    raise PromptValidationError(
                        f"注册表记录缺字段 {f}: prompt_id={r.get('prompt_id')}")
            if r["status"] not in ("active", "deprecated", "draft"):
                raise PromptValidationError(f"status 非法: {r}")
            key = (r["prompt_id"], r["version"])
            records[key] = r
            if r["status"] == "active":
                actives[r["prompt_id"]] = actives.get(r["prompt_id"], 0) + 1
        for pid, n in actives.items():
            if n != 1:
                raise PromptValidationError(f"{pid} 的 active 版本数应为 1，实际 {n}")
        return records

    def _pick_record(self, prompt_id: str, version: str | None) -> dict:
        if version is not None:
            rec = self._records.get((prompt_id, version))
            if rec is None:
                raise PromptValidationError(f"注册表无此记录: {prompt_id} {version}")
            return rec
        for (pid, _), rec in self._records.items():
            if pid == prompt_id and rec["status"] == "active":
                return rec
        raise PromptValidationError(f"无 active 版本: {prompt_id}")

    @staticmethod
    def template_placeholders(text: str) -> list:
        """提取模板占位符名列表（仅 {identifier} 形式）。"""
        return sorted(set(_PLACEHOLDER_RE.findall(text)))

    def load_prompt(self, prompt_id: str, version: str | None = None) -> PromptArtifact:
        """加载指定版本（默认 active 版），加载即校验文件存在性 + SHA-256 + 变量一致性。"""
        rec = self._pick_record(prompt_id, version)
        path = self.prompts_dir / rec["file"]
        if not path.exists():
            raise PromptValidationError(f"提示词文件缺失: {rec['file']}（注册表指向的文件不存在）")
        text = path.read_text(encoding="utf-8")
        actual = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if actual != rec["sha256"]:
            raise PromptValidationError(
                f"{rec['file']} sha256 指纹不符：注册表 {rec['sha256'][:12]}…"
                f" 实际 {actual[:12]}…（文件被改动？须新建版本，禁止原地修改）")
        whitelist = tuple(rec.get("variables", ()))
        placeholders = set(self.template_placeholders(text))
        if placeholders != set(whitelist):
            raise PromptValidationError(
                f"{rec['file']} 模板占位符与白名单不一致: 模板={sorted(placeholders)} 白名单={sorted(whitelist)}")
        return PromptArtifact(text=text, prompt_id=rec["prompt_id"],
                              version=rec["version"], sha256=rec["sha256"],
                              variables=whitelist)

    def prompt_triple(self, prompt_id: str, version: str | None = None) -> dict:
        """运行记录三元组（FR-C-004）：prompt_id / version / sha256。"""
        art = self.load_prompt(prompt_id, version)
        return {"prompt_id": art.prompt_id, "version": art.version, "sha256": art.sha256}

    def render_prompt(self, prompt_id: str, variables: dict,
                      version: str | None = None) -> PromptArtifact:
        """按白名单渲染模板；越权变量、缺变量均拒绝（禁止用户输入拼成指令）。"""
        art = self.load_prompt(prompt_id, version)
        whitelist = set(art.variables)
        provided = set(variables or {})
        unknown = provided - whitelist
        if unknown:
            raise PromptValidationError(
                f"{prompt_id} 渲染含白名单外变量: {sorted(unknown)}（白名单={sorted(whitelist)}）")
        missing = whitelist - provided
        if missing:
            raise PromptValidationError(f"{prompt_id} 渲染缺变量: {sorted(missing)}")
        text = art.text
        for name in whitelist:
            text = text.replace("{" + name + "}", str(variables[name]))
        return PromptArtifact(text=text, prompt_id=art.prompt_id, version=art.version,
                              sha256=art.sha256, variables=art.variables)
