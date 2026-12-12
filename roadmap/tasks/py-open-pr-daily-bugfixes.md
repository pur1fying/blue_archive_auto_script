---
id: py-open-pr-daily-bugfixes
title: "社区待合入修复 PR 审阅收口（#631/#642）与仓库/工作树卫生清理"
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: master / pr/642
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P1
ready: false
deps:
  - "[[py-5server-templates-audit]]"
updated: 2026-12-12
tags:
  - baas-roadmap
  - p1
---

# 社区待合入修复 PR 审阅收口（#631/#642）与仓库/工作树卫生清理

## 当前上下文与卡点

- **已完成（国际服启动公告全 DPI 适配）**：`master` 提交 `2180fe8a9`（`fix(global,news): add multiscale home icon matching across Android DPIs`，`Ref #631` / `Ref #649`）通过实机（180 dpi）与 PR #649（~213 dpi）、`baas-tauri#185`（240 dpi）四方对照，定位国际服公告为随 Android DPI 缩放的 WebView；修正 `Global_zh-tw/x_y_range/main_page.py` 错位坐标至 `(38, 85, 70, 114)`，新增 `core.image.search_in_area_multiscale()` 复用三语现有 `home` 模板覆盖 150–330 dpi，统一 `core.picture.deal_with_pop_ups()` 走 `match_img_feature()` 并将关闭点击点同步至 `(1222, 42)`（`pytest tests/core` 44 passed、`tests/self_tests` 60 OK，三套真实 DPI 截图得分 0.955–1.000 全通过）；Steam 居中弹窗样式留待后续单独采集无损模板扩展。
- **已完成（PR #641 初始化失败上报吸收）**：在 [[py-baas-cpp-path-ocr-decouple]] 全路径去 `service/injection.py` 重构中已同步实现 OCR 初始化失败状态广播与 Android Overlay 双向兼容防护（`1961b17d2`，`tests/self_tests/test_startup_status.py` 3/3 通过），推送后可关闭 `#641`。
- **待合入分支**：`pr/642`（`3fed1e2d6`, `wx40217`, 修复国服每日免费体力售罄后未结束问题，改 `module/collect_daily_free_power.py` 与 `service/plugins/hoard_sources.py`）。
- **仓库卫生**：过期 worktree `/Users/pur1fy/Desktop/github/copilot-worktrees/blue_archive_auto_script/pur1fying-literate-engine`（`f9cd9cc28`, ahead=0, 已是 `master` 祖先）可清理；`master` 工作区存留 2 个预存未提交删除（`develop_tools/test/test_secret_redaction.py` 与 `docs/assets/report/find_config.png`）待确认处置；另有历史 `pr/318..pr/548` 与 `test_android_ocr` 可归档清理。

## 子任务清单

- [ ] 复核并合入 `pr/642`（CN 免费体力礼包售罄防死循环 + `hoard_sources.py` 同步）
- [x] 完成国际服 Android 全 DPI `main_page_news` 多尺度 `home` 适配并提交 `master`（`2180fe8a9`，替代单一 DPI 的 `pr/631` 与 `pr/649`）
- [ ] 确认处置 `master` 上 2 个预存未提交文件删除，移除已合入的历史 worktree `pur1fying-literate-engine` 及废弃 `pr/*` 分支

## 关联节点

- **上游依赖**：[[py-5server-templates-audit]]
- **解锁下游**：无（终端/独立演进节点）
