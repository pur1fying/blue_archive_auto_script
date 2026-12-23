---
id: py-event-recap-story-merge
title: 5 服活动剧情回顾自动化（event_recap_story）合流 master 与前端/插件入口对接
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: master
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: true
deps:
  - "[[py-frr-daily-modules-stabilize]]"
updated: 2026-12-13
tags:
  - baas-roadmap
  - p0
---

# 5 服活动剧情回顾自动化（event_recap_story）合流 master 与前端/插件入口对接

## 当前上下文与卡点

- **代码现状（`total-assault-auto-fight` @ `ed5437ab1`，2026-12-11）**：在 `6887ff74d`（5 服基础流程 + 8 张模板 + 325 行单测）、`7ec81b35d`（解锁发光等待与进战超时放宽）与 `fdead69c7`（锁定关卡处理、双活动切换、卡片跳过回退 + CN 实截 `stage-locked.png`/`switch-event.png`）基础上，`ed5437ab1` 于 `127.0.0.1:16448` 真机无损补采 `JP`、`Global_en-us`、`Global_zh-tw`、`Global_ko-kr` 全部 4 组 `stage-locked.png` `(1113, 272, 1143, 309)` 与零背景透出 `switch-event.png` `(73, 164, 119, 181)`，更新 `test_event_recap_story.py` 强制校验 5 服 × 10 模板（`pytest tests/core` 58/58、`test_event_recap_story.py` 17/17、`ocr_catalog` 0 解析错误），并在 **国际服真机实测完整跑通情人节 ↔ 若藻双活动全通（`02` 锁关 → 自动切若藻清 `01–08` → 自动切回情人节清 `02` → `Complete!` 返回 `cleared`，`779.3s`，0 报错/0 重试）+ 顺延清空 227 号温泉乡与新春狂想曲 `01–03`**。
- **当前卡点**：已于 `58bad0b9e` 将 `pur1fy_dev`（`a196682e9`）合入 `master`（同步把 `event_recap_display-setting` / `event_recap_menu` 迁入 `core/main_page.py`、合并 `AGENTS.md` 至 20,237 B，验收 `pytest tests/core` 32/32、`tests/self_tests` 63/63、`ocr_catalog` 0 错误）；剩余待在 `baas.auto-push` 插件或 `baas-tauri` 前端暴露 `event_recap_story` 任务触发入口。

## 子任务清单

- [x] 完成 5 服活动剧情回顾自动化逻辑、锁定关卡/双活动切换/跳过回退、5 服全套真机无损模板（含 CN/JP/Global 三语 `stage-locked`/`switch-event`）、国际服双活动真机全通验收、`core/image.py` 通用原语与完整单元测试（`6887ff74d`、`7ec81b35d`、`fdead69c7`、`ed5437ab1`）
- [x] Rebase/合并至 `master`，跑通 `pytest tests/core` 与 `tests/self_tests` 验证无回归（`58bad0b9e`，`pytest tests/core` 32/32、`tests/self_tests` 63/63、`ocr_catalog` 0 错误）
- [ ] 在 `baas.auto-push` 插件或 `baas-tauri` 前端暴露 `event_recap_story` 任务入口（跨仓联动 `baas-tauri`）

## 关联节点

- **上游依赖**：[[py-frr-daily-modules-stabilize]]
- **解锁下游**：无（终端/独立演进节点）
