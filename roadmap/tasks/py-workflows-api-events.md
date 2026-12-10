---
id: py-workflows-api-events
title: 本地轴仓库 Trigger 通道 CRUD 存储与 Contract A auto_fight_event 推送
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: total-assault-auto-fight
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: true
deps:
  - "[[py-headless-service-transport]]"
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p0
---

# 本地轴仓库 Trigger 通道 CRUD 存储与 Contract A auto_fight_event 推送

## 当前上下文与卡点

- **架构对齐与已落地进度（`total-assault-auto-fight` @ `342626c7f`，2026-12-06）**：依据 `backend-service.mdx` 四通道红线（`0f0526068`），本地轴库 CRUD **不另起旁路 REST 路由**，已统一走 `Trigger` 通道实现：`service/workflows/store.py`（423 行，无损原始 JSON、路径穿越防护、`expected_revision` 冲突检测）、`service/api/commands.py`（`list/get/save/delete_local_workflow`）、`service/conf/{manager,paths}.py`（保留 `"workflows"` 目录）、`service/runtime.py` 及 `tests/service/test_local_workflows.py`（276 行单测），前端 `baas-tauri@4ff82ed` 已同步迁移对接。
- **剩余缺口**：`service/channels/provider.py` 尚待补齐 Contract A `auto_fight_event` 推送转发与广播单测，并确认与 Android 14 文件 overlay 兼容后合流 `master`。
- **就绪说明**：上游依赖均已 `done`，Contract A NDJSON 协议规范已在 `BAAS_Cpp` `pur1fy_dev`（`1533f32`，见 [[cpp-contract-a-check-cli]]）定型，可直接完成收尾。

## 子任务清单

- [x] 实现 Trigger 通道本地轴库 CRUD 存储（`service/workflows/store.py` + `service/api/commands.py` 4 命令、无损原始 JSON、路径穿越防护、`expected_revision` 冲突检测及 `service/conf/{manager,paths}.py` 保留 `"workflows"` 目录，`342626c7f`）
- [x] 补齐 `tests/service/test_local_workflows.py`（276 行）单元测试覆盖本地轴 CRUD 与并发冲突检测（`342626c7f`）
- [ ] 在 `service/channels/provider.py` 转发 Contract A `auto_fight_event` 推送帧（保持 Android 14 文件 overlay 协议兼容），补齐事件广播单测并合流 `master`

## 关联节点

- **上游依赖**：[[py-headless-service-transport]]、[[cpp-arch-workflow-core]]
- **解锁下游**：[[py-total-assault-cpp-runner]]、[[tauri-autofight-workbench]]、[[tauri-android-service-overlay]]、[[go-baas-runtime-orchestration]]、[[py-rolling-events-maintenance]]
