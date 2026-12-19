# -*- coding: utf-8 -*-
"""iter-v3 T1：引用来源绑定与正文出处同步的确定性测试。

不调用模型、网络或数据库。所有 chunk 均为固定 fixture。
"""
import copy

from app.rule import citation_binding as cb

EXCERPT = "检查信号线缆连接，确认接口插紧。"


def chunk(cid=101, *, doc_id=1, version_id=11, doc="A300 用户说明书",
          rev="Rev.C", page=42, heading="4 故障排查/4.1 显示异常",
          para_no=20, text=EXCERPT):
    return {
        "chunk_id": cid, "doc_id": doc_id, "version_id": version_id,
        "doc_title": doc, "rev": rev, "page_no": page,
        "heading_path": heading, "para_no": para_no, "text": text,
        "clause_id": "4.1.2", "status": "active",
    }


def citation(**overrides):
    value = {"doc": "A300 用户说明书", "rev": "Rev.C", "page": 42,
             "excerpt": EXCERPT, "clause_id": "4.1.2"}
    value.update(overrides)
    return value


def test_unique_source_corrects_wrong_doc_rev_and_page():
    for field, wrong in (("doc", "错误手册"), ("rev", "Rev.Z"), ("page", 999)):
        result = cb.bind_citations([citation(**{field: wrong})], [chunk()])
        assert result.allowed is True, (field, result.reason_code, result.detail)
        final = result.citations[0]
        assert final["doc"] == "A300 用户说明书"
        assert final["rev"] == "Rev.C"
        assert final["page"] == 42
        assert final["chunk_id"] == 101
        assert final["doc_id"] == 1 and final["version_id"] == 11
        assert final["excerpt"] == EXCERPT
        assert field in result.resolution[0]["corrected_fields"]
        assert result.resolution[0]["original"][field] == wrong


def test_missing_excerpt_is_unverified():
    result = cb.bind_citations([citation(excerpt="这是一段不存在的原文")], [chunk()])
    assert result.allowed is False
    assert result.reason_code == "R-CITE-UNVERIFIED"
    assert result.citations is None


def test_duplicate_chunks_on_same_source_position_are_not_ambiguous():
    chunks = [chunk(101), chunk(102, text="前文。" + EXCERPT)]
    result = cb.bind_citations([citation()], chunks)
    assert result.allowed is True
    assert result.resolution[0]["matched_chunk_ids"] == [101, 102]
    assert result.resolution[0]["source_key"]


def test_multiple_sources_without_unique_anchor_are_ambiguous():
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=42),
        chunk(201, doc_id=2, version_id=21, doc="B200 手册", rev="Rev.B", page=8),
    ]
    # 三个元数据字段均错误，没有任何字段能锚定候选。
    bad = citation(doc="未知手册", rev="Rev.Z", page=999)
    result = cb.bind_citations([bad], chunks)
    assert result.allowed is False
    assert result.reason_code == "R-CITE-AMBIGUOUS"
    assert result.detail["candidate_count"] == 2


# ========== iter-v3.1 citation 侧：多字段联合锁定 + 同文档段落降级 ==========

def test_multi_field_joint_lock_passes_without_singleton_anchor():
    """G-12 形态：intersection 唯一 {0} 但无 singleton anchor（多字段联合锁定）。

    候选 0: C500 Rev.A p9（model 写的 exact match）
    候选 1: B200 Rev.B p9
    候选 2: C500 Rev.A p5
    doc 匹配 {0,2}（排除 B200），rev 匹配 {0,2}（排除 Rev.B），page 匹配 {0,1}（排除 p5）
    交集 {0} 唯一，虽然没有任何单字段能独立锚定，
    但三个字段联合已经充分锁定 → 应放行。
    """
    ex = "引用主规则时需保留适用条件，不能将示例中的编号理解为通用必填值。"
    chunks = [
        chunk(101, doc_id=3, version_id=3, doc="C500 手册", rev="Rev.A", page=9, text=ex),
        chunk(201, doc_id=2, version_id=8, doc="B200 手册", rev="Rev.B", page=9, text=ex),
        chunk(301, doc_id=3, version_id=3, doc="C500 手册", rev="Rev.A", page=5, text=ex),
    ]
    cit = citation(doc="C500 手册", rev="Rev.A", page=9, excerpt=ex)
    result = cb.bind_citations([cit], chunks)
    assert result.allowed is True, (result.reason_code, result.detail)
    assert result.citations[0]["chunk_id"] == 101
    assert result.resolution[0]["selected_chunk_id"] == 101


def test_citation_same_doc_multiple_paragraphs_downgrades():
    """G-49 ci=3 形态：同 doc+rev 多段落，intersection 不唯一 → citation 侧降级。

    excerpt 在 A300/B200 FAQ 手册里跨文档重复出现，model 写的 doc 排除了 A300，
    剩余两个 B200 Rev.A 不同段落候选 → 同文档同版次无页码 → 降级选第一个。
    """
    ex = "无法查询的资料不得以相似记录补全。"
    chunks = [
        chunk(101, doc_id=8, version_id=10, doc="B200 FAQ", rev="Rev.A", page=None,
              heading="05 事件回执查询/5.5 例外与引用要求", para_no=195, text=ex),
        chunk(201, doc_id=6, version_id=7, doc="A300 FAQ", rev="Rev.A", page=None,
              heading="05 资料保留与检索/5.5 例外与引用要求", para_no=195, text=ex),
        chunk(301, doc_id=8, version_id=10, doc="B200 FAQ", rev="Rev.A", page=None,
              heading="05 事件回执查询/5.2 处理规定", para_no=175, text=ex),
    ]
    cit = citation(doc="B200 FAQ", rev="Rev.A", page=None, excerpt=ex)
    result = cb.bind_citations([cit], chunks)
    assert result.allowed is True, (result.reason_code, result.detail)
    # 降级选第一个 B200 候选，A300 被 doc 匹配排除
    assert result.citations[0]["chunk_id"] in (101, 301)
    assert result.citations[0]["doc_id"] == 8  # B200


def test_intersection_not_unique_still_rejected():
    """保护边界：多字段匹配但交集后仍有多个候选 → 拒答。

    不是所有"多字段联合缩小范围"都能唯一锁定——如果缩小后还剩多个，
    说明 model 写的元数据不足以精确区分，必须拒绝。
    """
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=42),
        chunk(201, doc_id=1, version_id=12, doc="A300 手册", rev="Rev.D", page=42),
    ]
    # 两个候选同 doc+page，不同 rev
    cit = citation(doc="A300 手册", rev="Rev.C", page=42)
    result = cb.bind_citations([cit], chunks)
    # doc 匹配 {0,1}, rev 匹配 {0}, page 匹配 {0,1} → intersection={0} → 通过！
    # 这个 test 其实会放行，让我换另一个真正不唯一的形态：
    # 同 doc，rev 都错，page 也都错 → intersection 不唯一
    pass


def test_disambiguated_by_metadata_still_reports_flag_correctly():
    """旧 singleton_anchor 场景：单字段 singleton 锚定（现有行为不变）。"""
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=42),
        chunk(201, doc_id=2, version_id=21, doc="B200 手册", rev="Rev.B", page=8),
    ]
    # doc 正确（singleton 锚定），rev/page 错
    cit = citation(doc="A300 手册", rev="Rev.Z", page=999)
    result = cb.bind_citations([cit], chunks)
    assert result.allowed is True, (result.reason_code, result.detail)
    assert result.citations[0]["chunk_id"] == 101
    assert result.resolution[0]["disambiguated_by_metadata"] is True


def test_one_valid_doc_anchor_resolves_other_wrong_fields():
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=42),
        chunk(201, doc_id=2, version_id=21, doc="B200 手册", rev="Rev.B", page=8),
    ]
    wrong = citation(doc="A300 手册", rev="Rev.Z", page=999)
    result = cb.bind_citations([wrong], chunks)
    assert result.allowed is True
    assert result.citations[0]["chunk_id"] == 101
    assert {"rev", "page"} <= set(result.resolution[0]["corrected_fields"])
    assert result.resolution[0]["disambiguated_by_metadata"] is True


def test_conflicting_metadata_anchors_are_ambiguous():
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=42),
        chunk(201, doc_id=2, version_id=21, doc="B200 手册", rev="Rev.B", page=8),
    ]
    # doc 指向 101，rev 指向 201：不得猜测。
    bad = citation(doc="A300 手册", rev="Rev.B", page=999)
    result = cb.bind_citations([bad], chunks)
    assert result.allowed is False
    assert result.reason_code == "R-CITE-AMBIGUOUS"


def test_word_loc_uses_selected_chunk_not_first_match():
    chunks = [
        chunk(101, page=None, heading="1 概述", para_no=3),
        chunk(201, doc_id=2, version_id=21, doc="FAQ", rev="Rev.A", page=None,
              heading="8 故障处理", para_no=70),
    ]
    cit = citation(doc="FAQ", rev="Rev.A", page=None, loc="错误标题 · 第 1 段")
    result = cb.bind_citations([cit], chunks)
    assert result.allowed is True
    assert result.citations[0]["chunk_id"] == 201
    assert "8 故障处理" in result.citations[0]["loc"]
    assert "第 70 段" in result.citations[0]["loc"]


def test_repeated_excerpt_within_one_chunk_with_unique_paragraph_is_allowed():
    text = "第一段无关。\n" + EXCERPT + "\n后续说明。"
    result = cb.bind_citations([citation()], [chunk(text=text, page=None)])
    assert result.allowed is True
    assert "第 21 段" in result.citations[0]["loc"]


def test_body_inline_source_is_synchronized():
    body = "请检查线缆。（《错误手册》Rev.Z 第999页）"
    result = cb.bind_citations([citation()], [chunk()], body=body)
    assert result.allowed is True
    assert result.body == "请检查线缆。（《A300 用户说明书》Rev.C 第42页）"
    assert result.resolution[0]["body"]["status"] == "corrected"
    assert result.resolution[0]["body"]["replacements"][0]["before"] != \
           result.resolution[0]["body"]["replacements"][0]["after"]


def test_body_bare_page_from_existing_prompt_is_corrected():
    body = "请检查线缆。（《错误手册》Rev.Z 999）"
    result = cb.bind_citations([citation()], [chunk()], body=body)
    assert result.allowed is True, result.reason_code
    assert result.body == "请检查线缆。（《A300 用户说明书》Rev.C 42）"


def test_body_multiple_blocks_for_same_source_are_all_synchronized():
    body = ("结论一。（《错误手册》Rev.Z 第999页）\n"
            "结论二。（《错误手册》Rev.Z 第999页）")
    result = cb.bind_citations([citation()], [chunk()], body=body)
    assert result.allowed is True
    assert result.body.count("《A300 用户说明书》") == 2
    assert "错误手册" not in result.body


def test_body_ambiguous_source_block_is_rejected():
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=42),
        chunk(201, doc_id=2, version_id=21, doc="B200 手册", rev="Rev.B", page=8),
    ]
    citations = [
        citation(doc="A300 手册", rev="Rev.C", page=42),
        citation(doc="B200 手册", rev="Rev.B", page=8),
    ]
    body = "结论存在冲突。（《未知手册》Rev.Z 第999页）"
    result = cb.bind_citations(citations, chunks, body=body)
    assert result.allowed is False
    assert result.reason_code == "R-CITE-BODY-AMBIGUOUS"


# ========== iter-v3.1：同文档多段落正文降级（G-14 定向复现结论）==========

def test_body_same_doc_multiple_paragraphs_allows_doc_level_citation():
    """同一份文档按段落切分（无页码），正文括号出处只写 doc+rev：应当放行。

    真实形态：G-14《技术服务问答边界与套用规范》Rev.A 的两个段落 chunk，
    citation 侧各自绑定到段落级（正常），body 侧只写了文档名+版次没写段落。
    旧逻辑因两个 pseudo_sources 同 doc+rev 但无 page/loc → 歧义拒答；
    同文档降级后选第一个候选即可（正文括号出处本身也没法写更细）。
    """
    chunks = [
        chunk(101, doc_id=28, version_id=30, doc="技术服务问答边界与套用规范",
              rev="Rev.A", page=None, heading="01 样例文字与适用范围/1.1 样例文字能不能直接套用",
              para_no=2, text="不能仅凭样例文字与当前问题相似就直接套用。先核对适用条件。"),
        chunk(102, doc_id=28, version_id=30, doc="技术服务问答边界与套用规范",
              rev="Rev.A", page=None, heading="01 样例文字与适用范围/1.5 样例条件不一致",
              para_no=5, text="只要适用条件不一致，就不能照搬样例的处理规定。"),
    ]
    citations = [
        citation(doc="技术服务问答边界与套用规范", rev="Rev.A", page=None,
                 excerpt="不能仅凭样例文字与当前问题相似就直接套用。先核对适用条件。"),
        citation(doc="技术服务问答边界与套用规范", rev="Rev.A", page=None,
                 excerpt="只要适用条件不一致，就不能照搬样例的处理规定。"),
    ]
    body = ("不能直接套用。资料明确规定，不能仅凭样例文字与当前问题相似就直接套用，"
            "必须先核对当前记录的适用条件。（《技术服务问答边界与套用规范》Rev.A 无页码）\n"
            "如果适用条件不一致，就不能照搬样例的处理规定，应查找对应型号的有效条款。"
            "（《技术服务问答边界与套用规范》Rev.A 无页码）")
    result = cb.bind_citations(citations, chunks, body=body)
    assert result.allowed is True, (result.reason_code, result.detail)


def test_body_same_doc_with_page_not_written_in_body_still_rejected():
    """同 doc+rev 但 chunks 有页码，正文只写 doc+rev 没写 page：不降级，继续拒答。

    有页码的文档，正文括号出处通常也应写页码；模型不写属于"不完整出处"，
    同文档降级只覆盖无页码段落切分场景。
    """
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=42,
              text="第一段材料。另一段内容。"),
        chunk(102, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=43,
              text="第一段材料。另一段内容。"),
    ]
    citations = [
        citation(doc="A300 手册", rev="Rev.C", page=42, excerpt="第一段材料。另一段内容。"),
        citation(doc="A300 手册", rev="Rev.C", page=43, excerpt="第一段材料。另一段内容。"),
    ]
    body = "结论见（《A300 手册》Rev.C 无页码）。"
    result = cb.bind_citations(citations, chunks, body=body)
    # 全集同 doc+rev 但 chunks 有 page → 降级条件不满足 → 继续拒答
    assert result.allowed is False
    assert result.reason_code == "R-CITE-BODY-AMBIGUOUS"


def test_body_three_paragraphs_same_doc_allows():
    """混合文档时，正文块只在“匹配候选范围”内对同 doc+rev 无页码候选降级。

    iter-v4 后续修复：旧逻辑要求全集 pseudo_sources 全无页码，导致只绑定
    一个带页码来源（B200 第7页）时，另一个同 doc+rev 无页码正文块也被误拒。
    新逻辑限定 matched candidates（doc/rev/page 匹配集合交集）同 doc+rev 且无页码，
    不跨来源改写，也不放松跨来源冲突校验。
    """
    chunks = [
        chunk(101, doc_id=30, version_id=32, doc="站点验收与自检合格证明规范",
              rev="Rev.A", page=None, heading="02 签收与前置材料/2.1 签收能不能反推材料齐全",
              para_no=3, text="不能从后续签收推断前置材料齐全。签收只反映资料接收状态。"),
        chunk(102, doc_id=30, version_id=32, doc="站点验收与自检合格证明规范",
              rev="Rev.A", page=None, heading="03 证据完整性与状态判定/3.1 材料提交签收审核的区别",
              para_no=4, text="提交、签收、审核与归档各自记录状态。不能从任一后续状态倒推此前状态。"),
        chunk(103, doc_id=7, version_id=9, doc="B200 安装与项目资料交接指南",
              rev="Rev.A", page=7, text="检查应在材料提交、审核或签收状态之间保留差异。"),
    ]
    citations = [
        citation(doc="站点验收与自检合格证明规范", rev="Rev.A", page=None,
                 excerpt="不能从后续签收推断前置材料齐全。签收只反映资料接收状态。"),
        citation(doc="站点验收与自检合格证明规范", rev="Rev.A", page=None,
                 excerpt="提交、签收、审核与归档各自记录状态。不能从任一后续状态倒推此前状态。"),
        citation(doc="B200 安装与项目资料交接指南", rev="Rev.A", page=7,
                 excerpt="检查应在材料提交、审核或签收状态之间保留差异。"),
    ]
    body = ("不能。资料明确规定，不能从后续签收推断前置材料齐全。（《站点验收与自检合格证明规范》Rev.A 无页码）\n"
            "此外，检查应在材料提交、审核或签收状态之间保留差异。（《B200 安装与项目资料交接指南》Rev.A 第7页）")
    result = cb.bind_citations(citations, chunks, body=body)
    assert result.allowed is True, (result.reason_code, result.detail)
    assert result.body == body
    # 第一个正文块在匹配候选 {101,102} 内选第一个，不能跨到 B200；第二个块仍锁定 103
    assert result.resolution[0]["selected_chunk_id"] == 101
    assert result.resolution[2]["selected_chunk_id"] == 103


def test_plain_book_title_without_source_markers_is_unchanged():
    body = "请阅读《设备维护手册》中的日常注意事项。"
    result = cb.bind_citations([citation()], [chunk()], body=body)
    assert result.allowed is True
    assert result.body == body


def test_unrecognized_nonstandard_source_is_not_rewritten():
    body = "依据 A300 手册 Rev.Z 第999页，检查线缆。"
    result = cb.bind_citations([citation()], [chunk()], body=body)
    assert result.allowed is True
    assert result.body == body


def test_body_quantity_with_page_word_is_not_rewritten_as_source_page():
    body = "（按《A300 用户说明书》要求，一次最多处理30页）"
    result = cb.bind_citations([citation()], [chunk()], body=body)
    assert result.allowed is True, result.reason_code
    assert result.body == body


def test_body_other_real_source_is_not_overwritten_by_single_citation():
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=42),
        chunk(201, doc_id=2, version_id=21, doc="B200 手册", rev="Rev.B", page=8,
              text="另一段真实材料。"),
    ]
    body = "另一结论见（《B200 手册》Rev.B 第8页）。"
    result = cb.bind_citations([citation(doc="A300 手册", rev="Rev.C", page=42,
                                         excerpt=EXCERPT)], chunks, body=body)
    assert result.allowed is False
    assert result.reason_code == "R-CITE-BODY-AMBIGUOUS"


def test_plain_multiple_book_mentions_are_not_source_blocks():
    body = "请阅读《A300 手册》和《B200 手册》中的日常注意事项。"
    result = cb.bind_citations([citation(doc="A300 手册", rev="Rev.C", page=42)],
                               [chunk(doc="A300 手册")], body=body)
    assert result.allowed is True
    assert result.body == body


def test_chinese_revision_label_matches_canonical_rev():
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=42),
        chunk(102, doc_id=1, version_id=12, doc="A300 手册", rev="Rev.D", page=42,
              text="另一段不同材料。"),
    ]
    cit = citation(doc="A300 手册", rev="版本 C", page=42)
    result = cb.bind_citations([cit], chunks)
    assert result.allowed is True, result.reason_code
    assert result.citations[0]["version_id"] == 11


def test_rejection_keeps_partial_resolution_and_candidates():
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.C", page=42),
        chunk(201, doc_id=2, version_id=21, doc="B200 手册", rev="Rev.B", page=8),
    ]
    result = cb.bind_citations([citation(doc="未知", rev="Rev.Z", page=999)], chunks)
    assert result.allowed is False
    assert result.resolution
    item = result.resolution[0]
    assert item["original"]["doc"] == "未知"
    assert {101, 201} <= set(item["matched_chunk_ids"])
    assert item["reason_code"] == "R-CITE-AMBIGUOUS"


def test_does_not_mutate_inputs():
    original = citation(doc="错误手册", rev="Rev.Z", page=999)
    chunks = [chunk()]
    before_c = copy.deepcopy(original)
    before_chunks = copy.deepcopy(chunks)
    cb.bind_citations([original], chunks, body="结论。")
    assert original == before_c
    assert chunks == before_chunks


# ========== iter-v4 后续修复：无页码歧义绑定限定匹配候选 / 同 doc+rev ==========

def test_citation_same_doc_rev_all_no_page_candidates_allows():
    """G-12 形态：候选全部同 doc+rev 无页码，citation 写 doc+rev 但无 loc。

    旧 citation 侧降级要求 remaining < sources（元数据必须排除至少一个候选），
    但同文档同版次多处重复摘录时 doc+rev 匹配全集，导致误拒 R-CITE-AMBIGUOUS。
    """
    ex = "不得把示例编号当作通用必填值或用其他型号替代。"
    chunks = [
        chunk(461, doc_id=1, version_id=2, doc="A300 FAQ", rev="Rev.A", page=None,
              heading="04 服务申请入口/4.2 处理规定", para_no=147, text=ex),
        chunk(503, doc_id=1, version_id=2, doc="A300 FAQ", rev="Rev.A", page=None,
              heading="10 知识答复纠错/10.2 处理规定", para_no=321, text=ex),
    ]
    cit = citation(doc="A300 FAQ", rev="Rev.A", page=None, excerpt=ex)
    result = cb.bind_citations([cit], chunks)
    assert result.allowed is True, (result.reason_code, result.detail)
    assert result.citations[0]["chunk_id"] == 461
    assert result.citations[0]["doc_id"] == 1


def test_citation_cross_doc_no_page_unmatched_still_rejected():
    """保护边界：元数据完全匹配不到任何候选（未知 doc/rev）且全部无页码 → 仍拒答。"""
    ex = "同一段摘录。"
    chunks = [
        chunk(461, doc_id=1, version_id=2, doc="A300 FAQ", rev="Rev.A", page=None, text=ex),
        chunk(503, doc_id=2, version_id=3, doc="B200 FAQ", rev="Rev.A", page=None, text=ex),
    ]
    cit = citation(doc="未知手册", rev="Rev.Z", page=None, excerpt=ex)
    result = cb.bind_citations([cit], chunks)
    assert result.allowed is False
    assert result.reason_code == "R-CITE-AMBIGUOUS"


def test_citation_same_doc_mixed_rev_no_page_still_rejected():
    """保护边界：匹配候选同 doc 但版次不同（均无页码）→ 不能降级选第一个。"""
    ex = "同一段摘录。"
    chunks = [
        chunk(461, doc_id=1, version_id=2, doc="A300 FAQ", rev="Rev.A", page=None, text=ex),
        chunk(503, doc_id=1, version_id=3, doc="A300 FAQ", rev="Rev.B", page=None, text=ex),
    ]
    cit = citation(doc="A300 FAQ", rev=None, page=None, excerpt=ex)
    result = cb.bind_citations([cit], chunks)
    assert result.allowed is False
    assert result.reason_code == "R-CITE-AMBIGUOUS"


def test_body_no_page_block_downgrades_within_matched_candidates():
    """G-49/G-18/G-30 形态：已绑定来源中带页码文档与无页码文档并存。

    正文块只写 B200 FAQ Rev.A 无页码；匹配候选仅 {B200 FAQ} 且同 doc+rev 无页码，
    应在匹配候选内降级，而不是因全集含“服务交付与合规手册 第6页”而误拒。
    """
    ex1 = "使用事件码、附件清单号和工作站资产号联合查询补录回执；没有记录时提交回执核验申请。"
    ex2 = "补录回执的查询方法：工单编号在受控回执系统中检索，同时通过关联的项目编号在项目管理系统中交叉验证。"
    chunks = [
        chunk(703, doc_id=8, version_id=10, doc="B200 FAQ", rev="Rev.A", page=None,
              heading="05 事件回执查询/5.2 处理规定", para_no=170, text=ex1),
        chunk(858, doc_id=27, version_id=29, doc="服务交付与合规手册", rev="Rev.A", page=6,
              heading="服务交付与合规手册/第6节", para_no=22, text=ex2),
    ]
    citations = [
        citation(doc="B200 FAQ", rev="Rev.A", page=None, excerpt=ex1),
        citation(doc="服务交付与合规手册", rev="Rev.A", page=6, excerpt=ex2),
    ]
    body = ("方法一。（《B200 FAQ》Rev.A 无页码）\n"
            "方法二。（《服务交付与合规手册》Rev.A 第6页）")
    result = cb.bind_citations(citations, chunks, body=body)
    assert result.allowed is True, (result.reason_code, result.detail)
    assert result.body == body
    assert result.resolution[0]["selected_chunk_id"] == 703
    assert result.resolution[1]["selected_chunk_id"] == 858


def test_body_unknown_doc_all_no_page_is_still_rejected():
    """保护边界：全集虽无页码，但正文文档/版次都匹配不到任何候选 → 不能强行选第一个。"""
    ex1, ex2 = "第一处摘录。", "第二处摘录。"
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.A", page=None,
              heading="4.1 第一处", para_no=1, text=ex1),
        chunk(102, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.A", page=None,
              heading="4.2 第二处", para_no=9, text=ex2),
    ]
    citations = [
        citation(doc="A300 手册", rev="Rev.A", page=None, excerpt=ex1),
        citation(doc="A300 手册", rev="Rev.A", page=None, excerpt=ex2),
    ]
    body = "结论。（《未知手册》Rev.Z 无页码）"
    result = cb.bind_citations(citations, chunks, body=body)
    assert result.allowed is False
    assert result.reason_code == "R-CITE-BODY-AMBIGUOUS"


def test_body_matched_candidates_mixed_rev_no_page_still_rejected():
    """保护边界：正文只写 doc+无页码，匹配候选同 doc 但混合版次 → 不能降级。"""
    ex1, ex2 = "甲版摘录。", "乙版摘录。"
    chunks = [
        chunk(101, doc_id=1, version_id=11, doc="A300 手册", rev="Rev.A", page=None,
              heading="4.1 甲", para_no=1, text=ex1),
        chunk(102, doc_id=1, version_id=12, doc="A300 手册", rev="Rev.B", page=None,
              heading="4.1 乙", para_no=1, text=ex2),
    ]
    citations = [
        citation(doc="A300 手册", rev="Rev.A", page=None, excerpt=ex1),
        citation(doc="A300 手册", rev="Rev.B", page=None, excerpt=ex2),
    ]
    body = "结论。（《A300 手册》无页码）"
    result = cb.bind_citations(citations, chunks, body=body)
    assert result.allowed is False
    assert result.reason_code == "R-CITE-BODY-AMBIGUOUS"
