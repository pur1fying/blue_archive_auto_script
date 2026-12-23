---
id: py-total-assault-cpp-runner
title: 总力战三模式重构、BAAS_Cpp 自动战斗 Runner 与 default_config 契约同步
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: master / total-assault-auto-fight
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: false
deps:
  - "[[py-workflows-api-events]]"
  - "[[py-5server-templates-audit]]"
  - "[[cpp-contract-a-check-cli]]"
updated: 2026-12-23
tags:
  - baas-roadmap
  - p0
---

# 总力战三模式重构、BAAS_Cpp 自动战斗 Runner 与 default_config 契约同步

## 当前上下文与卡点

- **已有进展（Python 原生自动总力战已合流本地 `master` 并 `pull origin/master` @ `5ada05c47`，待 push）**：`total-assault-auto-sweep`（`c45e91127`..`5b2f339a5`）已完整合入 `master`（`Ref #668`、`Ref Kiramei/baas-tauri#244`），并已向 `Kiramei/baas-tauri` 提交 GUI 适配 Issue [#244](https://github.com/Kiramei/baas-tauri/issues/244)（同步文档已提交至 `baas-tauri` `pur1fy_dev` @ `7c56ebd`）。
- **2026-12-19 ~ 2026-12-23 实机验收与重构收口（`D:\github\blue_archive_auto_script-total-assault-native`）**：
  - `25b596a09` + `3541dff3c`：修复 Global 实机布局、`_LOCALE_UI`、语言无关 `_has_unusable_banner()`、2 按钮全灭 `(772,659)`、Global `19:00 UTC` 日切与 60 天防误读上限，并补齐 54+5 张三语无损实截模板（`264/264 PASS`、EN 冒烟 `7/7`、KO 1 票实打通关与三语扫荡/`+`/领奖/不可用编队实机通过）。
  - `ba468be74`（Ref #668）：完成国际服完整 6 票推进 E2E（`6/6 → 0/6`，`567.18s`，`HARD→VERYHARD→HARDCORE` 连胜 → `EXTREME` 4 队接力战败放弃 → 保留奖励 → `HARDCORE x2` 扫荡 → 累计奖励领取），补齐三语 `inadequate-ticket`（`1.0000`）、校验 CN & 重裁 EN `use-ticket-notice-insurance`（`1.0000`）并移除废弃 `strategy-info`（5 服共 121 张 PNG 全部尺寸对齐）。另完成 CN 累计点数领奖与双向页签切换实机验收（`5.42s`，幂等 `2.22s`），以及国际服休赛期三语核验 + 排名奖励实领 + 跨年调度至 `2027-01-12 15:00` 实机验收（`22.22s`，幂等 `17.07s`）。
  - `d60d5211c`：精简用户配置至 7 项（移除 `totalForceFightFormation` / `totalForceFightAutoFight` / `totalForceFightEnableSweep`，固定编队接力 `(1, 2, 3, 4)`，默认留票改为 `3`，同步重新生成 `generated_user_config.py`、更新 `README.md` / `docs/README_zh.md` 并同步 `baas-tauri/docs/content/docs/{zh,en}/features/combat.mdx`）。
  - `9d1dd1ca8`：已将 `master`（`3fafd8080`）合并进 `total-assault-auto-sweep`，解决 `core/Baas_thread.py`（移除旧 `total_assault_difficulty_names`）→ `core/main_page.py`（补入 `total_assault_total-assault-result`）与 `module/total_assault.py` 两处冲突。
  - `5b2f339a5`：抽取公共无状态跨赛季调度层 `core/season_schedule.py` + `position.has_template()` 并统一接入 `module/total_assault.py` 与 `module/final_restriction_rls.py`；复用 `picture.MAIN_PAGE_BUS_BUTTON` 与 `set_acc_and_auto`；升级全流程日志为 `Logger.section(48)` + `Logger.kv(20)` 对齐与可读时长；落地 4 项性能优化（跳过不可用编队留在编队页直切、查票 2 帧一致早停、最后一天合并单次进信息页领累计+读排名窗、滑动探测补 `flag_run` 与 `swipe_and_check_changed` 触底早停）；新增 `tests/core/test_season_schedule.py`（`pytest tests/core` **83 passed, 7 skipped**、`ocr_catalog` 743 文件 0 错误）。
- **PR #668 处置结论**：PR #668（`e3c5922a7`）仍基于旧禁用态实现，不直接合入；已验证采纳的布局与模板改进均已覆盖并由 `ba468be74` 显式关联 `Ref #668`。
- **剩余缺口**：尚缺 `cpp_workflow` 开关与按难度轴绑定配置（需对齐 `baas-tauri` `TacticalConfig.tsx` 并重新运行 `develop_tools/generate_dataclass_code.py`），以及 Python 端 `BAAS_APP` 自动战斗子进程 Runner（传入 `--event-stream --workflow-id --run-id --parent-pid` 并将 Contract A NDJSON 事件转发至 [[py-workflows-api-events]]）。

## 子任务清单

- [x] 在 `total-assault-auto-sweep` 分支重写 `module/total_assault.py` 并扩展/精简 `default_config.py` / `generated_user_config.py`（三模式 `manual_only`/`auto`/`manual_high`、7 项配置默认留 3 票、固定 1–4 队车轮战、三段跨赛季调度下沉 `core/season_schedule.py`、合并 `master` 并通过全流程与跨年实机验收，`c45e91127`..`5b2f339a5`）
- [ ] 补齐 `cpp_workflow` 开关与按难度轴绑定配置（对齐 `baas-tauri` `TacticalConfig.tsx`）并重新运行 `develop_tools/generate_dataclass_code.py` 同步 dataclass
- [ ] 实现 Python 端 `BAAS_APP` 自动战斗子进程 Runner（定位 `environment/baas_cpp/BAAS_APP` / Android `bin-android/<branch>`、解析 Contract A NDJSON 推送至 [[py-workflows-api-events]]），补齐单测与 5 服实机模拟战验收后合流 `master`

## 关联节点

- **上游依赖**：[[py-workflows-api-events]]、[[py-5server-templates-audit]]、[[cpp-contract-a-check-cli]]
- **解锁下游**：[[py-baas-cpp-path-ocr-decouple]]、[[raid-e2e-live]]
