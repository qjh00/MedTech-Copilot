# -*- coding: utf-8 -*-
"""T-03 PromptRegistry 注册表测试（TDD 先行）。

四类场景：
  正常：注册表结构齐全、加载返回文本+三元组（prompt_id/version/sha256）；
  安全：篡改提示词文件 → 加载失败且报错清晰（SHA-256 指纹校验）；
  异常：注册表指向的文件缺失 → 加载失败且报错清晰；
  安全：提示词文件不含密钥/绝对路径/连接串（提示词规范第 10 条）。
"""
import hashlib
import re
import shutil

import pytest
import yaml

from app.ai.prompt_registry import PromptRegistry, PromptValidationError

REQUIRED_FIELDS = ("prompt_id", "version", "file", "schema_version",
                   "model_family", "status", "sha256", "changelog", "updated_at")


def _registry_records():
    data = yaml.safe_load(
        (PromptRegistry.DEFAULT_REGISTRY_PATH).read_text(encoding="utf-8"))
    return data["prompts"]


def test_registry_structure():
    """注册表结构：9 个规范字段齐全、状态合法、每个 prompt_id 恰有一个 active、命名合规。"""
    records = _registry_records()
    assert len(records) >= 3
    actives = {}
    for r in records:
        for f in REQUIRED_FIELDS:
            assert r.get(f) not in (None, ""), f"记录缺字段 {f}: {r}"
        assert r["status"] in ("active", "deprecated", "draft")
        assert re.fullmatch(r"v\d+", r["version"]), f"版本号不合规: {r['version']}"
        assert r["file"] == f"{r['prompt_id']}.{r['version']}.md", f"文件名不合规: {r['file']}"
        assert re.fullmatch(r"[0-9a-f]{64}", r["sha256"]), f"sha256 不合规: {r['prompt_id']}"
        if r["status"] == "active":
            actives[r["prompt_id"]] = actives.get(r["prompt_id"], 0) + 1
    for pid, n in actives.items():
        assert n == 1, f"{pid} 的 active 版本数应为 1，实际 {n}"


def test_load_success_and_triple():
    """正常加载：文本非空，三元组与文件实际内容指纹一致。"""
    reg = PromptRegistry()
    for pid in ("P-CHAT-001", "P-EXTRACT-001", "P-CLASSIFY-001"):
        art = reg.load_prompt(pid)
        assert art.text.strip(), f"{pid} 文本为空"
        actual = hashlib.sha256(art.text.encode("utf-8")).hexdigest()
        assert art.sha256 == actual, f"{pid} 三元组指纹与内容不符"
        triple = reg.prompt_triple(pid)
        assert set(triple) == {"prompt_id", "version", "sha256"}
        assert triple["prompt_id"] == pid and triple["version"] == art.version
        # 指定历史版本可加载（复现/回滚口径）
        art_v1 = reg.load_prompt(pid, version="v1")
        assert art_v1.version == "v1"


def test_v2_registered_v1_retained():
    """T-33 版本流程：v2 已登记（指纹/changelog/日期齐全）且 v1 保留可回滚，
    指定版本加载返回正确三元组。"""
    records = {(r["prompt_id"], r["version"]): r for r in _registry_records()}
    assert ("P-CHAT-001", "v1") in records, "v1 必须保留（回滚口径）"
    assert ("P-CHAT-001", "v2") in records, "v2 必须已登记"
    v2 = records[("P-CHAT-001", "v2")]
    assert v2["changelog"] and v2["updated_at"], "v2 changelog/updated_at 不得为空"
    reg = PromptRegistry()
    art = reg.load_prompt("P-CHAT-001", version="v2")
    assert art.sha256 == v2["sha256"], "加载即校验：指纹应一致（不一致会抛错）"
    assert art.version == "v2"


def test_extract_v2_registered_v1_retained():
    """T-41 版本流程：P-EXTRACT-001 v2 已登记（指纹/changelog/日期齐全）、v1 保留可回滚，
    active 指针指向 v2（时间口径修正版上岗）。"""
    records = {(r["prompt_id"], r["version"]): r for r in _registry_records()}
    assert ("P-EXTRACT-001", "v1") in records, "v1 必须保留（回滚口径）"
    assert ("P-EXTRACT-001", "v2") in records, "v2 必须已登记"
    v2 = records[("P-EXTRACT-001", "v2")]
    assert v2["changelog"] and v2["updated_at"], "v2 changelog/updated_at 不得为空"
    assert v2["status"] == "active"
    assert records[("P-EXTRACT-001", "v1")]["status"] == "deprecated"
    reg = PromptRegistry()
    art = reg.load_prompt("P-EXTRACT-001", version="v2")
    assert art.sha256 == v2["sha256"], "加载即校验：指纹应一致（不一致会抛错）"


def test_tampered_file_rejected(tmp_path):
    """篡改提示词文件 → 加载失败，报错含文件名与指纹说明（E-11 口径）。"""
    work = tmp_path / "prompts"
    shutil.copytree(PromptRegistry.DEFAULT_REGISTRY_PATH.parent, work)
    target = work / "P-CHAT-001.v1.md"
    target.write_text(target.read_text(encoding="utf-8") + "\n（篡改）", encoding="utf-8")

    reg = PromptRegistry(work / "registry.yaml")
    with pytest.raises(PromptValidationError) as e:
        # 显式版本加载（不依赖 active 指针指向哪个版本）：篡改历史版本同样必须被拒
        reg.load_prompt("P-CHAT-001", version="v1")
    msg = str(e.value)
    assert "P-CHAT-001.v1.md" in msg and "sha256" in msg.lower()


def test_missing_file_rejected(tmp_path):
    """注册表指向的文件缺失 → 加载失败且报错清晰。"""
    work = tmp_path / "prompts"
    shutil.copytree(PromptRegistry.DEFAULT_REGISTRY_PATH.parent, work)
    (work / "P-CLASSIFY-001.v1.md").unlink()

    reg = PromptRegistry(work / "registry.yaml")
    with pytest.raises(PromptValidationError) as e:
        reg.load_prompt("P-CLASSIFY-001")
    assert "P-CLASSIFY-001.v1.md" in str(e.value)


def test_prompt_files_have_no_secrets_or_paths():
    """提示词文件不得含密钥/绝对路径/连接串（提示词规范第 10 条红线）。"""
    pdir = PromptRegistry.DEFAULT_REGISTRY_PATH.parent
    bad_patterns = [
        re.compile(r"[A-Za-z]:[\\/]"),          # Windows 绝对路径
        re.compile(r"/(home|Users|root)/"),      # Unix 绝对路径
        re.compile(r"sk-[A-Za-z0-9]{8,}"),       # 形似密钥
        re.compile(r"(api[_-]?key|password|secret|token)\s*[:=]\s*\S+", re.I),
    ]
    for f in pdir.glob("*.md"):
        text = f.read_text(encoding="utf-8")
        for pat in bad_patterns:
            assert not pat.search(text), f"{f.name} 含禁用内容: {pat.pattern}"
