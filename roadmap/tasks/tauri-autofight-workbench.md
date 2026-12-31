---
id: tauri-autofight-workbench
title: AutoFight 状态图工作台、Contract A 实时覆盖与总力战轴绑定
lane: BAAS Raid 前端
repo: baas-tauri
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: false
deps:
  - "[[tauri-client-core-v013]]"
  - "[[py-workflows-api-events]]"
  - "[[cpp-contract-a-check-cli]]"
updated: 2026-12-27
tags:
  - baas-roadmap
  - p0
---

# AutoFight 状态图工作台、Contract A 实时覆盖与总力战轴绑定

## 当前上下文与卡点

- **2026-12-27 标注器提案框分色与悬停聚焦隔离提交 `pur1fy_dev`（`04eb51e4`，待推送）**：在 `b42dfa65`（切帧零闪烁 8 段真实 MCAP 录屏闪帧 `184→0`、4 点/2 点草稿与帧级无缝 Undo/Redo、左键拖空白与只读平移 `0.0 px`）基础上，新增 14 色 CIE Lab 高分离提案框类别调色板与 `hoveredGhostKeyRef` 纯 ref 驱动的悬停/选中聚焦隔离（焦点框置顶高亮 + 白色外框、其余框与标签淡化至 `0.30`、移出画布像素级恢复）；通过 `tsc --noEmit`、`i18n:check`（1,801×7）、`eslint`、`vitest` **10/10 文件 57/57**、`annotation_real_e2e.py --phase pan`（`shift_error_px: 0.0`）及 `#11 normal_ch_m3 f=0` Playwright 真实界面截图独立核验（`REVIEW-G0-ANNOTATOR-8ff53e79-7477bb0` PASS）。
- **2026-12-27 战斗数据标注工作台提交 `pur1fy_dev`（`b42dfa65`，待推送）**：已将 `src/features/auto-fight/annotation/`、`useAutoFightAnnotationStore.ts`、`WorkspaceSwitcher`/`AutoFightPage` 入口、7 语种 i18n（1,801 keys）及 4 套单元测试 + 浏览器 E2E 驱动提交为 `b42dfa65`（`i18n:check`、`tsc --noEmit`、`vitest run tests/autofight` 8 文件 36/36 全绿）；此前 2026-12-26 已完成双目标校准清单与单帧提案两项确认验收。

- **代码现状（Windows `pur1fy_dev` @ `4ff82ed`，领先 `origin/pur1fy_dev` 4 commits）**：在 `f23a43c` 状态图/运行时高亮/总力战三模式配置基础上，`4ff82ed`（2026-12-06）已将 `src/features/auto-fight/api/localWorkflows.ts` 从 REST **迁移至统一 Trigger 通道**（对齐 `blue_archive_auto_script@342626c7f` 与 `backend-service.mdx` 四通道红线），并同步更新 `AutoFightPage.tsx` 与 `tests/autofight/localWorkflowsApi.test.ts`；`1269e6e` 对齐了三仓术语与四通道规则。
- **分支漂移与卡点**：`pur1fy_dev` 仍落后 `upstream/dev`（`246f802`）10 个提交（缺 #173–#188），且未包含 `origin/feat/autofight-updater-and-runner`；另 `package.json` 的 `i18n:check` 需校验 CI 兼容；后端 `auto_fight_event` 推送与总力战 `cpp_workflow` 字段尚待 [[py-workflows-api-events]] / [[py-total-assault-cpp-runner]] 收口。
- **迁移参考**：历史独立原型见 [[webui-autofight-migration-ref]]（已冻结）。

## 子任务清单

- [x] 实现 BAAS Raid 标注台原图、原框、估计框和手动修订对照，逐框复核后分项确认身体与血条
- [x] 基于 `@xyflow/react` + `@dagrejs/dagre` 实现只读状态图、三类出口端口、DetailDock 与 DiagnosticsPanel（`f23a43c`）
- [x] 接入 `WebsocketStore` `auto_fight_event` 与 `useAutoFightRuntimeStore` 实现 Contract A 实时节点/边高亮（`f23a43c`）
- [x] 扩展 `TacticalConfig.tsx` 支持总力战三模式（`manual_only`/`auto`/`manual_high`）、`cpp_workflow` 切换与按难度轴绑定 + 7 语种 i18n（`f23a43c`）
- [x] 建立 5 套 Vitest 单元测试（`tests/autofight/*.test.ts`）
- [x] 将本地轴库客户端 `localWorkflows.ts` 迁移至统一 Trigger 通道（对齐 `blue_archive_auto_script@342626c7f`）并更新单测（`4ff82ed`）
- [ ] 同步 `upstream/dev` 最新提交（#173–#188），校验 `package.json` 脚本（`i18n:check`）与 CI 兼容后合流
- [ ] 与 Python 后端 Trigger 通道 `auto_fight_event` 推送及总力战 `default_config` 字段端到端联调

## 关联节点

- **上游依赖**：[[tauri-client-core-v013]]、[[py-workflows-api-events]]、[[cpp-contract-a-check-cli]]
- **解锁下游**：[[raid-e2e-live]]、[[tauri-autofight-wasm-mcp]]、[[tauri-raid-workspace-cpp-ui]]、[[baas-wiki-autofight-updater-docs]]
- **边界/迁移参考（非阻塞依赖）**：[[webui-autofight-migration-ref]]
