---
id: cpp-authoring-wasm-mcp
title: Pure/Native 轴编写核心、Contract C WASM ABI 与 --mcp 服务端
lane: cpp自动战斗
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: true
deps:
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p0
---

# Pure/Native 轴编写核心、Contract C WASM ABI 与 --mcp 服务端

## 当前上下文与卡点

- **代码现状**：已在 `BAAS_Cpp` `pur1fy_dev`（`e8fae02`, `702aa40`, `d4d7912`）落地 `apps/BAAS/cmake/AutoFightAuthoring.cmake`、`apps/BAAS/wasm/baas_afw_wasm.{h,cpp}`、`apps/BAAS/src/module/auto_fight/mcp/McpServer.cpp`（16 个 MCP 工具，`stdio` + 仅回环 `http` `/mcp` & `/healthz`）、`.github/workflows/baas_wasm.yaml` 及 `tests/auto_fight_workflow/{native/WorkflowAuthoringTest.cpp,native/mcp_server_cli_test.py,wasm/verify_bundle.mjs}`。
- **当前卡点**：`pur1fy_dev` 尚未合入 `main` 且尚未打 `v*` tag 发布 `baas-afw-wasm.tar.gz`，导致 `baas-tauri` `public/wasms/` 缺失 `baas_afw.wasm`/`baas_afw.js`（直接阻塞 [[tauri-autofight-wasm-mcp]]）；此外 `BAAS_Cpp/AGENTS.md` §5 与 `README.md` 仍滞后于代码现状。

## 子任务清单

- [x] 实现 `BAAS::AutoFightAuthoringPure`（`SchemaService`/`RuleCatalog`/`EditableWorkflow`/`BatchExecutor`/`AuthoringService` 8 个 RPC 操作）与 `AutoFightAuthoringNative`（`PathPolicy`/`DraftStore`/`RecoveryStore`/`FileCommitter`）（`e8fae02`）
- [x] 实现 Contract C Emscripten WASM 模块（`baas_afw_invoke`/`baas_afw_free` + `contract-manifest.json`）与 CI 离线校验（`e8fae02`, `702aa40`, `d4d7912`）
- [x] 实现 `BAAS_APP --mcp` 排他模式（`stdio` 与仅回环 `Streamable HTTP` `/mcp` + `/healthz`，16 个工具）与 CLI 测试（`e8fae02`）
- [ ] 同步更新 `BAAS_Cpp/AGENTS.md` §5 与 `README.md`（清理过期的未修复 bug 与 authoring 排除描述）
- [ ] 合入 `main` 并打 `v*` tag 发布 `baas-afw-wasm.tar.gz` 供 `baas-tauri` (BAAS Raid) 锁定消费

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **解锁下游**：[[cpp-single-binary-slim-ort]]、[[cpp-cgo-static-validator-abi]]、[[tauri-autofight-wasm-mcp]]、[[go-baas-runtime-orchestration]]
