---
id: py-rolling-events-maintenance
title: 5 服周期活动持续适配、主线/区域跟随与 tests/service 回归套件补齐
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: master / fix/cn-activity-entry-guard
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: in_progress
priority: P1
ready: false
deps:
  - "[[py-test-harness-ocr-catalog]]"
  - "[[py-workflows-api-events]]"
updated: 2026-12-20
tags:
  - baas-roadmap
  - p1
---

# 5 服周期活动持续适配、主线/区域跟随与 tests/service 回归套件补齐

## 当前上下文与卡点

- **国服活动入口核对**（基于 `0c8d5ad2`，关联 #549）：MuMu 实机大厅轮播在 6.72 秒内匹配当期图标和横幅，测试在点击前停止。上期、混合与单入口回放均跳过。两处同时保留旧活动时仍需核对开放时间。

- **高频迭代现状**：近期持续合入社区与核心适配：`bdbc5dd68` PR #650（Global `DiveIntoOcean`, `GIT GUO`）、`d43847438` PR #628（CN `ForWhomTheArtIsFor...`, `Ericz`）、`e44ee820d` PR #615（JP `ForWhomTheArtIsFor...`, `sk1lyn3`）；当前进度 `max_region` = `CN:29 / Global:28 / JP:30`，`main_story_available_episodes` = `CN:1-9 / Global:1-12 / JP:1-12`。
- **回归套件缺口**：`AGENTS.md` §7 提及的 `tests/service/`、`tests/core/test_task_retry.py`、`tests/core/ocr/` 在当前 `master` 上尚不存在（历史仅存于旧服务分支 `8c861fc24`），需结合 [[py-workflows-api-events]] 一并补齐使文档内测试命令全量可跑通。

## 子任务清单

- [x] 维持 `activity_utils.py` 统一活动框架与 CN/JP/Global 周期活动/主线/区域常态更新（最新 `bdbc5dd68` #650）
- [x] 国服通用活动流程从大厅进入前核对图标和横幅，25 秒内未能确认则跳过
- [ ] 随游戏版本迭代跟进 CN 主线 Ep10–12、各服新区域与周期活动适配及三语模板同步
- [ ] 补齐 `master` 上的 `tests/service/`（含工作流 API/传输层/Android overlay 契约回归）与 `tests/core/ocr/` 单元测试，使 `AGENTS.md` §7 测试命令全量可运行

## 关联节点

- **上游依赖**：[[py-test-harness-ocr-catalog]]、[[py-workflows-api-events]]
- **解锁下游**：无（终端/独立演进节点）
