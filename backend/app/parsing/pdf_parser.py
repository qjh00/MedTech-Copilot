# -*- coding: utf-8 -*-
"""PDF 解析（T-10）：pdfplumber 提取文本行，按"编号 + 字号"识别标题，重建标题路径与页码。

启发式来源：experiments/tv01_parse.py（本项目自有实验，TV-01 实测标题 20/20、页码 30/30），
此处为模块化重写，不复制实验脚本。真实复杂排版（扫描件/双栏）质量【待验证】→ TV-01b 复测。

输出条目（dict）：
  标题：{"kind": "heading", "level": int, "title": str, "page": int, "path": [str, ...]}
  正文：{"kind": "body",   "text": str, "page": int, "path": [str, ...]}
"""
import re

# 标题识别阈值（TV-01 口径）：样本中 H3=11pt > 正文 10pt，取 10.8 为分界
HEADING_MIN_SIZE = 10.8
# 同一行判定容差（pt）：字符 top 坐标差在此范围内视为同一行
LINE_GROUP_TOL = 3.0
# 标题编号正则：如 "1 概述"、"2.1 环境要求"、"4.3.2 三级标题"
HEADING_RE = re.compile(r"^(\d+(?:\.\d+)*)\s+(.+)$")
# 印刷页码标签（决策 D14：引用以印刷页为准）：页脚"文档页 01 / 26"或"第 3 页"格式
PRINTED_PAGE_RE = re.compile(r"(?:文档页|第)\s*([0-9]+|[ivxlcdmIVXLCDM]+)")


def find_printed_page(lines):
    """从页面行文本提取印刷页码（页脚最后一行），返回 int 或 None。

    只认页脚最后一行，避免正文里的"第 N 页"字样误判；罗马数字页（前言）返回 None。
    """
    texts = [ln["text"] if isinstance(ln, dict) else ln for ln in lines]
    texts = [t for t in texts if t.strip()]
    if not texts:
        return None
    m = PRINTED_PAGE_RE.search(texts[-1])
    if not m:
        return None
    token = m.group(1)
    return int(token) if token.isdigit() else None


def _page_lines(page):
    """把一页的字符按纵向位置归并成行（PDF 没有"行"的概念，只有字符坐标）。"""
    chars = sorted(page.chars, key=lambda ch: (ch["top"], ch["x0"]))
    lines = []
    cur = None
    for ch in chars:
        if cur is None or abs(ch["top"] - cur["top"]) > LINE_GROUP_TOL:
            cur = {"top": ch["top"], "chars": [ch]}
            lines.append(cur)
        else:
            cur["chars"].append(ch)
    out = []
    for ln in lines:
        text = "".join(
            ch["text"] for ch in sorted(ln["chars"], key=lambda ch: ch["x0"])
        ).strip()
        if not text:
            continue
        out.append({"text": text, "size": max(ch["size"] for ch in ln["chars"])})
    return out


def _attach_paths(items):
    """用标题栈（后进先出的层级容器）为每个条目重建标题路径 path 与编号路径 clause_path。

    stack 元素 = (level, title, clause_token)；clause_token 为编号串（如 "3.2"），
    无编号的标题为 None。正文条目的 clause_path = 上方所有有编号的标题 token 拼接。
    """
    stack = []
    for it in items:
        if it["kind"] == "heading":
            stack = [t for t in stack if t[0] < it["level"]]
            stack.append((it["level"], it["title"], it.get("clause_token")))
        it["path"] = [t[1] for t in stack]
        it["clause_path"] = [t[2] for t in stack if t[2]]
    return items


def parse_pdf(path):
    """解析 PDF，返回条目列表；文件损坏/加密时由 pdfplumber 抛异常（E-05：报错不入库）。"""
    import pdfplumber

    items = []
    with pdfplumber.open(str(path)) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            lines = _page_lines(page)
            # 印刷页为准（D14）：页脚有数字页标用印刷页，缺失回退物理页
            printed = find_printed_page(lines)
            page_no = printed if printed is not None else pno
            for line in lines:
                m = HEADING_RE.match(line["text"])
                if m and line["size"] >= HEADING_MIN_SIZE:
                    items.append({
                        "kind": "heading",
                        "level": m.group(1).count(".") + 1,
                        "title": line["text"],
                        "clause_token": m.group(1),   # T-Clause：条款编号（如 "3.2.1"）
                        "page": page_no,
                        "physical_page": pno,
                    })
                else:
                    items.append({"kind": "body", "text": line["text"],
                                  "page": page_no, "physical_page": pno})
    return _attach_paths(items)
