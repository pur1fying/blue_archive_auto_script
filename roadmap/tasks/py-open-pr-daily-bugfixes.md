---
id: py-open-pr-daily-bugfixes
title: "社区待合入修复 PR 审阅收口（#631/#642）与仓库/工作树卫生清理"
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: master / pr/631 / pr/642
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P1
ready: false
deps:
  - "[[py-5server-templates-audit]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p1
---

# 社区待合入修复 PR 审阅收口（#631/#642）与仓库/工作树卫生清理

## 当前上下文与卡点

- **待合入分支**：`pr/631`（`2e920dbe1`, `1145140777`, 修复国际服主页 `news` 弹窗坐标 `(1216, 44)` 与 `Global_zh-tw/main_page/news.png`，尚缺 `en-us`/`ko-kr` 三语同步）；`pr/642`（`3fed1e2d6`, `wx40217`, 修复国服每日免费体力售罄后未结束问题，改 `module/collect_daily_free_power.py` 与 `service/plugins/hoard_sources.py`）。
- **仓库卫生**：过期 worktree `/Users/pur1fy/Desktop/github/copilot-worktrees/blue_archive_auto_script/pur1fying-literate-engine`（`f9cd9cc28`, ahead=0, 已是 `master` 祖先）可清理；`master` 工作区存留 2 个预存未提交删除（`develop_tools/test/test_secret_redaction.py` 与 `docs/assets/report/find_config.png`）待确认处置；另有历史 `pr/318..pr/548` 与 `test_android_ocr` 可归档清理。

## 子任务清单

- [ ] 复核并合入 `pr/642`（CN 免费体力礼包售罄防死循环 + `hoard_sources.py` 同步）
- [ ] 基于 `pr/631` 补齐 `Global_en-us`/`Global_ko-kr` `main_page/news.png` 后合入 `master`
- [ ] 确认处置 `master` 上 2 个预存未提交文件删除，移除已合入的历史 worktree `pur1fying-literate-engine` 及废弃 `pr/*` 分支

## 关联节点

- **上游依赖**：[[py-5server-templates-audit]]
- **解锁下游**：无（终端/独立演进节点）
