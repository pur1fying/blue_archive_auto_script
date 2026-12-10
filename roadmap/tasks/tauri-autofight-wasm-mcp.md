---
id: tauri-autofight-wasm-mcp
title: Contract C WASM 轴编排与单写者 MCP 租约联动
lane: BAAS Raid 前端
repo: baas-tauri
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: in_progress
priority: P1
ready: false
deps:
  - "[[tauri-autofight-workbench]]"
  - "[[cpp-authoring-wasm-mcp]]"
  - "[[cpp-single-binary-slim-ort]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p1
---

# Contract C WASM 轴编排与单写者 MCP 租约联动

## 当前上下文与卡点

- **阻塞解除与进展（Windows `pur1fy_dev` @ `495e5ef`、`79b66cb`，2026-12-06）**：已集成并校验 `BAAS_Cpp` 产出的 `src/features/auto-fight/wasm/generated/{baas_afw.wasm,baas_afw.mjs,baas_afw.d.mts,contract-manifest.json}`（`protocol_version: 1`、`baas_cpp_commit: d4d7912f`、`resource_identity: aa6b746c`），并在 `AutoFightPage.tsx`、`autoFightWasm.worker.ts`、`wasmClient.ts` 接入真实 C++ WASM 模块校验，不再处于 `unavailable` 阻塞态。
- **剩余收尾**：待 `BAAS_Cpp` 合入 `main` 并打正式 `v*` tag 后刷新锁定 WASM 产物，并对接 `BAAS_Cpp --mcp` 真实外部写入事件监听/热重载与实机编排验证。

## 子任务清单

- [x] 实现 Web Worker WASM 加载器、typed domain operations RPC、上下文 Schema 提取与单测（`11341a3`）
- [x] 实现前端单写者 UI/MCP 租约切换、脏草稿拦截、Undo/Redo 与冲突 Diff 视图（`11341a3`）
- [x] 接入 `BAAS_Cpp` 产出的 `baas_afw.wasm` / `baas_afw.mjs` 与 `contract-manifest.json`（`baas_cpp_commit: d4d7912f`）并在工作台启用实时 C++ WASM 校验（`495e5ef`、`79b66cb`）
- [ ] 随 `BAAS_Cpp` 正式 `v*` 发版更新锁定产物，并对接 `BAAS_Cpp --mcp` 真实外部写入事件监听/热重载与实机编排验证

## 关联节点

- **上游依赖**：[[tauri-autofight-workbench]]、[[cpp-authoring-wasm-mcp]]、[[cpp-single-binary-slim-ort]]
- **解锁下游**：[[tauri-autofight-hub-market]]
