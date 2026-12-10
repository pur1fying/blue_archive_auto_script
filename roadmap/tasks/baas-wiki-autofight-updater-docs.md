---
id: baas-wiki-autofight-updater-docs
title: 总力战/BAAS_Cpp/双 SHA 更新器文档合流与旧版自动战斗文档迁移
lane: "tauri 更新器 & 文档站"
repo: baas-tauri
branch: origin/pur1fy_dev
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: in_progress
priority: P1
ready: false
deps:
  - "[[baas-wiki-infra-batch1]]"
  - "[[tauri-updater-cpp-dual-sha]]"
  - "[[tauri-autofight-workbench]]"
  - "[[cpp-single-binary-slim-ort]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p1
---

# 总力战/BAAS_Cpp/双 SHA 更新器文档合流与旧版自动战斗文档迁移

## 当前上下文与卡点

- **代码现状**：`baas-tauri` `origin/pur1fy_dev`（`59e46e7`..`7979c4a`）存在 12 份未合入中英文档变更（`docs/content/docs/{zh,en}/features/combat.mdx`、`reference/cpp-architecture.mdx`、`reference/performance.mdx`、`reference/backend-development.mdx`）。
- **剩余缺口**：`dev` 上 `docs/content/docs/zh/reference/updater-internals.mdx` 尚未记录 `environment/baas_cpp` / 双 SHA / `bin-android`；且 `blue_archive_auto_script/docs/develop_doc/script/` 仍遗留 14 篇旧版 `auto_fight_*.md` 及 `baas_yolo_detection.md` 待依据当前 `BAAS_Cpp` 权威源码重写迁移至 `baas.wiki`。

## 子任务清单

- [x] 编写总力战三模式与跨赛季调度、C++ 四层架构与性能基准中英文档（`origin/pur1fy_dev`: `59e46e7`..`7979c4a`）
- [ ] 与最新 `upstream/dev` 的 `docs/evidence/updater-source-audit.json` 对齐并合流上述 12 份文档
- [ ] 在 [[tauri-updater-cpp-dual-sha]] 合流后更新 `updater-internals.mdx`、`setup-toml.mdx` 与审计锁文件
- [ ] 依据 `BAAS_Cpp` 权威源码完成旧版 14 篇 `auto_fight_*.md` 与 AutoFight 工作台用户文档的迁移/编写

## 关联节点

- **上游依赖**：[[baas-wiki-infra-batch1]]、[[tauri-updater-cpp-dual-sha]]、[[tauri-autofight-workbench]]、[[cpp-single-binary-slim-ort]]
- **解锁下游**：无（终端/独立演进节点）
