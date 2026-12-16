---
id: py-frr-daily-modules-stabilize
title: 制约解除决战 5 服稳定化、主线/常规关卡推进与多服弹窗适配
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: master
owner: pur1fy
phase: STAGE 1 · 底层核心
status: done
priority: P0
ready: false
deps:
  - "[[py-test-harness-ocr-catalog]]"
updated: 2026-12-16
tags:
  - baas-roadmap
  - p0
---

# 制约解除决战 5 服稳定化、主线/常规关卡推进与多服弹窗适配

## 当前上下文与卡点

- 国服「有即将结束的活动。」通知以首句为模板，避开活动图标。ADB 无损实截 3 帧，返回大厅和任务一次性弹窗流程均命中右上角关闭按钮。原始 1440p 及缩放至 1080p、900p、720p 的回放最低相似度为 0.936，测试拦截了点击。
- **代码现状**：`blue_archive_auto_script` `master` @ `26263cc13`（`5c6c9f974`、`f4897c07c`、`03defb2ff` 制约解除决战多服与已通关卡片/原生语言 OCR 修复 + 937 行 `tests/core/test_final_restriction_rls.py`；`bb992be97` 国服主线 Vol.6 Ep9；`ab5881758` 国服普通/困难 `max_region=29`；`b2c44da13` 活动挑战/星级汇总表；`ea4c17126`/`9108c5abe`/`2b3f6c1c0`/`49d77b223` 日/国际服弹窗与大厅坐标更新）。

## 子任务清单

- [x] 稳定化 5 服制约解除决战（`module/final_restriction_rls.py`）编队检测、战斗倍速/自动与跨赛季调度并补齐 937 行单测（`f4897c07c`, `03defb2ff`）
- [x] 完成国服主线 Ep9、常规图 Area 29、活动挑战与三星完成度汇总、日/国际服新版大厅与一次性弹窗适配（`b2c44da13`..`ab5881758`）
- [x] 在国服返回大厅和任务启动时识别并关闭即将结束的活动通知
- [x] 建立 `tests/core/test_{activity_mission_challenge,final_restriction_rls,global_main_page_popups,jp_main_page_popups,lobby_and_bus_coords}.py` 核心回归套件

## 关联节点

- **上游依赖**：[[py-test-harness-ocr-catalog]]
- **解锁下游**：[[py-event-recap-story-merge]]
