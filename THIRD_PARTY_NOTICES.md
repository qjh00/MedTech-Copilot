# THIRD_PARTY_NOTICES

本项目（MedTech Copilot）采用 MIT License（见 [LICENSE](LICENSE)），并在开发与运行中使用或参考以下第三方组件、模型与公开资料。各组件的许可证与版权归其各自作者所有。

## 1. 运行依赖（Python / Node.js）

| 组件 | 用途 | 许可证 |
|---|---|---|
| sqlite-vec | SQLite 向量检索扩展 | MIT |
| FastAPI / Starlette / Pydantic | Web API 框架与数据校验 | MIT |
| uvicorn / httpx / python-multipart | ASGI 服务与 HTTP 客户端 | BSD / MIT |
| pdfplumber / python-docx | PDF / Word 文档解析 | MIT |
| PyYAML | YAML 配置解析 | MIT |
| PyTorch | 深度学习推理运行时 | BSD-3-Clause |
| transformers / sentencepiece | 预训练模型加载与分词 | Apache-2.0 |
| pytest | 自动化测试框架 | MIT |
| Vue 3 / Vite / Element Plus | 前端框架、构建工具与 UI 组件库 | MIT |

说明：本项目未使用 AGPL 许可的组件（例如未使用 PyMuPDF）。

## 2. 模型

| 模型 | 用途 | 许可证 / 来源 |
|---|---|---|
| BAAI/bge-m3 | 文本向量化（1024 维） | MIT（BAAI 开源模型） |
| BAAI/bge-reranker-base | 交叉编码器重排 | MIT（BAAI 开源模型） |
| qwen3.8-flash（DashScope 兼容接口） | 问答生成 / 字段抽取 / 故障分类 | 商用 API 服务，遵循服务方条款 |
| Qwen2.5-7B-Instruct + LoRA 适配器（可选） | 工单草稿生成微调实验 | Apache-2.0（基座模型） |

## 3. 数据集与公开资料

- `模拟文档/`、`模拟工单/`、`evaluation/`、`data/workorders/` 中的文档与语料均为项目**自建合成数据**，不含真实患者、客户或设备信息，不代表任何真实厂商产品。
- `data/workorders/` 含 9 条来自美国 FDA MAUDE 公开数据库的报告节选（中文为项目自译），每条均保留来源链接，仅用于合成数据集的标注参考；其内容不构成医疗或维修建议。
- `prompts/` 目录中的全部提示词为项目原创，未复制任何第三方课程或专有提示词。

## 4. 开发工具

- 本项目在开发过程中使用 Trae 进行 AI 辅助编程，产品设计、架构决策、数据构造与工程验证由项目作者完成。
