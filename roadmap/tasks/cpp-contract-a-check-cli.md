---
id: cpp-contract-a-check-cli
title: Contract A 运行时事件流、五服共享资源与 --check 无头校验
lane: cpp自动战斗
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: true
deps:
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p0
---

# Contract A 运行时事件流、五服共享资源与 --check 无头校验

## 当前上下文与卡点

- **代码现状**：已在 `BAAS_Cpp` `pur1fy_dev`（`1533f32`, `8f36376`，当前 HEAD `cf7cd7a` 领先 `main` 23 个提交）完成核心代码实现：`apps/BAAS/include/module/auto_fight/RuntimeEventSink.h`、`apps/BAAS/main.cpp`（`--event-stream`/`--workflow-id`/`--run-id`/`--parent-pid`/`--check`）、`apps/BAAS/src/module/auto_fight/workflow/WorkflowCheckCli.cpp` 与 `apps/BAAS/resource/image/{shared,CN,Global,JP}`。
- **P0/P1 实机模板缺口**：`CN/zh-cn` 已具备 `fight/{pause-button,pause-notice,restart-notice,retreat-notice}.png` 与 `total_assault/formation.png`；但 `Global/{en-us,ko-kr,zh-tw}` 缺 `fight/restart-notice.png`，`JP/ja-jp` **完全缺失 `fight/` 目录模板**（仅继承 `shared/fight/pause-button.png`，缺 `apps/BAAS/resource/feature/fight.json` 引用的 `pause-notice`/`retreat-notice`/`restart-notice`）；共享技能模板当前覆盖 26 名学生（`shared/skill/{active,l_inactive,r_inactive}`）。
- **卡点**：需补齐日服/国际服战斗弹窗模板，并随 `pur1fy_dev` 合入 `main` 与 Python Runner / BAAS Raid 前端联调。

## 子任务清单

- [x] 实现 Contract A NDJSON 事件流（`run_started`/`state_entered`/`action_started`/`action_completed`/`transition_selected`/`run_completed`/`run_failed`）与 `--parent-pid` 守护（`1533f32`） ^bd1731
- [x] 构建零 OpenCV 独立 `baas_workflow_check` 并合入 `BAAS_APP --check` 排他模式（`1533f32`, `8f36376`）
- [x] 抽出 `shared/skill`（26 名学生）与 `shared/fight/pause-button.png` 共享资源（`1533f32`）
- [ ] 补齐非 CN 服战斗模板缺口：`JP/ja-jp` 缺失 `fight/{pause-notice,retreat-notice,restart-notice}.png`，`Global/{en-us,ko-kr,zh-tw}` 缺失 `fight/restart-notice.png`
- [ ] 随 `pur1fy_dev` 合入 `main` 并与 Python `service/` Runner / BAAS Raid 前端联调 Contract A 事件流

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **解锁下游**：[[cpp-single-binary-slim-ort]]、[[py-total-assault-cpp-runner]]、[[tauri-autofight-workbench]]、[[tauri-updater-cpp-dual-sha]]、[[go-baas-validator-cli-to-cgo]]、[[go-baas-runtime-orchestration]]
