---
id: py-cafe-pat-schedule
title: 咖啡厅摸头识别与两店刷新排期（PR #704 / #705 开放审阅）
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: review/cafe-704 / review/cafe-705
owner: 2003Tim
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P1
ready: true
deps: []
updated: 2026-12-31
tags:
  - baas-roadmap
  - p1
---

# 咖啡厅摸头识别与两店刷新排期（PR #704 / #705 开放审阅）

## 当前上下文与卡点

- **PR #704（Ref #702）**：Fork 分支 `fix/cafe-pat-feedback`，公开提交 `1dcf483`（基于 `master` `1d51751`）。按待摸头黄标定位学生，点击前重定位、表情/升级反馈确认与关窗连续两帧校验；CN 实测，新增 `src/images/CN/cafe/` 5 张模板。
- **PR #705（Ref #703，Draft，依赖 #704）**：Fork 分支 `fix/cafe-schedule`，公开提交 `1323e8e`。按 04:00/16:00（UTC 20:00/08:00）刷新重排两店，跨批重启一次，联动邀请开关迁移与 `systole` 合并写回。
- **本地规范整改（未推送）**：`review/cafe-704` 增量提交 `e80201c`（清除本次新增 `time.sleep`、CN 模板仅限 CN 实测服、其他服缺资源回退旧礼物路径）、`36c4b7d`（旧礼物路径恢复 ≥2s 最小轮间等待，截图节流有界循环，无裸 sleep）；`review/cafe-705` 带入相同修正 `1fda3e6` / `445faa2` 并清除调度两处 sleep `cd6aa9b`。两条 review 分支均为本地提交，未 push、未改远端 Issue/PR。
- **验证边界**：仅 CN 实机验证；JP / Global 未实测，缺模板时安全降级到旧路径，不复制跨服模板。隔离环境 `tests/core` 704 为 111 passed / 10 skipped，705 为 109 passed / 2 failed（既有权威推送快照断言）；`tests/self_tests` 两条分支均为既有 1 failure / 1 error；`tests.tasks.ocr_catalog` 0 parse errors；摸头回放 5/5；调度 103 项适配回放默认时钟 `98 passed / 5 failed`（4 项为已删除 sleep 的旧断言，1 项为既有 UTC 时段敏感用例），固定安全时钟单独复跑 UTC 用例通过后为 `99 passed / 4 failed`。

## 子任务清单

- [x] PR #704：待摸头黄标检测、点击前重定位、表情/升级反馈确认与关窗两帧校验（CN 实测，`1dcf483`）
- [x] PR #705：按刷新时间重排两店、跨批重启、邀请券开关迁移与并发写回（Draft，依赖 #704，`1323e8e`）
- [x] 规范整改：清除新增 `time.sleep`（截图节流/特征等待/有界循环），保留升级过渡禁滑、关窗两帧、停止响应、点击归属与重试上限；旧礼物路径恢复 ≥2s 最小轮间等待（`e80201c` / `1fda3e6` / `cd6aa9b` / `36c4b7d` / `445faa2`）
- [x] CN 模板隔离与缺资源回退旧路径；隔离副本完成 `tests/core`、`tests/self_tests`、OCR 清单、摸头 5 组与调度 103 项回放并记录既有失败
- [ ] 审阅合入 #704 / #705，补 JP / Global 实机验证与邀请券/调度长周期观察

## 关联节点

- **上游依赖**：无（独立演进节点）
- **解锁下游**：无
