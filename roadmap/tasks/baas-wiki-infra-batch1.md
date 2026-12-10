---
id: baas-wiki-infra-batch1
title: baas.wiki Fumadocs 文档站基建、源审计与首批旧站迁移
lane: "tauri 更新器 & 文档站"
repo: baas-tauri
branch: dev
owner: Kiramei
phase: STAGE 1 · 底层核心
status: done
priority: P1
ready: false
deps: []
updated: 2026-12-10
tags:
  - baas-roadmap
  - p1
---

# baas.wiki Fumadocs 文档站基建、源审计与首批旧站迁移

## 当前上下文与卡点

- **代码现状**：`baas-tauri` `dev` @ `246f802`（`5a9abac` #139 macOS Gatekeeper 指南、`29164ae` #141 仓库选择器、`0ce5584` #146 首批旧站文档迁移与 VitePress 重定向）；核心目录 `docs/content/docs/{zh,en}/`、`docs/scripts/*`、`docs/evidence/*`。
- **说明**：已建立 70+ 源审计与截图隐私校验脚本，成为跨仓权威用户与开发者文档站基座。

## 子任务清单

- [x] 建立 Next.js 16 + Fumadocs 中英文文档站及 70+ 源审计/截图隐私校验脚本
- [x] 完成 macOS Gatekeeper 首次启动指南与首批旧站文档迁移及旧路由重定向（#139, #146）
- [x] 持续维护 v0.0.13 与 `baasx-cli 0.1.8` 更新器/安装/CLI 文档及审计证据锁

## 关联节点

- **上游依赖**：无（根节点）
- **解锁下游**：[[baas-wiki-autofight-updater-docs]]
