# -*- coding: utf-8 -*-
"""片段切分（T-10，确定性规则，决策 2 已裁定）。

规则（纯函数，无随机性）：
  1. 正文段落为最小单元，单段超长也不切开（保证语义完整、可回溯原文）；
  2. 仅合并"同标题路径 + 同页码"的连续正文（不跨页合并，页码归属不失真）；
  3. 合并后单片不超过 max_chars（约 500 字），超出则另起一片。

输出片段：{"heading_path": "a > b > c", "page_no": int|None, "para_no": int, "text": str}

para_no（D18 段落级引用）：片段首段在文档版次内正文段落的全局顺序号（1 起），
合并段落的片段首段号 + 段内偏移即可定位任意段落；编号纯确定性，重刷结果一致。
"""

DEFAULT_MAX_CHARS = 500


def chunk_items(items, max_chars=DEFAULT_MAX_CHARS):
    """把解析条目切成片段列表。

    每个片段含 clause_id：标题栈中各级编号用 "." 拼接（如 "3.2.1"）；
    无编号来源（如 docx、FAQ）返回 None。
    """
    chunks = []
    cur = None
    para_ord = 0  # 文档内正文段落全局序号（1 起）
    for it in items:
        if it.get("kind") != "body":
            continue
        para_ord += 1
        key = (" > ".join(it["path"]), it.get("page"))
        clause_path = it.get("clause_path", []) or []
        can_merge = (
            cur is not None
            and cur["key"] == key
            and len(cur["text"]) + len(it["text"]) + 1 <= max_chars
        )
        if can_merge:
            cur["text"] += "\n" + it["text"]
            continue
        if cur is not None:
            chunks.append(_finalize(cur))
        cur = {"key": key, "text": it["text"], "para_no": para_ord,
               "clause_path": clause_path}
    if cur is not None:
        chunks.append(_finalize(cur))
    return chunks


def _finalize(cur):
    heading_path, page_no = cur["key"]
    clause_path = cur.get("clause_path") or []
    # clause_id = 标题栈中最内层（最具体）的 clause_token
    # 因为 pdf 标题自身已带完整层级编号（如 "1.1 背景" 的 token="1.1"），
    # 直接取最后一层即可，不再拼接避免重复（["1", "1.1"]→取"1.1"，join 则错）
    clause_id = clause_path[-1] if clause_path else None
    return {"heading_path": heading_path, "page_no": page_no,
            "para_no": cur["para_no"], "text": cur["text"],
            "clause_id": clause_id}
