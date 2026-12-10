---
id: py-plugin-api-v1
title: Plugin API v1 宿主运行时、Android 隔离进程与 5 个内置插件
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: master
owner: Kiramei
phase: STAGE 1 · 底层核心
status: done
priority: P0
ready: false
deps:
  - "[[py-headless-service-transport]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p0
---

# Plugin API v1 宿主运行时、Android 隔离进程与 5 个内置插件

## 当前上下文与卡点

- **代码现状**：`master` @ `913531bff`（tag `tauri-0.0.13`, PR #645），涵盖 `cca93ee35`（版本化宿主与隔离 worker）、`250f042ed`（Android Chaquopy 独立服务进程）、`5658a0485`（5 内置插件迁移）、`29478643b`（`baas.auto-push` 运行期关卡参数修复）。
- **核心目录**：`service/plugins/{manager,schema,worker,android,automation,automation_current,hoard_*}.py` 与 `service/plugins/bundled/baas.{auto-push,equipment-planner,hoard-ap,home-editor,inventory-calculator}/`。

## 子任务清单

- [x] 实现 JSON-only 插件清单校验、配置档 `plugins.json` 存储、配额上限（10MB/32MB/256 文件/128 Job）与一次性计算 worker（`cca93ee35`）
- [x] 适配 Android Chaquopy 服务进程执行插件与全部 9 个 `ws_trigger` 插件命令（`250f042ed`, `service/api/commands.py`）
- [x] 迁移并验证 5 个内置插件：`baas.auto-push`、`baas.equipment-planner`、`baas.hoard-ap`、`baas.home-editor`、`baas.inventory-calculator`（`5658a0485`, `29478643b`）

## 关联节点

- **上游依赖**：[[py-headless-service-transport]]
- **解锁下游**：[[tauri-client-core-v013]]
