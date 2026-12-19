# -*- coding: utf-8 -*-
"""文档解析层（T-10）：PDF/Word → 结构化条目（标题/正文 + 页码 + 标题路径）→ 片段。

纯解析与切分，不碰数据库；依赖仅 pdfplumber / python-docx（TS-06 宽松许可口径）。
"""
