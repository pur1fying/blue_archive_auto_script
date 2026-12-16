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
updated: 2026-12-16
tags:
  - baas-roadmap
  - p1
---

# 社区待合入修复 PR 审阅收口（#631/#642）与仓库/工作树卫生清理

## 当前上下文与卡点

- **已完成（国际服启动公告全 DPI 适配）**：`master` 提交 `2180fe8a9`（`fix(global,news): add multiscale home icon matching across Android DPIs`，`Ref #631` / `Ref #649`）通过实机（180 dpi）与 PR #649（~213 dpi）、`baas-tauri#185`（240 dpi）四方对照，定位国际服公告为随 Android DPI 缩放的 WebView；修正 `Global_zh-tw/x_y_range/main_page.py` 错位坐标至 `(38, 85, 70, 114)`，新增 `core.image.search_in_area_multiscale()` 复用三语现有 `home` 模板覆盖 150–330 dpi，统一 `core.picture.deal_with_pop_ups()` 走 `match_img_feature()` 并将关闭点击点同步至 `(1222, 42)`（`pytest tests/core` 44 passed、`tests/self_tests` 60 OK，三套真实 DPI 截图得分 0.955–1.000 全通过）；Steam 居中弹窗样式留待后续单独采集无损模板扩展。
- **已完成（PR #641 初始化失败上报吸收）**：在 [[py-baas-cpp-path-ocr-decouple]] 全路径去 `service/injection.py` 重构中已同步实现 OCR 初始化失败状态广播与 Android Overlay 双向兼容防护（`1961b17d2`，`tests/self_tests/test_startup_status.py` 3/3 通过），推送后可关闭 `#641`。
- **已完成（制造滑动识别崩溃、制造次数持久化与跨零点误重置修复）**：`master` 提交 `9f5d1a4c4`（`fix(create,core): stabilize material list swipe, persist craft counts, and fix midnight daily reset`），排查国服制造 Phase 3 日志与 MuMu (`nemu`) 实机定位三处根因：(1) `core/device/control/nemu.py` 启用 `duration` 计时后 `duration=0.05` 在 Windows 15.6ms 时钟粒度下被压进 47ms/3 tick 导致 `dy=0`，且 `module/create.py` `swipe_item_list_get_y_diff()` 搜索下界硬编码 `482 < y2 (503)` 且未校验 `position is False` 引发 `TypeError: 'bool' object is not subscriptable`，已为 `NemuControl.swipe` 加 `0.1s` 下限保护、将制造列表滑动调为 `duration=0.5`、扩展检索下界并补齐 `position is False` 与空行兜底；(2) `module/create.py` 修改深拷贝 `self.config.alreadyCreateTime` / `create_item_holding_quantity` 后仅调 `self.config_set.save()` 导致从未写盘，改为通过 `self.config_set.set(...)` 持久化；(3) `core/config/daily_refresh.py` `daily_config_refresh()` 跨午夜（`00:36 < 04:00`）误判换日清零 `alreadyCreateTime`，改为按 `timedelta(hours=daily_reset)` 偏移判日并补充 `tests/core/test_daily_refresh.py`（CN 实机 Phase 3 滑动识别与写盘通过、`pytest tests/core` 50/50、`tests/self_tests` 63/63、`ocr_catalog` 0 parse errors）。
- **待合入分支**：`pr/642`（`3fed1e2d6`, `wx40217`, 修复国服每日免费体力售罄后未结束问题，改 `module/collect_daily_free_power.py` 与 `service/plugins/hoard_sources.py`）。
- **仓库卫生**：过期 worktree `/Users/pur1fy/Desktop/github/copilot-worktrees/blue_archive_auto_script/pur1fying-literate-engine`（`f9cd9cc28`, ahead=0, 已是 `master` 祖先）可清理；`master` 工作区存留 2 个预存未提交删除（`develop_tools/test/test_secret_redaction.py` 与 `docs/assets/report/find_config.png`）待确认处置；另有历史 `pr/318..pr/548` 与 `test_android_ocr` 可归档清理。

## 子任务清单

- [ ] 复核并合入 `pr/642`（CN 免费体力礼包售罄防死循环 + `hoard_sources.py` 同步）
- [x] 完成国际服 Android 全 DPI `main_page_news` 多尺度 `home` 适配并提交 `master`（`2180fe8a9`，替代单一 DPI 的 `pr/631` 与 `pr/649`）
- [x] 修复制造模块滑动识别崩溃（`NemuControl.swipe` 最小步进下限 + `swipe_item_list_get_y_diff` 检索区间/兜底）及 `alreadyCreateTime` / 持仓持久化与跨零点误重置（`9f5d1a4c4`，CN 实机 + `tests/core` 50/50）
- [ ] 确认处置 `master` 上 2 个预存未提交文件删除，移除已合入的历史 worktree `pur1fying-literate-engine` 及废弃 `pr/*` 分支
- [ ] 复核并合入社区 PR #665（`sweep_normal_task` 空清单时按 `mainlinePriority` 重新生成；仅在 `solve()` 首轮尝试生成，恢复重试不重复消耗体力）
- [ ] 复核并合入社区 PR #666（商店 `buy()` 列表滑到底时用 `image.swipe_and_check_changed` 确认无变化再退出，修复无进展时的无限滑动）

## 关联节点

- **上游依赖**：[[py-5server-templates-audit]]
- **解锁下游**：无（终端/独立演进节点）
