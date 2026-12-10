---
id: py-event-recap-story-merge
title: 5 服活动剧情回顾自动化（event_recap_story）合流 master 与前端/插件入口对接
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: total-assault-auto-fight
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: true
deps:
  - "[[py-frr-daily-modules-stabilize]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p0
---

# 5 服活动剧情回顾自动化（event_recap_story）合流 master 与前端/插件入口对接

## 当前上下文与卡点

- **代码现状（`total-assault-auto-fight` @ `fdead69c7`，2026-12-10）**：在 `6887ff74d`（5 服基础流程 + 全套 8 张模板 + 325 行单测）基础上，新增 `7ec81b35d`（解锁发光等待与进战超时放宽）与 `fdead69c7`（锁定关卡处理、双活动切换、卡片跳过回退 + CN 实截 `stage-locked.png` / `switch-event.png` 与 +95 行单测）。
- **当前卡点**：新增的 `stage-locked.png` / `switch-event.png` 仅完成 CN 实机截取（依严禁跨服复制规则，其余 4 服留空待补采，见 [[py-5server-templates-audit]]）；需合流至 `master` 并在 `baas.auto-push` 插件或 `baas-tauri` 前端暴露任务触发入口。

## 子任务清单

- [x] 完成 5 服活动剧情回顾自动化逻辑、锁定关卡/双活动切换/跳过回退、CN 新增模板、`core/image.py` 通用原语与完整单元测试（`6887ff74d`、`7ec81b35d`、`fdead69c7`）
- [ ] Rebase/合并至 `master`，跑通 `pytest tests/core` 与 `tests/self_tests` 验证无回归
- [ ] 在 `baas.auto-push` 插件或 `baas-tauri` 前端暴露 `event_recap_story` 任务入口（跨仓联动 `baas-tauri`）

## 关联节点

- **上游依赖**：[[py-frr-daily-modules-stabilize]]
- **解锁下游**：无（终端/独立演进节点）
