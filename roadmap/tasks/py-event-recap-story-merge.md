---
id: py-event-recap-story-merge
title: 5 服活动剧情回顾自动化（event_recap_story）合流 master 与前端/插件入口对接
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: true
deps:
  - "[[py-frr-daily-modules-stabilize]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p0
---

# 5 服活动剧情回顾自动化（event_recap_story）合流 master 与前端/插件入口对接

## 当前上下文与卡点

- **代码现状**：`blue_archive_auto_script` `pur1fy_dev` @ `6887ff74d`（2026-12-05，ahead `master` 3 commits：`06a121806`, `e42357d1d`, `6887ff74d`；behind 7 commits），包含完整的 5 服活动剧情回顾自动化 `module/event_recap_story.py`（607 行）、5 服 `event_recap/` 全套 8 张模板 + `x_y_range`、`core/image.py` `swipe_and_check_changed`/`wait_region_settle`、`core/color.py` uint8 防下溢修复、`tests/core/test_event_recap_story.py`（325 行）与 `tests/tasks/catalog.py`。
- **当前卡点**：代码与单测已完备，仅需 rebase/合流至 `master` 并在 `baas.auto-push` 插件或 `baas-tauri` 前端暴露任务触发入口。

## 子任务清单

- [x] 完成 5 服活动剧情回顾自动化逻辑、全套 5 服模板、`core/image.py` 通用滑动/静置原语与 325 行单元测试（`6887ff74d`）
- [ ] Rebase/合并 `pur1fy_dev` 至 `master`，跑通 `pytest tests/core` 与 `tests/self_tests` 验证无回归
- [ ] 在 `baas.auto-push` 插件或 `baas-tauri` 前端暴露 `event_recap_story` 任务入口（跨仓联动 `baas-tauri`）

## 关联节点

- **上游依赖**：[[py-frr-daily-modules-stabilize]]
- **解锁下游**：无（终端/独立演进节点）
