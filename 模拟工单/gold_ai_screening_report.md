# gold AI 疑点筛查报告（qwen3.8-flash 独立复标 + 原文接地检查）

- 筛查时间：2026-12-11 01:12:59
- 筛查模型：qwen3.8-flash（独立于被测模型 Qwen2.5-7B，非自己评自己），temp=0
- 总行数：120；AI 解析失败：0；标红（字段不一致/接地疑点）：93
- 累计 token：{'prompt_tokens': 56336, 'completion_tokens': 12339, 'total_tokens': 68675}；耗时 148.7s
- 性质声明：本报告仅为疑点筛查（AI 第二读者），**不是人工金标准**；标红行需负责人裁定是否修改 gold，未标红不代表绝对正确。

## 标红行明细（按出现顺序）

### 3-002（监管报告节选）
**考题原文**：
```
医院停电导致设备关闭。恢复供电后，设备被重新开启。
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "医院停电导致设备关闭",
  "fault_category": "电源异常",
  "missing_fields": [
    "model",
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "医院停电导致设备关闭。恢复供电后，设备被重新开启。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "医院停电导致设备关闭",
  "fault_category": "电源异常",
  "missing_fields": [
    "model",
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- risk_signal(gold='明确风险表述' ai='未提及风险影响')
- risk_review_required(gold=True ai=False)
- risk_evidence存在性(gold=有 ai=无)


### 3-004（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，探头识别正常但按键没反应。
客服：您说一下当时的情况。
客户：做班前自检，今天早上七点多，嗯，就是这么发现的。编号是TEST-3-0001，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0001",
  "occurrence_time": "今天早上七点多",
  "symptom": "探头识别正常但按键没反应",
  "fault_category": "附件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "探头识别正常但按键没反应",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0001' ai=None)
- fault_category(gold='附件故障' ai='其他')
- missing_fields(gold=[] ai=['serial_number'])


### 3-006（即时消息）
**考题原文**：
```
售后你好
做班前自检碰到个问题
B200，屏幕顶部出现一条不消失的亮带
发生在今天刚上班那会儿
我看了标签：TEST-3-0003
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0003",
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "屏幕顶部出现一条不消失的亮带",
  "fault_category": "显示异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "屏幕顶部出现一条不消失的亮带",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0003' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-007（即时消息）
**考题原文**：
```
售后你好
做验收测试碰到个问题
好像是C系列，电源键亮着但整机没有启动声
发生在大概上周吧
先开个工单吧
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "电源键亮着但整机没有启动声",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model",
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "大概上周",
  "symptom": "电源键亮着但整机没有启动声",
  "fault_category": "电源异常",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='大概上周吧' ai='大概上周')
- missing_fields(gold=['serial_number'] ai=['model', 'serial_number'])
- uncertain_fields(gold=['model', 'occurrence_time'] ai=[])


### 3-010（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，固定臂在锁紧后仍慢慢下沉。
客服：您说一下当时的情况。
客户：设备刚移到工作区，昨晚九点半，嗯，就是这么发现的。编号是TEST-3-0007，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0007",
  "occurrence_time": "昨晚九点半",
  "symptom": "固定臂在锁紧后仍慢慢下沉",
  "fault_category": "其他",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "昨晚九点半",
  "symptom": "固定臂在锁紧后仍慢慢下沉",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0007' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-011（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
设备刚移到工作区发现以下情况：打印预览一打开软件就无响应。时间约为今天中午十二点。设备是A300。附件照片上的编号为TEST-3-0008。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "打印预览一打开软件就无响应",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "打印预览一打开软件就无响应",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-012（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
设备刚移到工作区发现以下情况：外接采集模块隔几秒掉线。时间约为今天中午十二点。设备是B200。附件照片上的编号为TEST-3-0009。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "外接采集模块隔几秒掉线",
  "fault_category": "附件故障",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "外接采集模块隔几秒掉线",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-013（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，外接温度传感器数值不停跳。
客服：您说一下当时的情况。
客户：从休眠状态回来，嗯，就是这么发现的。编号是TEST-3-0010，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0010",
  "occurrence_time": null,
  "symptom": "外接温度传感器数值不停跳",
  "fault_category": "附件故障",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "从休眠状态回来",
  "symptom": "外接温度传感器数值不停跳",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0010' ai=None)
- occurrence_time(gold=None ai='从休眠状态回来')
- missing_fields(gold=['occurrence_time'] ai=['serial_number'])


### 3-014（即时消息）
**考题原文**：
```
售后你好
做例行维护检查碰到个问题
好像是A系列，插头接好后电源报警仍不消失
发生在大概上周吧
先开个工单吧
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "插头接好后电源报警仍不消失",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model",
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "大概上周",
  "symptom": "插头接好后电源报警仍不消失",
  "fault_category": "电源异常",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='大概上周吧' ai='大概上周')
- missing_fields(gold=['serial_number'] ai=['model', 'serial_number'])
- uncertain_fields(gold=['model', 'occurrence_time'] ai=[])


### 3-015（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
核对设备状态发现以下情况：打印预览一打开软件就无响应。时间约为前天下午四点左右。设备是B200。附件照片上的编号为TEST-3-0012。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "前天下午四点左右",
  "symptom": "打印预览一打开软件就无响应",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "前天下午四点左右",
  "symptom": "打印预览一打开软件就无响应",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-016（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，设备表面出现局部鼓包。
客服：您说一下当时的情况。
客户：做验收测试，昨晚九点半，嗯，就是这么发现的。编号是TEST-3-0013，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0013",
  "occurrence_time": "昨晚九点半",
  "symptom": "设备表面出现局部鼓包",
  "fault_category": "其他",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "昨晚九点半",
  "symptom": "设备表面出现局部鼓包",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0013' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-018（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
设备刚移到工作区发现以下情况：长时间待机后唤醒不了。时间约为今天刚上班那会儿。设备是B200。附件照片上的编号为TEST-3-0015。我们先把设备隔离了，刚才险些影响正常检查。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "长时间待机后唤醒不了",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "明确风险表述",
  "risk_evidence": "我们先把设备隔离了，刚才险些影响正常检查。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "长时间待机后唤醒不了",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "我们先把设备隔离了，刚才险些影响正常检查。",
  "risk_review_required": true
}
```

**字段不一致**：
- fault_category(gold='软件故障' ai='电源异常')
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-019（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
做班前自检发现以下情况：脚踏连接后设备提示附件冲突。时间约为昨天午休之后。设备是C500。现在不敢继续用，怕下次出现同样情况时来不及处理。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "昨天午休之后",
  "symptom": "脚踏连接后设备提示附件冲突",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "现在不敢继续用，怕下次出现同样情况时来不及处理。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "昨天午休之后",
  "symptom": "脚踏连接后设备提示附件冲突",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "风险影响待澄清",
  "risk_evidence": "现在不敢继续用，怕下次出现同样情况时来不及处理。",
  "risk_review_required": true
}
```

**字段不一致**：
- risk_signal(gold='明确风险表述' ai='风险影响待澄清')


### 3-021（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，工作界面反复弹出同一个提示框。
客服：您说一下当时的情况。
客户：做例行维护检查，上周五收工前，嗯，就是这么发现的。编号是TEST-3-0018，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0018",
  "occurrence_time": "上周五收工前",
  "symptom": "工作界面反复弹出同一个提示框",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "上周五收工前",
  "symptom": "工作界面反复弹出同一个提示框",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0018' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-022（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
核对设备状态发现以下情况：屏幕隔一会儿就出现雪花点。时间约为应该是前几天。设备是好像是C系列。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "应该是前几天",
  "symptom": "屏幕隔一会儿就出现雪花点",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model",
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "前几天",
  "symptom": "屏幕隔一会儿就出现雪花点",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='应该是前几天' ai='前几天')
- uncertain_fields(gold=['model', 'occurrence_time'] ai=['model'])


### 3-023（通话转写）
**考题原文**：
```
客户：你好，能听见吗？A300这边有个情况，设备表面出现局部鼓包。
客服：您说一下当时的情况。
客户：核对设备状态，今天刚上班那会儿，嗯，就是这么发现的。编号是TEST-3-0020，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": "TEST-3-0020",
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "设备表面出现局部鼓包",
  "fault_category": "其他",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "设备表面出现局部鼓包",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0020' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-024（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，脚踏连接后设备提示附件冲突。
客服：您说一下当时的情况。
客户：准备下一项操作，大概上周吧，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "脚踏连接后设备提示附件冲突",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "脚踏连接后设备提示附件冲突",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-025（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，运行中电量从七成突然跳到零。
客服：您说一下当时的情况。
客户：准备恢复使用，嗯，就是这么发现的。编号是TEST-3-0022，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0022",
  "occurrence_time": null,
  "symptom": "运行中电量从七成突然跳到零",
  "fault_category": "电源异常",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "运行中电量从七成突然跳到零",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0022' ai=None)
- missing_fields(gold=['occurrence_time'] ai=['serial_number', 'occurrence_time'])


### 3-028（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，画面颜色突然变成反相。
客服：您说一下当时的情况。
客户：从休眠状态回来，今天刚上班那会儿，嗯，就是这么发现的。编号是TEST-3-0025，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0025",
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "画面颜色突然变成反相",
  "fault_category": "显示异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "画面颜色突然变成反相",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0025' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-030（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，更新提示成功但版本号没变。
客服：您说一下当时的情况。
客户：做班前自检，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "更新提示成功但版本号没变",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "做班前自检",
  "symptom": "更新提示成功但版本号没变",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold=None ai='做班前自检')
- missing_fields(gold=['serial_number', 'occurrence_time'] ai=['serial_number'])


### 3-031（即时消息）
**考题原文**：
```
售后你好
准备下一项操作碰到个问题
C500，屏幕顶部出现一条不消失的亮带
我看了标签：TEST-3-0028
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0028",
  "occurrence_time": null,
  "symptom": "屏幕顶部出现一条不消失的亮带",
  "fault_category": "显示异常",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "屏幕顶部出现一条不消失的亮带",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0028' ai=None)
- missing_fields(gold=['occurrence_time'] ai=['serial_number', 'occurrence_time'])


### 3-032（通话转写）
**考题原文**：
```
客户：你好，能听见吗？A300这边有个情况，接交流电时显示电池未安装。
客服：您说一下当时的情况。
客户：做班前自检，上周五收工前，嗯，就是这么发现的。编号是TEST-3-0029，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": "TEST-3-0029",
  "occurrence_time": "上周五收工前",
  "symptom": "接交流电时显示电池未安装",
  "fault_category": "电源异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "上周五收工前",
  "symptom": "接交流电时显示电池未安装",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0029' ai=None)
- fault_category(gold='电源异常' ai='显示异常')
- missing_fields(gold=[] ai=['serial_number'])


### 3-033（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，显示的波形和刻度位置错开。
客服：您说一下当时的情况。
客户：做验收测试，这两天，具体哪天记不住，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "显示的波形和刻度位置错开",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "显示的波形和刻度位置错开",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-034（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
准备恢复使用发现以下情况：导出进度完成却没有生成文件。设备是C500。附件照片上的编号为TEST-3-0031。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "导出进度完成却没有生成文件",
  "fault_category": "软件故障",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "导出进度完成却没有生成文件",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=['occurrence_time'] ai=['serial_number', 'occurrence_time'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-035（通话转写）
**考题原文**：
```
客户：你好，能听见吗？A300这边有个情况，显示屏中央像蒙了一层雾。
客服：您说一下当时的情况。
客户：准备恢复使用，今天刚上班那会儿，嗯，就是这么发现的。编号是TEST-3-0032，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": "TEST-3-0032",
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "显示屏中央像蒙了一层雾",
  "fault_category": "显示异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "显示屏中央像蒙了一层雾",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0032' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-036（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，遥控器只能控制一个方向。
客服：您说一下当时的情况。
客户：准备恢复使用，昨晚九点半，嗯，就是这么发现的。编号是TEST-3-0033，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0033",
  "occurrence_time": "昨晚九点半",
  "symptom": "遥控器只能控制一个方向",
  "fault_category": "附件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "昨晚九点半",
  "symptom": "遥控器只能控制一个方向",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0033' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-037（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
做例行维护检查发现以下情况：电源模块发出间歇蜂鸣。设备是C500。附件照片上的编号为TEST-3-0034。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "电源模块发出间歇蜂鸣",
  "fault_category": "电源异常",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "电源模块发出间歇蜂鸣",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=['occurrence_time'] ai=['serial_number', 'occurrence_time'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-039（即时消息）
**考题原文**：
```
售后你好
从休眠状态回来碰到个问题
B200，操作面板有一处尖锐毛边
发生在今天早上七点多
我看了标签：TEST-3-0036
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0036",
  "occurrence_time": "今天早上七点多",
  "symptom": "操作面板有一处尖锐毛边",
  "fault_category": "其他",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "操作面板有一处尖锐毛边",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0036' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-040（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
从休眠状态回来发现以下情况：设备每次启动到一半就断电。时间约为今天早上七点多。设备是C500。附件照片上的编号为TEST-3-0037。我们先把设备隔离了，刚才险些影响正常检查。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "设备每次启动到一半就断电",
  "fault_category": "电源异常",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "明确风险表述",
  "risk_evidence": "我们先把设备隔离了，刚才险些影响正常检查。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "设备每次启动到一半就断电",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "我们先把设备隔离了，刚才险些影响正常检查。",
  "risk_review_required": true
}
```

**字段不一致**：
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-042（通话转写）
**考题原文**：
```
客户：你好，能听见吗？型号没看清这边有个情况，打印机每张纸只打出上半截。
客服：您说一下当时的情况。
客户：做验收测试，这两天，具体哪天记不住，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "打印机每张纸只打出上半截",
  "fault_category": "附件故障",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "打印机每张纸只打出上半截",
  "fault_category": "附件故障",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-043（即时消息）
**考题原文**：
```
售后你好
准备下一项操作碰到个问题
C500，底部防滑垫脱落导致倾斜
我看了标签：TEST-3-0040
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0040",
  "occurrence_time": null,
  "symptom": "底部防滑垫脱落导致倾斜",
  "fault_category": "其他",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "底部防滑垫脱落导致倾斜",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "底部防滑垫脱落导致倾斜",
  "risk_review_required": true
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0040' ai=None)
- fault_category(gold='其他' ai='附件故障')
- risk_signal(gold='未提及风险影响' ai='明确风险表述')
- risk_review_required(gold=False ai=True)
- missing_fields(gold=['occurrence_time'] ai=['serial_number', 'occurrence_time'])
- risk_evidence存在性(gold=无 ai=有)


### 3-044（通话转写）
**考题原文**：
```
客户：你好，能听见吗？A300这边有个情况，探头识别正常但按键没反应。
客服：您说一下当时的情况。
客户：设备刚移到工作区，今天早上七点多，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "探头识别正常但按键没反应",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "探头识别正常但按键没反应",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- fault_category(gold='附件故障' ai='其他')


### 3-045（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，退出节能模式后屏幕不断闪烁。
客服：您说一下当时的情况。
客户：做例行维护检查，应该是前几天，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "应该是前几天",
  "symptom": "退出节能模式后屏幕不断闪烁",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "前几天",
  "symptom": "退出节能模式后屏幕不断闪烁",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='应该是前几天' ai='前几天')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-046（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
准备下一项操作发现以下情况：画面颜色突然变成反相。设备是C500。附件照片上的编号为TEST-3-0043。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "画面颜色突然变成反相",
  "fault_category": "显示异常",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "画面颜色突然变成反相",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=['occurrence_time'] ai=['serial_number', 'occurrence_time'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-047（通话转写）
**考题原文**：
```
客户：你好，能听见吗？A300这边有个情况，设备每次启动到一半就断电。
客服：您说一下当时的情况。
客户：准备恢复使用，大概上周吧，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "设备每次启动到一半就断电",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "上周",
  "symptom": "设备每次启动到一半就断电",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='大概上周吧' ai='上周')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-048（通话转写）
**考题原文**：
```
客户：你好，能听见吗？型号没看清这边有个情况，恢复默认设置后无法保存新参数。
客服：您说一下当时的情况。
客户：核对设备状态，这两天，具体哪天记不住，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "恢复默认设置后无法保存新参数",
  "fault_category": "软件故障",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "恢复默认设置后无法保存新参数",
  "fault_category": "软件故障",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-049（通话转写）
**考题原文**：
```
客户：你好，能听见吗？型号没看清这边有个情况，打印机每张纸只打出上半截。
客服：您说一下当时的情况。
客户：做班前自检，这两天，具体哪天记不住，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "打印机每张纸只打出上半截",
  "fault_category": "附件故障",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "打印机每张纸只打出上半截",
  "fault_category": "附件故障",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-050（即时消息）
**考题原文**：
```
售后你好
从休眠状态回来碰到个问题
A300，切换到全屏时图像被截掉一截
发生在今天刚上班那会儿
我看了标签：TEST-3-0047
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": "TEST-3-0047",
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "切换到全屏时图像被截掉一截",
  "fault_category": "显示异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "从休眠状态回来碰到个问题 A300，切换到全屏时图像被截掉一截",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0047' ai=None)
- symptom(gold='切换到全屏时图像被截掉一截' ai='从休眠状态回来碰到个问题 A300，切换到全屏时图像被截掉一截')
- missing_fields(gold=[] ai=['serial_number'])


### 3-052（即时消息）
**考题原文**：
```
售后你好
做例行维护检查碰到个问题
C500，切换到全屏时图像被截掉一截
发生在上周五收工前
我看了标签：TEST-3-0049
操作中途被迫停止，麻烦把可能的安全问题一并记录。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0049",
  "occurrence_time": "上周五收工前",
  "symptom": "切换到全屏时图像被截掉一截",
  "fault_category": "显示异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作中途被迫停止，麻烦把可能的安全问题一并记录。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "上周五收工前",
  "symptom": "切换到全屏时图像被截掉一截",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作中途被迫停止，麻烦把可能的安全问题一并记录。",
  "risk_review_required": true
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0049' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-053（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
准备下一项操作发现以下情况：更新提示成功但版本号没变。时间约为前天下午四点左右。设备是A300。附件照片上的编号为TEST-3-0050。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "前天下午四点左右",
  "symptom": "更新提示成功但版本号没变",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "前天下午四点左右",
  "symptom": "更新提示成功但版本号没变",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-054（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
准备下一项操作发现以下情况：外接温度传感器数值不停跳。时间约为上周五收工前。设备是B200。附件照片上的编号为TEST-3-0051。现在不敢继续用，怕下次出现同样情况时来不及处理。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "上周五收工前",
  "symptom": "外接温度传感器数值不停跳",
  "fault_category": "附件故障",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "明确风险表述",
  "risk_evidence": "现在不敢继续用，怕下次出现同样情况时来不及处理。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "上周五收工前",
  "symptom": "外接温度传感器数值不停跳",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "风险影响待澄清",
  "risk_evidence": "现在不敢继续用，怕下次出现同样情况时来不及处理。",
  "risk_review_required": true
}
```

**字段不一致**：
- risk_signal(gold='明确风险表述' ai='风险影响待澄清')
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-055（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
做例行维护检查发现以下情况：记录排序后部分条目看不见。设备是C500。附件照片上的编号为TEST-3-0052。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "记录排序后部分条目看不见",
  "fault_category": "软件故障",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "做例行维护检查发现",
  "symptom": "记录排序后部分条目看不见",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold=None ai='做例行维护检查发现')
- fault_category(gold='软件故障' ai='显示异常')
- missing_fields(gold=['occurrence_time'] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-056（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
准备恢复使用发现以下情况：外接温度传感器数值不停跳。时间约为今天早上七点多。设备是A300。附件照片上的编号为TEST-3-0053。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "外接温度传感器数值不停跳",
  "fault_category": "附件故障",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "外接温度传感器数值不停跳",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-058（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，电源键亮着但整机没有启动声。
客服：您说一下当时的情况。
客户：做班前自检，今天中午十二点，嗯，就是这么发现的。编号是TEST-3-0055，我刚核对过。操作中途被迫停止，麻烦把可能的安全问题一并记录。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0055",
  "occurrence_time": "今天中午十二点",
  "symptom": "电源键亮着但整机没有启动声",
  "fault_category": "电源异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作中途被迫停止，麻烦把可能的安全问题一并记录。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "电源键亮着但整机没有启动声",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作中途被迫停止，麻烦把可能的安全问题一并记录。",
  "risk_review_required": true
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0055' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-059（通话转写）
**考题原文**：
```
客户：你好，能听见吗？型号没看清这边有个情况，更新提示成功但版本号没变。
客服：您说一下当时的情况。
客户：做验收测试，这两天，具体哪天记不住，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "更新提示成功但版本号没变",
  "fault_category": "软件故障",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "更新提示成功但版本号没变",
  "fault_category": "软件故障",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-060（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，退出节能模式后屏幕不断闪烁。
客服：您说一下当时的情况。
客户：设备刚移到工作区，今天中午十二点，嗯，就是这么发现的。编号是TEST-3-0057，我刚核对过。操作中途被迫停止，麻烦把可能的安全问题一并记录。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0057",
  "occurrence_time": "今天中午十二点",
  "symptom": "退出节能模式后屏幕不断闪烁",
  "fault_category": "显示异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作中途被迫停止，麻烦把可能的安全问题一并记录。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "退出节能模式后屏幕不断闪烁",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作中途被迫停止，麻烦把可能的安全问题一并记录。",
  "risk_review_required": true
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0057' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-061（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，开机后只剩背光没有启动标志。
客服：您说一下当时的情况。
客户：做验收测试，嗯，就是这么发现的。编号是TEST-3-0058，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0058",
  "occurrence_time": null,
  "symptom": "开机后只剩背光没有启动标志",
  "fault_category": "显示异常",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "开机后只剩背光没有启动标志",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0058' ai=None)
- fault_category(gold='显示异常' ai='电源异常')
- missing_fields(gold=['occurrence_time'] ai=['serial_number', 'occurrence_time'])


### 3-063（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
设备刚移到工作区发现以下情况：附件托架无法卡入定位槽。设备是B200。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "附件托架无法卡入定位槽",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "刚移到工作区发现",
  "symptom": "附件托架无法卡入定位槽",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold=None ai='刚移到工作区发现')
- missing_fields(gold=['serial_number', 'occurrence_time'] ai=['serial_number'])


### 3-064（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
准备恢复使用发现以下情况：通讯线接头无法锁定。时间约为应该是前几天。设备是好像是C系列。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "应该是前几天",
  "symptom": "通讯线接头无法锁定",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model",
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "前几天",
  "symptom": "通讯线接头无法锁定",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='应该是前几天' ai='前几天')
- uncertain_fields(gold=['model', 'occurrence_time'] ai=['model'])


### 3-067（即时消息）
**考题原文**：
```
售后你好
从休眠状态回来碰到个问题
C500，插头接好后电源报警仍不消失
发生在今天刚上班那会儿
我看了标签：TEST-3-0064
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0064",
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "插头接好后电源报警仍不消失",
  "fault_category": "电源异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "从休眠状态回来碰到个问题 C500，插头接好后电源报警仍不消失",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0064' ai=None)
- symptom(gold='插头接好后电源报警仍不消失' ai='从休眠状态回来碰到个问题 C500，插头接好后电源报警仍不消失')
- missing_fields(gold=[] ai=['serial_number'])


### 3-068（通话转写）
**考题原文**：
```
客户：你好，能听见吗？好像是A系列这边有个情况，显示的波形和刻度位置错开。
客服：您说一下当时的情况。
客户：做班前自检，大概上周吧，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "显示的波形和刻度位置错开",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model",
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "大概上周",
  "symptom": "显示的波形和刻度位置错开",
  "fault_category": "显示异常",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='大概上周吧' ai='大概上周')
- missing_fields(gold=['serial_number'] ai=['model', 'serial_number'])
- uncertain_fields(gold=['model', 'occurrence_time'] ai=[])


### 3-069（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，通讯线接头无法锁定。
客服：您说一下当时的情况。
客户：做验收测试，今天刚上班那会儿，嗯，就是这么发现的。编号是TEST-3-0066，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0066",
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "通讯线接头无法锁定",
  "fault_category": "附件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "通讯线接头无法锁定",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0066' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-070（即时消息）
**考题原文**：
```
售后你好
做例行维护检查碰到个问题
C500，长时间待机后唤醒不了
我看了标签：TEST-3-0067
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0067",
  "occurrence_time": null,
  "symptom": "长时间待机后唤醒不了",
  "fault_category": "软件故障",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "长时间待机后唤醒不了",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0067' ai=None)
- fault_category(gold='软件故障' ai='电源异常')
- missing_fields(gold=['occurrence_time'] ai=['serial_number', 'occurrence_time'])


### 3-072（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，记录排序后部分条目看不见。
客服：您说一下当时的情况。
客户：从休眠状态回来，周一交班前，嗯，就是这么发现的。编号是TEST-3-0069，我刚核对过。现在不敢继续用，怕下次出现同样情况时来不及处理。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0069",
  "occurrence_time": "周一交班前",
  "symptom": "记录排序后部分条目看不见",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "现在不敢继续用，怕下次出现同样情况时来不及处理。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "周一交班前",
  "symptom": "记录排序后部分条目看不见",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "现在不敢继续用，怕下次出现同样情况时来不及处理。",
  "risk_review_required": true
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0069' ai=None)
- fault_category(gold='软件故障' ai='显示异常')
- missing_fields(gold=[] ai=['serial_number'])


### 3-073（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
准备下一项操作发现以下情况：导出进度完成却没有生成文件。时间约为昨天午休之后。设备是C500。现在不敢继续用，怕下次出现同样情况时来不及处理。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "昨天午休之后",
  "symptom": "导出进度完成却没有生成文件",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "现在不敢继续用，怕下次出现同样情况时来不及处理。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "昨天午休之后",
  "symptom": "导出进度完成却没有生成文件",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "风险影响待澄清",
  "risk_evidence": "现在不敢继续用，怕下次出现同样情况时来不及处理。",
  "risk_review_required": true
}
```

**字段不一致**：
- risk_signal(gold='明确风险表述' ai='风险影响待澄清')


### 3-074（通话转写）
**考题原文**：
```
客户：你好，能听见吗？A300这边有个情况，升降机构到中间位置就卡住。
客服：您说一下当时的情况。
客户：做班前自检，今天早上七点多，嗯，就是这么发现的。编号是TEST-3-0071，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": "TEST-3-0071",
  "occurrence_time": "今天早上七点多",
  "symptom": "升降机构到中间位置就卡住",
  "fault_category": "其他",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "升降机构到中间位置就卡住",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0071' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-075（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
核对设备状态发现以下情况：机器放在充电座上却越充越少。时间约为这两天，具体哪天记不住。设备是型号没看清。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "机器放在充电座上却越充越少",
  "fault_category": "电源异常",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "机器放在充电座上却越充越少",
  "fault_category": "电源异常",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-076（即时消息）
**考题原文**：
```
售后你好
设备刚移到工作区碰到个问题
C500，机器放在充电座上却越充越少
发生在今天早上七点多
我看了标签：TEST-3-0073
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0073",
  "occurrence_time": "今天早上七点多",
  "symptom": "机器放在充电座上却越充越少",
  "fault_category": "电源异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "机器放在充电座上却越充越少",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0073' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-078（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，屏幕隔一会儿就出现雪花点。
客服：您说一下当时的情况。
客户：设备刚移到工作区，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "屏幕隔一会儿就出现雪花点",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "设备刚移到工作区",
  "symptom": "屏幕隔一会儿就出现雪花点",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold=None ai='设备刚移到工作区')
- missing_fields(gold=['serial_number', 'occurrence_time'] ai=['serial_number'])


### 3-079（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
做例行维护检查发现以下情况：显示屏中央像蒙了一层雾。时间约为今天早上七点多。设备是C500。附件照片上的编号为TEST-3-0076。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "显示屏中央像蒙了一层雾",
  "fault_category": "显示异常",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "显示屏中央像蒙了一层雾",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-080（即时消息）
**考题原文**：
```
售后你好
从休眠状态回来碰到个问题
A300，导出进度完成却没有生成文件
发生在今天早上七点多
我看了标签：TEST-3-0077
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": "TEST-3-0077",
  "occurrence_time": "今天早上七点多",
  "symptom": "导出进度完成却没有生成文件",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "从休眠状态回来碰到个问题 A300，导出进度完成却没有生成文件",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0077' ai=None)
- symptom(gold='导出进度完成却没有生成文件' ai='从休眠状态回来碰到个问题 A300，导出进度完成却没有生成文件')
- missing_fields(gold=[] ai=['serial_number'])


### 3-081（即时消息）
**考题原文**：
```
售后你好
做验收测试碰到个问题
B200，接交流电时显示电池未安装
发生在这两天，具体哪天记不住
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "接交流电时显示电池未安装",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "接交流电时显示电池未安装",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- fault_category(gold='电源异常' ai='显示异常')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-082（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，机器放在充电座上却越充越少。
客服：您说一下当时的情况。
客户：做班前自检，大概上周吧，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "机器放在充电座上却越充越少",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "机器放在充电座上却越充越少",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-083（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
做验收测试发现以下情况：机身通风口吹出明显热风。时间约为周一交班前。设备是A300。附件照片上的编号为TEST-3-0080。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "周一交班前",
  "symptom": "机身通风口吹出明显热风",
  "fault_category": "其他",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "周一交班前",
  "symptom": "机身通风口吹出明显热风",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-084（即时消息）
**考题原文**：
```
售后你好
设备刚移到工作区碰到个问题
B200，切换到全屏时图像被截掉一截
发生在上周五收工前
我看了标签：TEST-3-0081
我们先把设备隔离了，刚才险些影响正常检查。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0081",
  "occurrence_time": "上周五收工前",
  "symptom": "切换到全屏时图像被截掉一截",
  "fault_category": "显示异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "我们先把设备隔离了，刚才险些影响正常检查。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "上周五收工前",
  "symptom": "切换到全屏时图像被截掉一截",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "我们先把设备隔离了，刚才险些影响正常检查。",
  "risk_review_required": true
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0081' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-085（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，电源模块发出间歇蜂鸣。
客服：您说一下当时的情况。
客户：设备刚移到工作区，今天早上七点多，嗯，就是这么发现的。编号是TEST-3-0082，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0082",
  "occurrence_time": "今天早上七点多",
  "symptom": "电源模块发出间歇蜂鸣",
  "fault_category": "电源异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天早上七点多",
  "symptom": "电源模块发出间歇蜂鸣",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0082' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-087（即时消息）
**考题原文**：
```
售后你好
从休眠状态回来碰到个问题
B200，底部防滑垫脱落导致倾斜
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "底部防滑垫脱落导致倾斜",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "底部防滑垫脱落导致倾斜",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "风险影响待澄清",
  "risk_evidence": "从休眠状态回来碰到个问题\nB200，底部防滑垫脱落导致倾斜",
  "risk_review_required": true
}
```

**字段不一致**：
- fault_category(gold='其他' ai='附件故障')
- risk_signal(gold='未提及风险影响' ai='风险影响待澄清')
- risk_review_required(gold=False ai=True)
- risk_evidence存在性(gold=无 ai=有)


### 3-088（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，附件托架无法卡入定位槽。
客服：您说一下当时的情况。
客户：做例行维护检查，嗯，就是这么发现的。编号是TEST-3-0085，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0085",
  "occurrence_time": null,
  "symptom": "附件托架无法卡入定位槽",
  "fault_category": "附件故障",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "附件托架无法卡入定位槽",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0085' ai=None)
- missing_fields(gold=['occurrence_time'] ai=['serial_number', 'occurrence_time'])


### 3-089（通话转写）
**考题原文**：
```
客户：你好，能听见吗？A300这边有个情况，机器内部偶尔传来金属碰撞声。
客服：您说一下当时的情况。
客户：做班前自检，大概上周吧，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "机器内部偶尔传来金属碰撞声",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "上周",
  "symptom": "机器内部偶尔传来金属碰撞声",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='大概上周吧' ai='上周')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-091（通话转写）
**考题原文**：
```
客户：你好，能听见吗？型号没看清这边有个情况，屏幕顶部出现一条不消失的亮带。
客服：您说一下当时的情况。
客户：做验收测试，大概上周吧，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "屏幕顶部出现一条不消失的亮带",
  "fault_category": "显示异常",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "大概上周",
  "symptom": "屏幕顶部出现一条不消失的亮带",
  "fault_category": "显示异常",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='大概上周吧' ai='大概上周')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-092（即时消息）
**考题原文**：
```
售后你好
准备恢复使用碰到个问题
A300，插头接好后电源报警仍不消失
发生在昨晚九点半
我看了标签：TEST-3-0089
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": "TEST-3-0089",
  "occurrence_time": "昨晚九点半",
  "symptom": "插头接好后电源报警仍不消失",
  "fault_category": "电源异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "昨晚九点半",
  "symptom": "插头接好后电源报警仍不消失",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0089' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-093（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，附件托架无法卡入定位槽。
客服：您说一下当时的情况。
客户：从休眠状态回来，今天中午十二点，嗯，就是这么发现的。其他的我暂时说不上来。现在不敢继续用，怕下次出现同样情况时来不及处理。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "附件托架无法卡入定位槽",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "现在不敢继续用，怕下次出现同样情况时来不及处理。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "附件托架无法卡入定位槽",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "风险影响待澄清",
  "risk_evidence": "现在不敢继续用，怕下次出现同样情况时来不及处理。",
  "risk_review_required": true
}
```

**字段不一致**：
- risk_signal(gold='明确风险表述' ai='风险影响待澄清')


### 3-094（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，显示屏中央像蒙了一层雾。
客服：您说一下当时的情况。
客户：从休眠状态回来，今天中午十二点，嗯，就是这么发现的。编号是TEST-3-0091，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0091",
  "occurrence_time": "今天中午十二点",
  "symptom": "显示屏中央像蒙了一层雾",
  "fault_category": "显示异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "显示屏中央像蒙了一层雾",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0091' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-098（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
设备刚移到工作区发现以下情况：设备移动时内部有零件滚动声。时间约为今天刚上班那会儿。设备是A300。附件照片上的编号为TEST-3-0095。我们先把设备隔离了，刚才险些影响正常检查。
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "设备移动时内部有零件滚动声",
  "fault_category": "其他",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "明确风险表述",
  "risk_evidence": "我们先把设备隔离了，刚才险些影响正常检查。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "设备移动时内部有零件滚动声",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "我们先把设备隔离了，刚才险些影响正常检查。",
  "risk_review_required": true
}
```

**字段不一致**：
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-099（即时消息）
**考题原文**：
```
售后你好
准备恢复使用碰到个问题
好像是B系列，画面颜色突然变成反相
发生在这两天，具体哪天记不住
先开个工单吧
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "画面颜色突然变成反相",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model",
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "画面颜色突然变成反相",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- uncertain_fields(gold=['model', 'occurrence_time'] ai=['model'])


### 3-100（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，输入小数时程序自动关闭。
客服：您说一下当时的情况。
客户：准备恢复使用，前天下午四点左右，嗯，就是这么发现的。编号是TEST-3-0097，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0097",
  "occurrence_time": "前天下午四点左右",
  "symptom": "输入小数时程序自动关闭",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "前天下午四点左右",
  "symptom": "输入小数时程序自动关闭",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0097' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-101（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
做验收测试发现以下情况：输入小数时程序自动关闭。时间约为今天刚上班那会儿。设备是A300。附件照片上的编号为TEST-3-0098。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "输入小数时程序自动关闭",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [
    "serial_number"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "今天刚上班那会儿",
  "symptom": "输入小数时程序自动关闭",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- missing_fields(gold=[] ai=['serial_number'])
- uncertain_fields(gold=['serial_number'] ai=[])


### 3-102（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
核对设备状态发现以下情况：退出节能模式后屏幕不断闪烁。时间约为大概上周吧。设备是B200。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "退出节能模式后屏幕不断闪烁",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "大概上周吧",
  "symptom": "退出节能模式后屏幕不断闪烁",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-103（即时消息）
**考题原文**：
```
售后你好
准备恢复使用碰到个问题
C500，底部防滑垫脱落导致倾斜
发生在今天中午十二点
我看了标签：TEST-3-0100
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0100",
  "occurrence_time": "今天中午十二点",
  "symptom": "底部防滑垫脱落导致倾斜",
  "fault_category": "其他",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "底部防滑垫脱落导致倾斜",
  "fault_category": "附件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0100' ai=None)
- fault_category(gold='其他' ai='附件故障')
- missing_fields(gold=[] ai=['serial_number'])


### 3-104（即时消息）
**考题原文**：
```
售后你好
准备恢复使用碰到个问题
A300，操作面板有一处尖锐毛边
发生在昨天午休之后
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "昨天午休之后",
  "symptom": "操作面板有一处尖锐毛边",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "昨天午休之后",
  "symptom": "操作面板有一处尖锐毛边",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作面板有一处尖锐毛边",
  "risk_review_required": true
}
```

**字段不一致**：
- risk_signal(gold='未提及风险影响' ai='明确风险表述')
- risk_review_required(gold=False ai=True)
- risk_evidence存在性(gold=无 ai=有)


### 3-105（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，电源键亮着但整机没有启动声。
客服：您说一下当时的情况。
客户：核对设备状态，上周五收工前，嗯，就是这么发现的。编号是TEST-3-0102，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0102",
  "occurrence_time": "上周五收工前",
  "symptom": "电源键亮着但整机没有启动声",
  "fault_category": "电源异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "上周五收工前",
  "symptom": "电源键亮着但整机没有启动声",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0102' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-106（即时消息）
**考题原文**：
```
售后你好
准备下一项操作碰到个问题
好像是C系列，设备每次启动到一半就断电
发生在应该是前几天
先开个工单吧
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "应该是前几天",
  "symptom": "设备每次启动到一半就断电",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model",
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "前几天",
  "symptom": "设备每次启动到一半就断电",
  "fault_category": "电源异常",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='应该是前几天' ai='前几天')
- missing_fields(gold=['serial_number'] ai=['model', 'serial_number'])
- uncertain_fields(gold=['model', 'occurrence_time'] ai=[])


### 3-108（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
从休眠状态回来发现以下情况：工作界面反复弹出同一个提示框。时间约为这两天，具体哪天记不住。设备是好像是B系列。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "工作界面反复弹出同一个提示框",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model",
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "工作界面反复弹出同一个提示框",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [
    "model"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- uncertain_fields(gold=['model', 'occurrence_time'] ai=['model'])


### 3-109（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，运行中电量从七成突然跳到零。
客服：您说一下当时的情况。
客户：做验收测试，嗯，就是这么发现的。编号是TEST-3-0106，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0106",
  "occurrence_time": null,
  "symptom": "运行中电量从七成突然跳到零",
  "fault_category": "电源异常",
  "missing_fields": [
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": null,
  "symptom": "运行中电量从七成突然跳到零",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number",
    "occurrence_time"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0106' ai=None)
- missing_fields(gold=['occurrence_time'] ai=['serial_number', 'occurrence_time'])


### 3-110（通话转写）
**考题原文**：
```
客户：你好，能听见吗？型号没看清这边有个情况，升降机构到中间位置就卡住。
客服：您说一下当时的情况。
客户：做验收测试，这两天，具体哪天记不住，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "升降机构到中间位置就卡住",
  "fault_category": "其他",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "升降机构到中间位置就卡住",
  "fault_category": "其他",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-112（即时消息）
**考题原文**：
```
售后你好
准备下一项操作碰到个问题
C500，输入小数时程序自动关闭
发生在今天中午十二点
我看了标签：TEST-3-0109
先开个工单吧
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0109",
  "occurrence_time": "今天中午十二点",
  "symptom": "输入小数时程序自动关闭",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "输入小数时程序自动关闭",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0109' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-113（通话转写）
**考题原文**：
```
客户：你好，能听见吗？A300这边有个情况，探头识别正常但按键没反应。
客服：您说一下当时的情况。
客户：核对设备状态，昨晚九点半，嗯，就是这么发现的。编号是TEST-3-0110，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": "TEST-3-0110",
  "occurrence_time": "昨晚九点半",
  "symptom": "探头识别正常但按键没反应",
  "fault_category": "附件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "昨晚九点半",
  "symptom": "探头识别正常但按键没反应",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0110' ai=None)
- fault_category(gold='附件故障' ai='其他')
- missing_fields(gold=[] ai=['serial_number'])


### 3-114（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，机器内部偶尔传来金属碰撞声。
客服：您说一下当时的情况。
客户：核对设备状态，上周五收工前，嗯，就是这么发现的。编号是TEST-3-0111，我刚核对过。操作中途被迫停止，麻烦把可能的安全问题一并记录。
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0111",
  "occurrence_time": "上周五收工前",
  "symptom": "机器内部偶尔传来金属碰撞声",
  "fault_category": "其他",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作中途被迫停止，麻烦把可能的安全问题一并记录。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "上周五收工前",
  "symptom": "机器内部偶尔传来金属碰撞声",
  "fault_category": "其他",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作中途被迫停止，麻烦把可能的安全问题一并记录。",
  "risk_review_required": true
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0111' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-116（通话转写）
**考题原文**：
```
客户：你好，能听见吗？A300这边有个情况，记录排序后部分条目看不见。
客服：您说一下当时的情况。
客户：设备刚移到工作区，上周五收工前，嗯，就是这么发现的。其他的我暂时说不上来。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "上周五收工前",
  "symptom": "记录排序后部分条目看不见",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "上周五收工前",
  "symptom": "记录排序后部分条目看不见",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- fault_category(gold='软件故障' ai='显示异常')


### 3-117（邮件）
**考题原文**：
```
主题：申请技术支持
售后团队您好：
准备下一项操作发现以下情况：通讯线接头无法锁定。时间约为这两天，具体哪天记不住。设备是型号没看清。请告知是否需要安排现场检查。
```

**人工 gold**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天，具体哪天记不住",
  "symptom": "通讯线接头无法锁定",
  "fault_category": "附件故障",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [
    "occurrence_time"
  ],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": null,
  "serial_number": null,
  "occurrence_time": "这两天",
  "symptom": "通讯线接头无法锁定",
  "fault_category": "附件故障",
  "missing_fields": [
    "model",
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- occurrence_time(gold='这两天，具体哪天记不住' ai='这两天')
- uncertain_fields(gold=['occurrence_time'] ai=[])


### 3-118（通话转写）
**考题原文**：
```
客户：你好，能听见吗？C500这边有个情况，恢复默认设置后无法保存新参数。
客服：您说一下当时的情况。
客户：做班前自检，前天下午四点左右，嗯，就是这么发现的。编号是TEST-3-0115，我刚核对过。操作中途被迫停止，麻烦把可能的安全问题一并记录。
```

**人工 gold**：
```json
{
  "model": "C500",
  "serial_number": "TEST-3-0115",
  "occurrence_time": "前天下午四点左右",
  "symptom": "恢复默认设置后无法保存新参数",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作中途被迫停止，麻烦把可能的安全问题一并记录。",
  "risk_review_required": true
}
```

**AI 复标答案**：
```json
{
  "model": "C500",
  "serial_number": null,
  "occurrence_time": "前天下午四点左右",
  "symptom": "恢复默认设置后无法保存新参数",
  "fault_category": "软件故障",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "明确风险表述",
  "risk_evidence": "操作中途被迫停止，麻烦把可能的安全问题一并记录。",
  "risk_review_required": true
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0115' ai=None)
- missing_fields(gold=[] ai=['serial_number'])


### 3-119（通话转写）
**考题原文**：
```
客户：你好，能听见吗？A300这边有个情况，长时间待机后唤醒不了。
客服：您说一下当时的情况。
客户：从休眠状态回来，昨天午休之后，嗯，就是这么发现的。编号是TEST-3-0116，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "A300",
  "serial_number": "TEST-3-0116",
  "occurrence_time": "昨天午休之后",
  "symptom": "长时间待机后唤醒不了",
  "fault_category": "软件故障",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "A300",
  "serial_number": null,
  "occurrence_time": "昨天午休之后",
  "symptom": "长时间待机后唤醒不了",
  "fault_category": "电源异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0116' ai=None)
- fault_category(gold='软件故障' ai='电源异常')
- missing_fields(gold=[] ai=['serial_number'])


### 3-120（通话转写）
**考题原文**：
```
客户：你好，能听见吗？B200这边有个情况，开机后只剩背光没有启动标志。
客服：您说一下当时的情况。
客户：准备下一项操作，今天中午十二点，嗯，就是这么发现的。编号是TEST-3-0117，我刚核对过。请问能不能安排售后检查？
```

**人工 gold**：
```json
{
  "model": "B200",
  "serial_number": "TEST-3-0117",
  "occurrence_time": "今天中午十二点",
  "symptom": "开机后只剩背光没有启动标志",
  "fault_category": "显示异常",
  "missing_fields": [],
  "uncertain_fields": [],
  "risk_signal": "未提及风险影响",
  "risk_evidence": null,
  "risk_review_required": false
}
```

**AI 复标答案**：
```json
{
  "model": "B200",
  "serial_number": null,
  "occurrence_time": "今天中午十二点",
  "symptom": "开机后只剩背光没有启动标志",
  "fault_category": "显示异常",
  "missing_fields": [
    "serial_number"
  ],
  "uncertain_fields": [],
  "risk_signal": "风险影响待澄清",
  "risk_evidence": "准备下一项操作，今天中午十二点，嗯，就是这么发现的。",
  "risk_review_required": true
}
```

**字段不一致**：
- serial_number(gold='TEST-3-0117' ai=None)
- risk_signal(gold='未提及风险影响' ai='风险影响待澄清')
- risk_review_required(gold=False ai=True)
- missing_fields(gold=[] ai=['serial_number'])
- risk_evidence存在性(gold=无 ai=有)


## 全部 120 行速览（✓=一致 ○=AI解析失败 ✗=不一致/疑点）

| case_id | 解析 | model | serial | time | symptom | fc | miss | unc | rs | rr | 接地 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 3-001 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-002 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ |
| 3-003 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-004 | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-005 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-006 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-007 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-008 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-009 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-010 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-011 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-012 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-013 | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-014 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-015 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-016 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-017 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-018 | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-019 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ |
| 3-020 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-021 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-022 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-023 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-024 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-025 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-026 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-027 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-028 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-029 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-030 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-031 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-032 | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-033 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-034 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-035 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-036 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-037 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-038 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-039 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-040 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-041 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-042 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-043 | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✗ | ✗ | ✓ |
| 3-044 | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-045 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-046 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-047 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-048 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-049 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-050 | ✓ | ✓ | ✗ | ✓ | ✗ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-051 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-052 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-053 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-054 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✗ | ✓ | ✓ |
| 3-055 | ✓ | ✓ | ✓ | ✗ | ✓ | ✗ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-056 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-057 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-058 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-059 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-060 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-061 | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-062 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-063 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-064 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-065 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-066 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-067 | ✓ | ✓ | ✗ | ✓ | ✗ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-068 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-069 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-070 | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-071 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-072 | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-073 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ |
| 3-074 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-075 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-076 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-077 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-078 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-079 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-080 | ✓ | ✓ | ✗ | ✓ | ✗ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-081 | ✓ | ✓ | ✓ | ✗ | ✓ | ✗ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-082 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-083 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-084 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-085 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-086 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-087 | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ |
| 3-088 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-089 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-090 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-091 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-092 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-093 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ |
| 3-094 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-095 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-096 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-097 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-098 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-099 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-100 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-101 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-102 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-103 | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-104 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓ |
| 3-105 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-106 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ |
| 3-107 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-108 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-109 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-110 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-111 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-112 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-113 | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-114 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-115 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-116 | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 3-117 | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ |
| 3-118 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-119 | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ |
| 3-120 | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✗ | ✓ | ✗ | ✗ | ✓ |
