---
id: cpp-arch-workflow-core
title: 四层 CMake 架构重构、纯净 Workflow Core 与运行时竞态/语义修复
lane: cpp自动战斗
repo: BAAS_Cpp
branch: main
owner: pur1fy
phase: STAGE 1 · 底层核心
status: done
priority: P0
ready: false
deps: []
updated: 2026-12-11
tags:
  - baas-roadmap
  - p0
---

# 四层 CMake 架构重构、纯净 Workflow Core 与运行时竞态/语义修复

## 当前上下文与卡点

- **代码现状**：`BAAS_Cpp` `main` @ `3e85e38`（2026-12-05，合入 `0d67d34`、`0d7bed3`、`a08d6f7`、`7896cb0`、`6836814` 与 `refactor/cpp-stage4-autofight-racefree-and-bugfixes`），Workflow Core 基线 `d4b9e46`..`e393081`。
- **核心产物**：四层单向 CMake 目标 `BAAS::AutoFightWorkflowCore`、`BAASInfraTargets.cmake`、`BAASInferenceTargets.cmake`、`BAASAutomationTargets.cmake`；回归套件覆盖 `tests/infra`、`tests/feature`、`tests/procedure`、`tests/stage3`、`tests/auto_fight_workflow/native/` 及冻结基准 `base_oracle`/`condition_base_oracle`/`workflow_base_oracle`。
- **事实核验（纠偏旧文档）**：可执行代码（`apps/BAAS/src/module/auto_fight/auto_fight.cpp` L855–875）已证明 `BattleTime/time_format`、`BattleTimeCondition` 与 `action_fail_transition` 均在 `main` (`6836814` → `3e85e38`) 修复完成，旧 `BAAS_Cpp/AGENTS.md` §5 相关描述已过时。

## 子任务清单

- [x] 纯净 C++20 `AutoFightWorkflowCore` 单模型解析、图校验与构建期嵌入资源生成（`d4b9e46`..`e393081`）
- [x] 四层单向 CMake DAG、Execution Context 无状态算子与去除 `BAAS.h` `friend class`（`0d67d34`, `0d7bed3`）
- [x] 统一 `OrtSessionRunner`、线程安全 OCR、`shared_mutex` 资源管理与 RAII Device（`a08d6f7`, `e62a8fb`）
- [x] `BattleCatalog`/`BattleSnapshot`/`UpdaterRoundRequest` 拆分与无竞态 `CompletedUpdate` 队列（`7896cb0`）
- [x] 修复 `BattleTime/time_format`、`BattleTimeCondition` 与 `action_fail_transition` 接线（`6836814`）

## 关联节点

- **上游依赖**：无（根节点）
- **解锁下游**：[[cpp-contract-a-check-cli]]、[[cpp-authoring-wasm-mcp]]、[[cpp-ocr-server-frozen-boundary]]、[[cpp-battle-recorder-tools]]、[[cpp-foundation-stage1-4-refactor]]、[[cpp-simd-hotpath-production]]、[[py-workflows-api-events]]、[[ai-yolo-train-rect-input]]、[[ai-ocr-upgrade-fast-path]]、[[ai-ort-inference-runtime-opt]]
