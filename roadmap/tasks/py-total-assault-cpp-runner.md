---
id: py-total-assault-cpp-runner
title: 总力战三模式重构、BAAS_Cpp 自动战斗 Runner 与 default_config 契约同步
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: total-assault-auto-sweep / total-assault-auto-fight
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: false
deps:
  - "[[py-workflows-api-events]]"
  - "[[py-5server-templates-audit]]"
  - "[[cpp-contract-a-check-cli]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p0
---

# 总力战三模式重构、BAAS_Cpp 自动战斗 Runner 与 default_config 契约同步

## 当前上下文与卡点

- **已有进展（Windows `total-assault-auto-sweep` worktree @ `448709955`）**：`c45e91127`..`448709955` 已重写 `module/total_assault.py` 并扩展 `core/config/default_config.py` / `generated_user_config.py`，支持 `manual_only`/`auto`/`manual_high` 三模式、留票与送票兼容、三段跨赛季调度、未完成续打/放弃、JP/Global 实票弹窗处理与零消耗模拟战开关；`master` 上目前仍为旧禁用态，尚未合流。
- **剩余缺口**：尚缺 `cpp_workflow` 开关与按难度轴绑定配置（需对齐 `baas-tauri` `TacticalConfig.tsx` 并重新运行 `develop_tools/generate_dataclass_code.py`），以及 Python 端 `BAAS_APP` 自动战斗子进程 Runner（传入 `--event-stream --workflow-id --run-id --parent-pid` 并将 Contract A NDJSON 事件转发至 [[py-workflows-api-events]]）。

## 子任务清单

- [x] 在 `total-assault-auto-sweep` 分支重写 `module/total_assault.py` 并扩展 `default_config.py` / `generated_user_config.py`（三模式 `manual_only`/`auto`/`manual_high`、留票/送票兼容、三段跨赛季调度、模拟战与 JP/Global 实票弹窗，`c45e91127`..`448709955`）
- [ ] 补齐 `cpp_workflow` 开关与按难度轴绑定配置（对齐 `baas-tauri` `TacticalConfig.tsx`）并重新运行 `develop_tools/generate_dataclass_code.py` 同步 dataclass
- [ ] 实现 Python 端 `BAAS_APP` 自动战斗子进程 Runner（定位 `environment/baas_cpp/BAAS_APP` / Android `bin-android/<branch>`、解析 Contract A NDJSON 推送至 [[py-workflows-api-events]]），补齐单测与 5 服实机模拟战验收后合流 `master`

## 关联节点

- **上游依赖**：[[py-workflows-api-events]]、[[py-5server-templates-audit]]、[[cpp-contract-a-check-cli]]
- **解锁下游**：[[py-baas-cpp-path-ocr-decouple]]、[[raid-e2e-live]]
