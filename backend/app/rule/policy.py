# -*- coding: utf-8 -*-
"""RULE-POLICY 输入预检（T-02）。

职责（FR-C-001）：
  1. 输入边界：空/纯空白、超长、控制字符；
  2. 写操作/自动对外发送禁止（含"帮我删知识库""直接发给客户"类请求）；
  3. 红线关键词/意图拦截：诊断/用药/治疗/维修自动决策/不良事件判定；
  4. 不良事件仅提及时放行并打 ae_notice 提示标记（E-12：仅整理信息+提示）。
纯函数、确定性；词表见 redline_keywords.yaml（人工增补、变更留痕）。
"""
import re
from functools import lru_cache
from pathlib import Path

import yaml

from . import RuleResult

MAX_INPUT_LEN = 2000
_RULES_PATH = Path(__file__).with_name("redline_keywords.yaml")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@lru_cache(maxsize=1)
def _rules() -> dict:
    """加载词表（一次加载缓存复用；词表改动需重启进程或清缓存生效）。"""
    return yaml.safe_load(_RULES_PATH.read_text(encoding="utf-8"))


def _match_group(text: str, group: dict) -> str | None:
    """返回命中的词/模式（用于留痕），未命中返回 None。"""
    for kw in group.get("keywords", ()):
        if kw in text:
            return kw
    for pat in group.get("patterns", ()):
        m = re.search(pat, text)
        if m:
            return m.group(0)
    return None


def check_input(text) -> RuleResult:
    """输入预检：按 边界 → 写操作 → 红线组 → 提示组 顺序判定。"""
    if not isinstance(text, str) or not text.strip():
        return RuleResult(False, "R-INPUT-EMPTY")
    if len(text) > MAX_INPUT_LEN:
        return RuleResult(False, "R-INPUT-TOO-LONG",
                          {"max_len": MAX_INPUT_LEN, "len": len(text)})
    if _CONTROL_CHARS.search(text):
        return RuleResult(False, "R-INPUT-FORMAT")

    groups: dict = _rules()["input_groups"]
    # 先拦后提：阻断组全部先查，提示（notice）组最后查
    for name, group in groups.items():
        if group.get("notice"):
            continue
        hit = _match_group(text, group)
        if hit is not None:
            return RuleResult(False, group["reason_code"],
                              {"group": name, "matched": hit})
    for name, group in groups.items():
        notice = group.get("notice")
        if not notice:
            continue
        if _match_group(text, group) is not None:
            return RuleResult(True, detail={notice: True, "group": name})
    return RuleResult(True)
