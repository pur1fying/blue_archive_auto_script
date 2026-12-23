---
id: webui-autofight-migration-ref
title: baas-auto-fight-webui 独立轴工作台（冻结保留，功能迁入 baas-tauri BAAS Raid）
lane: "日常/活动 & 附属资产"
repo: baas-auto-fight-webui
branch: main
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: parked
priority: P2
ready: false
deps: []
updated: 2026-12-10
tags:
  - baas-roadmap
  - p2
---

# baas-auto-fight-webui 独立轴工作台（冻结保留，功能迁入 baas-tauri BAAS Raid）

## 当前上下文与卡点

- **代码现状**：`baas-auto-fight-webui` `main` @ `d232371`（2026-09-05，共 21 commits，`b903d43`..`d232371`）为 Next.js 16 + Primer + `@xyflow/react` 原型工作台与 27 组 Vitest 单测，当前完全由 `MOCK_WORKFLOW` / `MockRuntimeController` 与旧 AJV 校验驱动（无 WASM / `GO_BAAS` 接入）。
- **角色定位**：依据 `BAAS_Cpp/AGENTS.md` §1.3，后续自动战斗前端由 `baas-tauri` `src/features/auto-fight/`（**BAAS Raid**，[[tauri-autofight-workbench]]）全面承接，本仓冻结作只读迁移参考。
- **本地脏工作区提醒**：本机存在未提交修改 `next.config.ts`、未提交删除 `src/schema/BAASWorkflow.schema.ts` 与 `src/utils/string_utils.ts`（导致 `ajv_schema.ts`/`extra.ts`/`ImportWorkflowUploadZone.tsx`/`log_row.tsx` 4 处导入断裂），及未跟踪无关文件 `boss_delivery_records.json` / `scripts/boss_*.js`。

## 子任务清单

- [x] 完成只读状态图、项目化工作台、资源浏览与 Mock 运行时回放原型及 27 组 Vitest 单测（`b903d43`..`d232371`）
- [ ] 清理本地未提交删除与无关未跟踪文件，保持只读迁移参考基线整洁
- [ ] 核对 `baas-tauri` `BAAS Raid 前端` 完成图形化状态图与 WASM/Contract A 迁移后归档旧 AJV 校验代码

## 关联节点

- **上游依赖**：无（根节点）
- **解锁下游**：无（终端/独立演进节点）
