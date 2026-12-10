---
id: py-total-assault-cpp-runner
title: 总力战三模式重构、BAAS_Cpp 自动战斗 Runner 与 default_config 契约同步
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: master（待建特性分支）
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: todo
priority: P0
ready: false
deps:
  - "[[py-workflows-api-events]]"
  - "[[py-5server-templates-audit]]"
  - "[[cpp-contract-a-check-cli]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p0
---

# 总力战三模式重构、BAAS_Cpp 自动战斗 Runner 与 default_config 契约同步

## 当前上下文与卡点

- **P0 核心缺口**：`module/total_assault.py` L9–11 仍硬编码 `self.logger.info("Total Assault is Disabled"); return True`；`core/config/default_config.py` 仅有旧单一字段 `totalForceFightDifficulty`，缺失 `manual_only`/`auto`/`manual_high` 三模式、`cpp_workflow` 开关与按难度轴绑定配置。
- **运行器缺口**：全仓尚无 `BAAS_APP` 自动战斗子进程 Runner 及 `BAAS_TA_PRACTICE_ONLY=1` 零消耗模拟战开关实现（目前仅在 `AGENTS.md` §7 约定）。
- **跨仓对齐**：需与 `baas-tauri` `TacticalConfig.tsx`（`origin/pur1fy_dev` `f23a43c`）及 `BAAS_Cpp` Contract A CLI 参数（`--event-stream --workflow-id --run-id --parent-pid`）严格一致，并运行 `develop_tools/generate_dataclass_code.py`。

## 子任务清单

- [ ] 扩展 `core/config/default_config.py` 总力战三模式（`manual_only`/`auto`/`manual_high`）、`cpp_workflow`、按难度轴绑定与跨赛季调度配置，并运行 `develop_tools/generate_dataclass_code.py` 同步 dataclass（对齐 `baas-tauri` `TacticalConfig.tsx`）
- [ ] 实现 Python 端 `BAAS_Cpp` 自动战斗子进程 Runner：定位桌面 `environment/baas_cpp/BAAS_APP`（Android `bin-android/<branch>`），传入 `--event-stream --workflow-id --run-id --parent-pid`，解析 Contract A NDJSON 事件流并推送至 [[py-workflows-api-events]]
- [ ] 重写并重新启用 `module/total_assault.py`（支持 5 服、未完成战斗续打/放弃、模拟战零消耗开关 `BAAS_TA_PRACTICE_ONLY=1`、扫荡与赛季/累分领奖），补齐 `tests/core/` 单元测试与实机模拟战验收

## 关联节点

- **上游依赖**：[[py-workflows-api-events]]、[[py-5server-templates-audit]]、[[cpp-contract-a-check-cli]]
- **解锁下游**：[[py-baas-cpp-path-ocr-decouple]]、[[raid-e2e-live]]
