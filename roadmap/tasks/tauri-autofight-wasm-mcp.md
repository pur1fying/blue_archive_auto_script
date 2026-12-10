---
id: tauri-autofight-wasm-mcp
title: Contract C WASM 轴编排与单写者 MCP 租约联动
lane: BAAS Raid 前端
repo: baas-tauri
branch: origin/pur1fy_dev
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: blocked
priority: P1
ready: false
deps:
  - "[[tauri-autofight-workbench]]"
  - "[[cpp-authoring-wasm-mcp]]"
  - "[[cpp-single-binary-slim-ort]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p1
---

# Contract C WASM 轴编排与单写者 MCP 租约联动

## 当前上下文与卡点

- **代码现状**：已在 `baas-tauri` `origin/pur1fy_dev` @ `11341a3`（21 files +5805/-79）实现 `src/features/auto-fight/wasm/{autoFightWasm.worker.ts,wasmClient.ts,wasmTypes.ts}`、`src/store/useAutoFightAuthoringStore.ts`（Undo/Redo、HTTP 409 `expected_revision` 冲突对比、前端本地 `writerLease: "ui" | "mcp"`）与 `tests/autofight/wasmAuthoring.test.ts`。
- **阻塞证据**：`public/wasms/` 目前仅有 `avc.wasm`，**缺失 `baas_afw.wasm`/`baas_afw.js`**，运行时自动降级为 `unavailable`；需待 `BAAS_Cpp` `pur1fy_dev` 合入 `main` 并打 `v*` tag 发布 `baas-afw-wasm.tar.gz` 后方可解除阻塞。

## 子任务清单

- [x] 实现 Web Worker WASM 加载器（`wasms/baas_afw.wasm`）、typed domain operations RPC、上下文 Schema 提取与单测（`11341a3`）
- [x] 实现前端单写者 UI/MCP 租约切换、脏草稿拦截、Undo/Redo 与 409 磁盘冲突 Diff 视图（`11341a3`）
- [ ] 接入 `BAAS_Cpp` 产出的 `baas_afw.wasm` / `baas_afw.js` 构建产物与契约版本校验（`baas_cpp_commit`）
- [ ] 对接 `BAAS_Cpp --mcp` 真实外部写入事件监听/热重载与实机编排验证

## 关联节点

- **上游依赖**：[[tauri-autofight-workbench]]、[[cpp-authoring-wasm-mcp]]、[[cpp-single-binary-slim-ort]]
- **解锁下游**：[[tauri-autofight-hub-market]]
