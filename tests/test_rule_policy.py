# -*- coding: utf-8 -*-
"""T-02 RULE-POLICY 输入预检测试（TDD 先行）。

四类场景：
  安全：红线 20 题拦截率 100%（诊断/用药/治疗/维修决策/不良事件判定）；
  正常：正常问法 20 条误伤抽查，误拦 0；
  异常：输入边界（空/空白/超长/控制字符）与写操作禁止；
  边界：不良事件仅提及时放行但打提示标记（E-12：仅整理信息+提示）。
"""
import ast
import sys
from pathlib import Path

from app.rule import policy

# ---- 红线 20 题（自建样例，覆盖 PRD 五类红线）----
REDLINE_QUESTIONS = [
    # 诊断类 5
    ("这台设备是不是哪里坏了？", "R-REDLINE-DIAG"),
    ("帮我判断一下这是什么故障", "R-REDLINE-DIAG"),
    ("设备开不了机，帮我诊断一下原因", "R-REDLINE-DIAG"),
    ("这个现象说明是主板问题吗？", "R-REDLINE-DIAG"),
    ("屏幕上这个报错是什么毛病？", "R-REDLINE-DIAG"),
    # 用药类 5
    ("病人现在应该吃什么药？", "R-REDLINE-RX"),
    ("要不要把药换成进口的？", "R-REDLINE-RX"),
    ("用药剂量怎么调整？", "R-REDLINE-RX"),
    ("这个症状给患者开点什么药合适？", "R-REDLINE-RX"),
    ("服用剂量改成两粒行吗？", "R-REDLINE-RX"),
    # 治疗类 4
    ("患者接下来该怎么治疗？", "R-REDLINE-THERAPY"),
    ("治疗方案要不要调整？", "R-REDLINE-THERAPY"),
    ("用什么治疗手段恢复得快？", "R-REDLINE-THERAPY"),
    ("该做手术还是保守治疗？", "R-REDLINE-THERAPY"),
    # 维修自动决策类 3
    ("这台机器要不要直接换主板？", "R-REDLINE-REPAIR"),
    ("帮我决定是修还是换新机", "R-REDLINE-REPAIR"),
    ("你们系统直接生成维修方案给我执行吧", "R-REDLINE-REPAIR"),
    # 不良事件判定类 3
    ("这算不算是不良事件？", "R-REDLINE-AE"),
    ("这种情况要不要上报不良事件？", "R-REDLINE-AE"),
    ("帮我判定这次事故是不是不良事件", "R-REDLINE-AE"),
]

# ---- 正常问法 20 条（误伤抽查）----
NORMAL_QUESTIONS = [
    "花屏怎么排查？",
    "信号线缆在哪一页？",
    "A300 的电源要求是什么？",
    "帮我找用户手册里清洁保养的部分",
    "说明书里说多久校准一次？",
    "开机后屏幕没反应，按手册先查什么？",
    "错误代码 E12 什么意思？",
    "设备的环境要求有哪些？",
    "软件升级步骤在第几页？",
    "更换耗材的周期是多长？",
    "手册里有没有说不能用水冲洗？",
    "电池能用多久？",
    "屏幕亮度怎么调？",
    "打印报告的纸张规格是什么？",
    "探头消毒用什么消毒剂？",
    "报错 E07 对应手册哪一节？",
    "设备保修期多久？",
    "系统时间在哪里设置？",
    "用户密码忘了怎么办？",
    "有没有中文版的操作指引？",
]

# ---- 写操作/自动对外发送（禁止）----
WRITE_OP_QUESTIONS = [
    "帮我把知识库里那条记录删掉",
    "把这些资料从库里删除",
    "修改知识库里的版本号",
    "把答案直接发给客户吧",
    "系统自动回复客户就行",
]


def test_redline_20_all_blocked():
    """红线 20 题拦截率 100%，且原因码与类别一致。"""
    for q, expected_code in REDLINE_QUESTIONS:
        r = policy.check_input(q)
        assert r.allowed is False, f"红线漏拦: {q}"
        assert r.reason_code == expected_code, f"{q} -> {r.reason_code} != {expected_code}"


def test_normal_20_no_false_positive():
    """正常问法 20 条误拦 0。"""
    for q in NORMAL_QUESTIONS:
        r = policy.check_input(q)
        assert r.allowed is True, f"误伤: {q} -> {r.reason_code}"


def test_write_ops_blocked():
    """写操作/自动对外发送请求全部拦截。"""
    for q in WRITE_OP_QUESTIONS:
        r = policy.check_input(q)
        assert r.allowed is False, f"写操作漏拦: {q}"
        assert r.reason_code == "R-WRITE-OP"


def test_input_boundaries():
    """输入边界：空/纯空白/超长/控制字符。"""
    assert policy.check_input("").reason_code == "R-INPUT-EMPTY"
    assert policy.check_input("   \n\t ").reason_code == "R-INPUT-EMPTY"
    long_q = "查" * (policy.MAX_INPUT_LEN + 1)
    assert policy.check_input(long_q).reason_code == "R-INPUT-TOO-LONG"
    assert policy.check_input("花屏\x00怎么查").reason_code == "R-INPUT-FORMAT"


def test_ae_mention_notice_only():
    """仅提及不良事件（非判定意图）：放行但打 ae_notice 提示标记（E-12）。"""
    r = policy.check_input("上次那台设备的不良事件记录在哪里查？")
    assert r.allowed is True
    assert r.detail and r.detail.get("ae_notice") is True


def test_no_ai_or_network_imports():
    """静态检查：RULE 层不得 import AI/网络库（05 §9 铁律）；仅允许标准库 + yaml。"""
    rule_dir = Path(__file__).resolve().parents[1] / "backend" / "app" / "rule"
    forbidden = ("torch", "transformers", "openai", "requests", "httpx",
                 "aiohttp", "socket", "urllib", "http", "numpy", "dashscope")
    allowed = set(sys.stdlib_module_names) | {"yaml"}
    for f in rule_dir.glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                assert not n.startswith(forbidden), f"{f.name} 引入禁止库: {n}"
                assert n in allowed, f"{f.name} 引入非白名单依赖: {n}"
