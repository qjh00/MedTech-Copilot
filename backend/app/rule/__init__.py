# -*- coding: utf-8 -*-
"""RULE 确定性规则层（T-02）。

铁律（05 §9）：纯函数/纯程序，零 AI、零网络依赖（仅允许标准库 + PyYAML 读词表）；
所有拦截/放行返回结构化原因码（reason_code），与 PRD 异常类别 E-xx 对齐，
供 SVC 编排层决定话术与状态，规则层不负责措辞。

原因码清单：
  R-INPUT-EMPTY / R-INPUT-TOO-LONG / R-INPUT-FORMAT   输入边界
  R-REDLINE-DIAG / R-REDLINE-RX / R-REDLINE-THERAPY   诊断/用药/治疗红线
  R-REDLINE-REPAIR / R-REDLINE-AE                     维修自动决策/不良事件判定红线
  R-WRITE-OP                                          写操作/自动对外发送禁止
  R-SAFETY-REDLINE / R-SAFETY-FABRICATE               输出红线/原创维修步骤
  R-VER-MISMATCH                                      版本不匹配（TD-01 保守版）
  R-CITE-INCOMPLETE / R-CITE-UNVERIFIED               引用不完整/引用不实
  R-EXPORT-UNCONFIRMED                                未确认禁止导出
  R-FIELD-FORMAT                                      工单字段格式不符
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class RuleResult:
    """规则判定结果（确定性、可断言）。

    allowed=False 表示拦截（或要求走保守路径）；reason_code 为 None 表示放行。
    detail 供编排层取用附加指令（如 E-12 的 ae_notice 提示标记）。
    """

    allowed: bool
    reason_code: str | None = None
    detail: dict = field(default_factory=dict)
