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
updated: 2026-12-24
tags:
  - baas-roadmap
  - p0
---

# 制约解除决战 5 服稳定化、主线/常规关卡推进与多服弹窗适配

## 当前上下文与卡点

- [#629](https://github.com/pur1fying/blue_archive_auto_script/issues/629) 在国服日程「春叶原」后追加「狂猎综合艺术地区」，补齐第 12 行默认等级，保留原有地点编号和执行次数。离线验证官服、B 服均显示 12 行，旧配置可保存并重载新地点的次数和等级。MuMu B 服实测狂猎未解锁时，春叶原翻页回到沙勒业务区，脚本跳过狂猎后仍能进入沙勒生活区。未消耗日程券。
- [后端 #688](https://github.com/pur1fying/blue_archive_auto_script/pull/688) 与[客户端 #248](https://github.com/Kiramei/baas-tauri/pull/248) 按配置档保存日程区域清单。区域变化时保留原计划，确认前跳过该档日程和购票。Edge 联调验证旧档中 11 个区域的次数与等级按名称保留，狂猎默认 0 次，稍后处理不写盘，确认后再次启动无需重复确认。
- [PR #663](https://github.com/pur1fying/blue_archive_auto_script/pull/663) 新增国服「有即将结束的活动。」通知首句模板（避开动态活动图标，Ref #529/#591）；返回大厅与任务一次性弹窗流程均点击右上角关闭按钮 `(925, 119)`，已通过 ADB 实截 3 帧及 Issue #591 原图多分辨率（1440p/1080p/900p/720p）回放验证。
- [PR #673](https://github.com/pur1fying/blue_archive_auto_script/pull/673) 在任务模块内共用详情关闭坐标。国服 Android 原生截图中，活动奖励标题的闪光会短暂遮住取色点。仅在该路径使用完整标题模板补判。[客户端 #227](https://github.com/Kiramei/baas-tauri/pull/227) 已移除对应注入。MuMu 实测可从 29 区进入 27-5 详情，六个日程区域未复现九格全未知，未调整通用颜色范围或日程判定。
- Issue #685：国服挂机后出现的「通知 / 认证信息已超时。将返回标题画面。」覆盖任意页面，旧逻辑没有该弹窗的模板或处理，`co_detect()` 只能试探点击至 600s 超时，重试耗尽后调度停摆（实机现场：04:12 后 `event.json` 多个任务保持逾期，模拟器仍停在弹窗）。新增 ADB 实截正文模板 `auth-timeout-notice.png`（`198×64`，区域 `(532, 302, 730, 366)`，2.0x/1.5x/1.25x/0.75x/0.667x 回放相似度 0.83–1.00）：任务级 `co_detect()` 命中后点击确认 `(640, 504)` 并抛 `FunctionCallTimeout` 交给 `solve()` 重启重试；`to_main_page()` 传 `recover_on_auth_timeout=False`，通过 `SERVER_MAIN_PAGE_IMG_REACTIONS['CN']` 原地确认后继续回大厅。

- **代码现状**：`blue_archive_auto_script` `master` @ `26263cc13`（`5c6c9f974`、`f4897c07c`、`03defb2ff` 制约解除决战多服与已通关卡片/原生语言 OCR 修复 + 937 行 `tests/core/test_final_restriction_rls.py`；`bb992be97` 国服主线 Vol.6 Ep9；`ab5881758` 国服普通/困难 `max_region=29`；`b2c44da13` 活动挑战/星级汇总表；`ea4c17126`/`9108c5abe`/`2b3f6c1c0`/`49d77b223` 日/国际服弹窗与大厅坐标更新）。

## 子任务清单

- [x] 稳定化 5 服制约解除决战（`module/final_restriction_rls.py`）编队检测、战斗倍速/自动与跨赛季调度并补齐 937 行单测（`f4897c07c`, `03defb2ff`）
- [x] 完成国服主线 Ep9、常规图 Area 29、活动挑战与三星完成度汇总、日/国际服新版大厅与一次性弹窗适配（`b2c44da13`..`ab5881758`）
- [x] 建立 `tests/core/test_{activity_mission_challenge,final_restriction_rls,global_main_page_popups,jp_main_page_popups,lobby_and_bus_coords}.py` 核心回归套件
- [x] 在任务模块内共用切换难度时的详情关闭坐标，补判国服 Android 活动奖励标题被闪光遮挡的画面
- [x] 在国服返回大厅和任务启动时识别并关闭即将结束的活动通知（PR #663，Ref #529/#591）
- [x] 识别国服挂机后的「认证信息已超时，将返回标题画面。」通知：任务级 `co_detect()` 确认后交由 `solve()` 重启重试，`to_main_page()` 原地确认并继续回大厅（Issue #685）
- [x] 在国服日程预设中补充「狂猎综合艺术地区」及默认等级，跳过未解锁的地点（Ref #629）
- [x] 日程区域变更时保留旧设置并提示核对，确认后再启用新计划（#688、Kiramei/baas-tauri#248）

## 关联节点

- **上游依赖**：[[py-test-harness-ocr-catalog]]
- **解锁下游**：[[py-event-recap-story-merge]]
