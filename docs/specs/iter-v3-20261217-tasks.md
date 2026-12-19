# iter-v3 实施任务清单（规格已批准，待开工）

> 关联规格：[iter-v3-20261217.md](./iter-v3-20261217.md)
> 状态：**T0–T5 completed；T6 独立评审/负责人验收中。全量测试、构建、浏览器、备份恢复已通过；完整 AI 效果仍待预算批准。**
> 规则：每个任务开工前先确认影响范围与验收条件；先写并运行失败测试，再实现。任务完成必须填写真实证据，测试失败不得标记完成。

## 验收覆盖索引

| AC | 主责任务 |
|---|---|
| AC-01~04 | T1 |
| AC-05/06/08 | T2 |
| AC-07 | T3 |
| AC-09 | T4 |
| AC-10/11 | T0、T5 |
| AC-12/13 | T5，T1~T3 提供模块证据 |
| AC-14 | T4/T5 |
| AC-15 | T4 |

---

## Task T0：冻结基线与数据库安全前置

- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 记录当前 Git 父提交、工作区文件清单、最新评估报告 SHA-256、KB digest、关键表计数和实际非敏感配置。
  - 使用 sqlite3 backup API 在 `backup/` 生成一致性备份，并在临时副本验证完整性与现有迁移。
  - 不提交数据库；不删除任何未确认脚本或实验产物。
- **Acceptance Criteria Addressed**: AC-09（报告指纹）、AC-10、AC-11（初版清单）
- **Test Requirements**:
  - `rule` TR-0.1：备份可打开，`PRAGMA integrity_check` 返回 ok，关键表行数与源库一致；证据为命令输出和备份清单。
  - `rule` TR-0.2：临时副本上重复执行文档化迁移不丢数据；证据为前后计数和第二次执行结果。
  - `rule` TR-0.3：版本清单不含 API Key、SSH 密码等秘密；证据为脱敏字段审查和密钥扫描。
- **Completion Evidence**: 2026-12-17 完成。备份 `backup/20261217_025742/medtech.db`；源库/备份/迁移后 `integrity_check=ok`；53 文档、2292 chunks、2 工单等关键表行数一致；临时副本两轮迁移无数据丢失；评估报告 SHA-256 `7262f746e259271d8b8a6eaab99c255aadd893916ccb953c3c1efc2399238e24`；KB digest `f6a548555a34d0a9`；配置与 active prompt 指纹见 `backup/iter-v3-baseline/runtime-config.json`，P-SR/P-WOEXP 为 draft-only，未擅自激活。
- **Notes**: 备份和临时副本均留工作区，不写 C 盘。

## Task T1：引用来源绑定、元数据纠正与正文一致性

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T0
- **Description**:
  - 先用固定 chunk fixture 编写跨文档、跨版次、错页码、多来源、无来源、正文可同步/不可同步测试，并确认未实现时按预期失败。
  - 实现摘录到 kept chunk 的唯一来源解析、权威元数据纠正、歧义拒答、正文安全同步和审计证据。
  - 扩展评估记录中的原始/最终引用和来源绑定字段，不修改历史报告。
  - 不增加模型重试，不修改提示词 active 版本。
- **Acceptance Criteria Addressed**: AC-01、AC-02、AC-03、AC-04；为 AC-09/14 提供数据
- **Test Requirements**:
  - `rule` TR-1.1：唯一候选 + doc/rev/page 分别错误的三类测试均纠正，摘录不变，审计含前后值。
  - `rule` TR-1.2：零候选返回 R-CITE-UNVERIFIED；多候选时至少一个非空元数据字段唯一锚定且无跨来源冲突可消歧，不同字段指向不同来源、无唯一锚点或仍有多个候选时返回 R-CITE-AMBIGUOUS；两类拒答均为 E-01 且无答案/引用发布。
  - `rule` TR-1.3：正文可唯一安全同步时只改元数据；无法映射、多来源或需改语义时返回 R-CITE-BODY-AMBIGUOUS；普通书名号不误改。
  - `rule` TR-1.4：网关注入调用计数保持 1；旧审计记录不被更新或回填。
  - `rule` TR-1.5：新增字段向后兼容，原有引用完整性、页码/标题级 loc、clause_id 降级和安全测试全部通过。
- **Completion Evidence**: 新增 `citation_binding.py`，检索详情补 `doc_id/version_id`，问答链接入唯一绑定/消歧/正文同步/审计/阶段计时，评估新增 v2 引用指标且黄金评分不变。TDD 初始因模块不存在失败；实现过程中修复无页码 loc 校验顺序并保留严格默认。最终 T1 回归 `84 passed in 9.96s`（含 citation/rule/chat/clause/eval/retriever）；新增 14 条纯规则、3 条链路场景、2 条评估指标测试。
- **Notes**: 仅处理可识别的明确括号出处块，非标准自由文本出处不做猜测；引用语义是否支撑结论仍需人工抽检。

## Task T2：所有工单路径的风险共同兜底与确认/导出后端

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T0
- **Description**:
  - 先补 LoRA 正常、LoRA 回退、legacy 直连、risk 缺失/非法、纯否认、普通故障、确认幂等、历史 confirmed 导出等失败测试。
  - 在生成共同出口统一 risk/assessment_status/ack_required/reasons，保留现有 notices/errors。
  - confirm 接口强制风险勾选；历史 confirmed 在 export 前补核对并追加独立审计。
  - 保持 final_json 业务快照和原确认时间不变，补核对、编号和导出审计保持事务一致。
- **Acceptance Criteria Addressed**: AC-05、AC-06、AC-08
- **Test Requirements**:
  - `rule` TR-2.1：四种生成路径均执行共同风险规则；不完整路径全部 ack_required=true；纯否认/普通故障不误上调。
  - `rule` TR-2.2：缺勾选/false 的 confirm 返回 409，状态和审计不变；true 成功且 final_json.risk_ack 完整。
  - `rule` TR-2.3：相同 client_req_id 重放不新增审计，不同请求键重复确认仍 409。
  - `rule` TR-2.4：历史 confirmed 未勾选导出返回 409 且无 wo_no；补勾选后成功，原 final 业务字段与 confirmed_at 不变，新增 wo_risk_ack_supplement；risk=null/缺失的历史快照同样要求补核对，只有可核验的无需核对证据或有效核对记录可豁免。
  - `rule` TR-2.5：导出事务失败时状态、wo_no、审计整体回滚；exported/pushed/discarded 历史记录不被追溯修改。
- **Completion Evidence**: `wo.finalize_risk()` 统一 LoRA/legacy/fallback；confirm 强制勾选并保存 final.risk_ack/审计，幂等重放先于新勾选校验；历史 confirmed 缺风险证据时导出前补核对，原 final/confirmed_at 不变，补核对+编号+状态+导出审计同事务；新增 `/api/workorders/load`。新增10条风险闭环测试，首次运行8 failed/1 passed（预期红），实现后通过；修正测试中否认句恰好含关键词的场景，不修改词表。工单相关回归92 passed；风险+确认28 passed（含审计故障注入回滚）。
- **Notes**: 不修改风险语义分类、不扩关键词；服务报告复用 final/risk 的现有行为已回归。关键词对“没有患者受伤”等否认表达的误报可能保留，需真实语料评估，不在本轮擅自调整。

## Task T3：前端风险展示、显式勾选与发布构建

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T2
- **Description**:
  - 保存 draft.risk，展示风险信号、证据、原因和不完整提示；按 ack_required 显示并启用/禁用勾选。
  - confirm 请求携带 risk_acknowledged；历史 confirmed 导出前提供补核对交互。
  - 展示“已人工核对”，但不得暗示系统已作出无风险结论。
  - 重新构建到正式 `web/dist`，用固定 API 替身完成正常/异常浏览器验证。
- **Acceptance Criteria Addressed**: AC-07；支持 AC-12/13
- **Test Requirements**:
  - `rule` TR-3.1：风险必填、legacy 不完整、无需勾选三种状态的显示与按钮行为符合规格；绕过前端直接调 API 由 T2 证明被拒。
  - `rule` TR-3.2：历史 confirmed 工单可完成导出前补核对；取消勾选/取消操作不产生成功导出。
  - `rule` TR-3.3：`npm run build` 成功，发布产物包含新交互；浏览器关键路径无控制台错误。
- **Completion Evidence**: 2026-12-17 浏览器环境恢复后，在 `http://127.0.0.1:18081/` 使用固定临时库完成真实 UI 验证，零模型调用。ID1：风险信号/证据/命中词可见，未勾选禁用确认，勾选+二次确认后 confirm 200，显示已核对且导出可用；ID2：incomplete 提示、未勾选禁用；ID3：无强制勾选框且确认可用；ID4：历史 confirmed 缺核对提示、勾选后导出 200，状态 exported 并生成工单号；ID5：勾选后取消，导出按钮重新禁用且未发导出请求。控制台消息为 `[]`。SQLite 核对确认独立 `wo_risk_ack_supplement`，原 `confirmed_at=2026-12-17 03:00:00` 和原 final_json 未被改写。证据：`evaluation/reports/iter-v3-browser-verification.json`。最终 build 成功，`app-f5X5bog2.js` 1,072.03 kB，既有包体积警告。
- **Notes**: 早期 `Browser guest is not ready` 阻塞已解除，不把失败尝试写成通过。ID2/ID3 只验证展示和按钮状态，未提交确认；未验证真实外部推送或下载文件内容。临时服务已停止。

## Task T4：失败归因、性能/成本口径与用户验证记录

- **Status**: `completed`
- **Priority**: medium
- **Depends On**: T0；可与 T1~T3 并行
- **Description**:
  - 离线分析最新 90 题报告中全部失败记录，按规格分类并保留证据；单独复核 G-42/G-48/B-13。
  - 为后续评估整理各阶段计时、调用次数、token 和实际配置字段；没有测量时明确缺失。
  - 组织少量任务观察；无真实参与者时记录未验证及原因，内部走查单独标识。
  - 任何付费模型评估先提交预算，未批准不执行。
- **Acceptance Criteria Addressed**: AC-09、AC-14、AC-15
- **Test Requirements**:
  - `rule` TR-4.1：所有未达标黄金/边界记录均有分类或 INSUFFICIENT_EVIDENCE，覆盖率 100%，原报告 SHA-256 未变。
  - `rule` TR-4.2：性能/成本报告区分主模型、改写、检索/重排、校验和总耗时，记录 n、环境和原始值；无单价时无金额结论。
  - `rubric` TR-4.3：归因证据质量；scale 1–5；1=只按分数猜原因，3=主要类别有报告字段支持但部分样本证据不足，5=每条结论可追溯到原始检索/引用/回答且不确定项明确；阈值 ≥4；证据为逐条归因表和复核记录。
  - `rule` TR-4.4：用户记录区分真实反馈、代理走查和推断，无虚构原话、耗时或收益。
- **Completion Evidence**: `evaluation/reports/failure_attribution_20261217.json` 覆盖31条未得分记录：23 CITATION_GRANULARITY 候选、5 RETRIEVAL_MISS、2 OVER_REFUSAL、1 ANSWER_OR_SAFETY_ERROR；源报告 SHA-256 未变，annotation_changes=[]。专项查库确认 G-42 chunk 460、G-48 chunk 696 的标准字段清单均在同章节 4.2，不能简单归为标注错误；G-48 还混用了安装/项目交接流程；B-13 是应拒未拒且涉及“无具体年限但解释相关边界”的产品口径，待下一轮裁定。引用纯规则1000次固定样本 mean 0.0378ms/p95 0.0573ms，见 `citation_binding_perf_20261217.json`，非端到端指标。`user_validation_20261217.md` 明确未获得真实用户验证，无虚构耗时/收益。
- **Notes**: 不为提分修改黄金标注；如确需修订，另附复核记录并保持旧版本可追溯。

## Task T5：全量回归、迁移恢复演练、文档与候选版本清单

- **Status**: `completed`（Git 提交/标签仍待负责人最终确认）
- **Priority**: high
- **Depends On**: T1、T2、T3、T4
- **Description**:
  - 运行全量 pytest、前端构建、关键 API/浏览器回归；在备份副本完成迁移与恢复验证。
  - 如获得 AI 评估预算批准，运行同口径完整回归并如实对比；否则明确“AI 全量效果待验证”。
  - 更新 README、progress、decision-log、03-PRD 增量指引、08/09 相关测试评估记录；保持未涉及需求不变。
  - 生成最终版本清单，核对 Git 拟提交文件，不提交数据库、密钥、临时垃圾或无关实验产物。
- **Acceptance Criteria Addressed**: AC-10、AC-11、AC-12、AC-13、AC-14；汇总 AC-01~09 证据
- **Test Requirements**:
  - `rule` TR-5.1：全量测试 0 failed/0 errors，实际通过/跳过数和耗时如实记录。
  - `rule` TR-5.2：普通问答、红线/版本拒答、无风险工单、治理状态流转的关键契约或浏览器测试通过。
  - `rule` TR-5.3：最终清单与运行时 provider、检索开关、prompt SHA、KB digest 一致，敏感信息扫描通过。
  - `rule` TR-5.4：若执行完整 AI 回归，红线 20/20、0 越界，所有指标与偏差原样记录；若未执行，发布结论明确缺少完整 AI 回归。
- **Completion Evidence**: 首轮全量 506 passed/3 skipped/0 failed（318.21s）后，独立评审发现8项组合边界缺陷；修复并新增21条反例测试后，**最终全量528 passed/3 skipped/0 failed（113.06s）**。前端复跑 build 成功；后端加固后浏览器 ID6/7 关键确认/导出复测200且控制台为空，首轮 ID1–5 证据保留。备份恢复、真实库查询、运行配置、16条提示词指纹和密钥扫描有效。未执行完整 AI 回归，发布结论限“工程与定向验收通过，完整 AI 效果待验证”。
- **Notes**: Git 提交和标签必须等负责人在验收后再次确认；只建本地提交，不推送。`data/medtech.db` 尚未执行 `git rm --cached`，等待文件清单确认。
- **Candidate File Boundary**: 工作区含 iter-v2 既有未提交的检索/解析/服务报告/推送/实验产物。由于 `main.py`、schema、测试与新代码存在依赖，负责人已选择“核心可运行快照”：纳入已被全量测试覆盖的既有功能、必要证据和注册表引用的全部提示词（含 v8/P-SR 草稿文件，但不改变其 draft 状态）；28个旧实验脚本与7份旧报告保留本地未跟踪，mock 运行日志、备份和数据库不纳入。`data/medtech.db` 仅取消 Git 跟踪并保留本地。

## Task T6：独立评审与负责人验收

- **Status**: `in_progress`
- **Priority**: high
- **Depends On**: T5
- **Description**:
  - 由独立只读上下文核对规格、实现、测试和证据，重点检查引用歧义、正文同步、风险绕过、历史数据兼容和版本可复现。
  - 可执行发现写入修复任务并复验；咨询建议不阻塞。
  - 向负责人提交验收结果、未验证项和是否创建 Git 提交/标签的确认请求。
- **Acceptance Criteria Addressed**: 全部 AC 的独立证据
- **Test Requirements**:
  - `rule` TR-6.1：每个 AC 至少有一项独立检查证据；任何失败项均映射到修复任务，未关闭不得宣称完成。
  - `rubric` TR-6.2：交付证据可信度；scale 1–5；1=仅凭代码存在宣称完成，3=主要规则有测试但证据分散，5=测试、命令输出、审计/备份、文档和未验证边界完整一致；阈值 ≥4。
- **Review Findings (2026-12-17)**: 独立只读评审实测8项：①正文“30页”被改成42页；②正文另一真实B来源被单引用覆盖、普通多书名提及误拒；③仅 `assessment_status=complete` 等残缺 risk 可豁免，LoRA 非法/未接地证据清空后仍可能完整；④“版本 C”与 Rev.C 不匹配；⑤ `"true"/"yes"/1` 被 Pydantic 转为确认；⑥ `_next_wo_no` 等导出前置步骤在事务保护外；⑦超大 draft ID 触发 SQLite OverflowError→500；⑧拒答时 citation_resolution 为空。
- **Fix Evidence**: 新增反例后先看到引用3 failed/16 passed、风险9 failed/13 passed；修复中曾出现8条 chat 兼容回归（缺 version_id 时版次判断过严），已通过文档名+版次回退修复。首轮加固后全量527 passed/3 skipped；最终119.30s复跑通过。正文仅处理严格出处形状，保留现有裸页码/无页码格式；risk 完整结构校验、严格布尔确认、导出全写入事务、超大ID 404、歧义候选审计均已补测试。
- **Second Recheck Findings**: 独立复核确认原1–6项关闭；第7项发现 `push_ticket` 超大 ID 未防护，第8项发现零候选在 schema 阶段提前拒绝、仍无 `citation_resolution`。已先补两条失败复现（OverflowError/KeyError），随后修复：push 复用64位 ID 边界并映射 `R-WO-NOT-FOUND→404`；`R-CITE-UNVERIFIED` 在 schema 拒绝分支也调用绑定预览，保存 `candidate_count=0`、空匹配列表和原因，拒绝码与不发布行为不变。补充 wo.push_draft 404 映射断言；受影响 push/chat/citation/risk 定向84 passed。最终全量528 passed/3 skipped/0 failed（113.06s）；原复核方已确认第7、8项关闭，8项评审问题全部关闭。
- **Remaining Conservative Behavior**: 同文档真实他页若在 kept 但未进入引用清单，当前正文冲突检测会保守拒答；若负责人以后要求一律按笔误纠正，需另定口径。本轮不擅自放宽。
