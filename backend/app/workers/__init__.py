# -*- coding: utf-8 -*-
"""异步任务执行器（WORKER-*，TS-09 方案 A：SQLite 任务表 + 进程内 worker）。

任务状态机落库（pending/running/succeeded/failed），失败可人工重跑；
守护循环与 API 触发留 T-22，本包先提供可单测的执行入口。
"""
