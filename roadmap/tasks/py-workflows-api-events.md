---
id: py-workflows-api-events
title: 本地轴仓库 HTTP API (/api/v1/workflows/local) 与 Contract A auto_fight_event 推送
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: master（待建特性分支）
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: todo
priority: P0
ready: true
deps:
  - "[[py-headless-service-transport]]"
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p0
---

# 本地轴仓库 HTTP API (/api/v1/workflows/local) 与 Contract A auto_fight_event 推送

## 当前上下文与卡点

- **P0 核心缺口（当前立即可推进）**：经核遍 `blue_archive_auto_script` 全部分支、worktree 与 stash，`service/api/` 目前仅含 `{http,commands,security,state,ws_*}.py`，**尚无 `workflows.py`**；`service/channels/provider.py` 与 `service/conf/manager.py` 均无 `auto_fight_event` 推送与 `"workflows"` 配置分类。
- **强跨仓需求**：`baas-tauri` `origin/pur1fy_dev`（`f23a43c`/`11341a3`）的 AutoFight 工作台与 `origin/feat/autofight-updater-and-runner`（`b49d715` `bootstrap.py`）的 Android overlay 已按此契约编写，急需 Python 后端落地。
- **就绪说明**：Contract A NDJSON 协议规范已在 `BAAS_Cpp` `pur1fy_dev` (`1533f32`，见 [[cpp-contract-a-check-cli]]) 定型实现，本节点无需等待 C++ 发版即可立即开工。

## 子任务清单

- [ ] 实现 `service/api/workflows.py`（`workflows_router` 挂载 `/api/v1/workflows/local` CRUD、无损原始 JSON 读写、路径穿越防护、`expected_revision` HTTP 409 并发冲突检测）并在 `service/app.py` 注册
- [ ] 在 `service/conf/manager.py` 支持 `"workflows"` 目录监听/快照分类，在 `service/channels/provider.py` 转发 Contract A `auto_fight_event` WS 帧（保持 Android 14 文件 overlay 协议兼容）
- [ ] 补齐 `tests/service/` 单元测试覆盖本地轴 CRUD、409 冲突与事件广播

## 关联节点

- **上游依赖**：[[py-headless-service-transport]]、[[cpp-arch-workflow-core]]
- **解锁下游**：[[py-total-assault-cpp-runner]]、[[tauri-autofight-workbench]]、[[tauri-android-service-overlay]]、[[go-baas-runtime-orchestration]]、[[py-rolling-events-maintenance]]
