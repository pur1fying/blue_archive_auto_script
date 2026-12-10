---
id: tauri-autofight-workbench
title: AutoFight 状态图工作台、Contract A 实时覆盖与总力战轴绑定
lane: BAAS Raid 前端
repo: baas-tauri
branch: origin/pur1fy_dev
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: false
deps:
  - "[[tauri-client-core-v013]]"
  - "[[py-workflows-api-events]]"
  - "[[cpp-contract-a-check-cli]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p0
---

# AutoFight 状态图工作台、Contract A 实时覆盖与总力战轴绑定

## 当前上下文与卡点

- **代码现状**：已在 `baas-tauri` `origin/pur1fy_dev` @ `0be9e7c`（核心提交 `f23a43c`，46 files +6822/-42）落地 `src/pages/AutoFightPage.tsx`、`src/features/auto-fight/{graph,details,diagnostics,model,api/localWorkflows.ts}`、`src/store/{useAutoFightRuntimeStore,useAutoFightWorkbenchStore,WebsocketStore}.ts`、`src/features/TacticalConfig.tsx`、`tests/autofight/*` 与 `vitest.config.ts`。
- **分支漂移与卡点**：`origin/pur1fy_dev` 落后 `upstream/dev`（`246f802`）10 个提交（缺 #173–#188），且未包含 `origin/feat/autofight-updater-and-runner`；另 `package.json` 的 `i18n:check` 在 `origin/pur1fy_dev` 被改为 `node` 需校验 CI 兼容；后端 `/api/v1/workflows/local` 与 `auto_fight_event` 尚待 [[py-workflows-api-events]] 落地。
- **迁移参考**：历史独立原型见 [[webui-autofight-migration-ref]]（已冻结）。

## 子任务清单

- [x] 基于 `@xyflow/react` + `@dagrejs/dagre` 实现只读状态图、三类出口端口、DetailDock 与 DiagnosticsPanel（`f23a43c`）
- [x] 接入 `WebsocketStore` `auto_fight_event` 与 `useAutoFightRuntimeStore` 实现 Contract A 实时节点/边高亮（`f23a43c`）
- [x] 扩展 `TacticalConfig.tsx` 支持总力战三模式（`manual_only`/`auto`/`manual_high`）、`cpp_workflow` 切换与按难度轴绑定 + 7 语种 i18n（`f23a43c`）
- [x] 建立 5 套 Vitest 单元测试（`tests/autofight/*.test.ts`）
- [ ] 同步 `upstream/dev` 最新提交（#173–#188），校验 `package.json` 脚本（`i18n:check`）与 CI 兼容后合流
- [ ] 与 Python 后端 `/api/v1/workflows/local`、`auto_fight_event` 推送及总力战 `default_config` 字段端到端联调

## 关联节点

- **上游依赖**：[[tauri-client-core-v013]]、[[py-workflows-api-events]]、[[cpp-contract-a-check-cli]]
- **解锁下游**：[[raid-e2e-live]]、[[tauri-autofight-wasm-mcp]]、[[tauri-raid-workspace-cpp-ui]]、[[baas-wiki-autofight-updater-docs]]
- **边界/迁移参考（非阻塞依赖）**：[[webui-autofight-migration-ref]]
