---
id: tauri-raid-workspace-cpp-ui
title: WorkspaceSwitcher Raid 入口启用与设置页双 SHA 状态展示
lane: BAAS Raid 前端
repo: baas-tauri
branch: dev
owner: 待认领
phase: STAGE 3 · 跨仓联调与合流
status: todo
priority: P1
ready: false
deps:
  - "[[tauri-autofight-workbench]]"
  - "[[tauri-updater-cpp-dual-sha]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p1
---

# WorkspaceSwitcher Raid 入口启用与设置页双 SHA 状态展示

## 当前上下文与卡点

- **代码现状**：`src/components/layout/WorkspaceSwitcher.tsx:65-89` 自 `7f9190c` (v0.0.9) 起仍将 `BAAS Raid` 按钮硬禁用并提示 `modeInDevelopment`（`origin/pur1fy_dev` 未改该文件，仅新增 Sidebar `autofight` 入口）。
- **双 SHA UI 缺口**：`src/components/settings/{VersionOverview,ShaDiagnostics}.tsx` 在 `dev` 与 `origin/feat/autofight-updater-and-runner` 上均尚未消费 Rust 返回的 `cpp_local`/`cpp_remote` 字段，需待上游工作台与双 SHA 更新器合流后补齐展示。

## 子任务清单

- [ ] 明确 `WorkspaceSwitcher` 的 `BAAS Raid` 模式与 Sidebar `autofight` 标签页导航关系并解除占位禁用态
- [ ] 在 `VersionOverview.tsx` / `ShaDiagnostics.tsx` 消费并展示 `cpp_local`/`cpp_remote`（`BAAS_Cpp` 预编译版本与更新诊断）
- [ ] 同步桌面/Android/WebUI 三端交互验收与截图检查

## 关联节点

- **上游依赖**：[[tauri-autofight-workbench]]、[[tauri-updater-cpp-dual-sha]]
- **解锁下游**：无（终端/独立演进节点）
