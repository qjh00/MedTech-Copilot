# -*- coding: utf-8 -*-
"""Word 解析（T-10）：python-docx 读段落，Heading 样式即标题层级。

Word 没有固定页码（排版随环境变化），故条目 page 记 None；
溯源粒度为"文档-版本-标题路径"（FR-A-001 口径，页码仅 PDF 提供）。
"""


def _attach_paths(items):
    stack = []
    for it in items:
        if it["kind"] == "heading":
            stack = [t for t in stack if t[0] < it["level"]]
            stack.append((it["level"], it["title"]))
        it["path"] = [t for _, t in stack]
    return items


def parse_docx(path):
    """解析 Word，返回条目列表（与 pdf_parser 同构）；文件损坏时 python-docx 抛异常。

    按文档顺序遍历正文元素：段落 + 原生表格（Document.paragraphs 不含表格内容，
    TV-01b 实测会静默丢弃表格正文，故必须显式遍历表格）。
    """
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = Document(str(path))
    items = []
    for child in d.element.body.iterchildren():
        if child.tag.endswith("}p"):
            para = Paragraph(child, d)
            text = para.text.strip()
            if not text:
                continue
            style = para.style.name
            if style.startswith("Heading"):
                level = int(style.split()[-1])
                items.append({"kind": "heading", "level": level, "title": text, "page": None})
            else:
                items.append({"kind": "body", "text": text, "page": None})
        elif child.tag.endswith("}tbl"):
            table = Table(child, d)
            seen_cells = set()
            for row in table.rows:
                for cell in row.cells:
                    # 合并单元格会被 python-docx 重复展开，按底层节点去重。
                    # 注意：必须持有节点对象本身，不能用 id()——对象回收后地址会复用，
                    # 会造成随机丢格（TV-01b 实测踩坑）。
                    if cell._tc in seen_cells:
                        continue
                    seen_cells.add(cell._tc)
                    text = cell.text.strip()
                    if text:
                        items.append({"kind": "body", "text": text, "page": None})
    return _attach_paths(items)
