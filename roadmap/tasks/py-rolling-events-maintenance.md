---
id: py-rolling-events-maintenance
title: 5 服周期活动持续适配、主线/区域跟随与 tests/service 回归套件补齐
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: master / fix/event-quest-takeover-243
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: in_progress
priority: P1
ready: false
deps:
  - "[[py-test-harness-ocr-catalog]]"
  - "[[py-workflows-api-events]]"
updated: 2026-12-26
tags:
  - baas-roadmap
  - p1
---

# 5 服周期活动持续适配、主线/区域跟随与 tests/service 回归套件补齐

## 当前上下文与卡点

- [Kiramei/baas-tauri#243](https://github.com/Kiramei/baas-tauri/issues/243) 的活动 Quest 接管已在 `d5c7a45ff` 实现。国服模拟器从列表进入 01 关并检查挑战目标，开战前停止。五服共 11 个任务标签模板通过离线识别，27 个非目标状态均未触发推图。Steam 国际服实机与完整战斗待验。
- **高频迭代现状**：近期持续合入社区与核心适配：`bdbc5dd68` PR #650（Global `DiveIntoOcean`, `GIT GUO`）、`d43847438` PR #628（CN `ForWhomTheArtIsFor...`, `Ericz`）、`e44ee820d` PR #615（JP `ForWhomTheArtIsFor...`, `sk1lyn3`）；2026-12-18 工作区已完成国服本期「魔法少女 Heavy Caliber ～埃拉的野心与正义的资格～」（复用 `JP_2025_10_22`，2026-12-17 ~ 2026-12-31，故事 10 关 / 任务 12 关）`enter1/2/3` 无损实截与 `current_game_activity.CN` 切换，实机零消耗验收 `enter1/2/3` 全部命中进入 `activity_menu`；并补回 CN 单部队剧情编组无问号标题模板 `activity_unit-formation`（`src/images/CN/activity/common/unit-formation.png`，`(105, 7, 199, 38)`），修复 `7afdcb80a9b` 将 `activity_formation` 改为 `编组 ?` 后活动剧情单部队编组界面卡住的问题（`JP_2025_10_22` 已合入 `origin/master` `6fdd20924` 并于 `910a19160` 同步至本地 `master`；`activity_unit-formation` 已本地提交 `894b3942d`，待推送）。当前进度 `max_region` = `CN:29 / Global:28 / JP:30`，`main_story_available_episodes` = `CN:1-9 / Global:1-12 / JP:1-12`。
- **回归套件缺口**：`AGENTS.md` §7 提及的 `tests/service/`、`tests/core/test_task_retry.py`、`tests/core/ocr/` 在当前 `master` 上尚不存在（历史仅存于旧服务分支 `8c861fc24`），需结合 [[py-workflows-api-events]] 一并补齐使文档内测试命令全量可跑通。

- **国服活动入口核对**（基于 `0c8d5ad2`，关联 #549）：MuMu 实机大厅轮播在 6.72 秒内匹配当期图标和横幅，测试在点击前停止。上期、混合与单入口回放均跳过。两处同时保留旧活动时仍需核对开放时间。
- **国服 `to_activity` 大厅弹窗处理**：在 `to_activity` 的 `co_detect` 中为 CN 前置 `main_page_news`/`news2`/`event-ending-notice`/`net-work-unstable`/`fail-to-load-game-resources` 点击项（坐标同 `SERVER_MAIN_PAGE_IMG_REACTIONS['CN']`，不含认证超时弹窗，后者仍由默认 `recover_on_auth_timeout=True` 处理），全部复用已有 CN 模板与 `x_y_range`，不新增图像资产。

## 子任务清单

- [x] 维持 `activity_utils.py` 统一活动框架与 CN/JP/Global 周期活动/主线/区域常态更新（最新 `bdbc5dd68` #650）
- [x] 接管已选中的活动 Quest 列表，复用现有的星级、挑战与体力检查（Kiramei/baas-tauri#243）
- [x] 国服通用活动流程从大厅进入前核对图标和横幅，25 秒内未能确认则跳过
- [x] 国服 `to_activity` 进入活动菜单时关闭大厅公告/活动结束/网络弹窗，避免被弹窗遮挡导致 600s 静默超时
- [ ] 随游戏版本迭代跟进 CN 主线 Ep10–12、各服新区域与周期活动适配及三语模板同步
- [ ] 补齐 `master` 上的 `tests/service/`（含工作流 API/传输层/Android overlay 契约回归）与 `tests/core/ocr/` 单元测试，使 `AGENTS.md` §7 测试命令全量可运行

## 关联节点

- **上游依赖**：[[py-test-harness-ocr-catalog]]、[[py-workflows-api-events]]
- **解锁下游**：无（终端/独立演进节点）
