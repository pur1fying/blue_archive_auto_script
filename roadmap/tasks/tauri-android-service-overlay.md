---
id: tauri-android-service-overlay
title: Android 14 文件 service/ Overlay 与 AutoFight 路由/事件同步
lane: "tauri 更新器 & 文档站"
repo: baas-tauri
branch: origin/feat/autofight-updater-and-runner
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: false
deps:
  - "[[py-workflows-api-events]]"
  - "[[tauri-updater-cpp-dual-sha]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p0
---

# Android 14 文件 service/ Overlay 与 AutoFight 路由/事件同步

## 当前上下文与卡点

- **代码现状**：`dev` 基线 `src-tauri/gen/android/app/src/main/python/android_backend/bootstrap.py` 维护 `SERVICE_TRANSPORT_OVERLAY_FILES` 14 文件 + `BAAS_SERVICE_OVERLAY_ROOT`；`origin/feat/autofight-updater-and-runner` @ `b49d715`（`bootstrap.py` +50/-5）已新增 `_sync_autofight_http_routes` 挂载 `workflows_router`、`_sync_autofight_overlay_transport` 同步 `provider.py`/`manager.py` 的 `auto_fight_event` 与 `"workflows"`，并支持轻量 APK 清理陈旧 overlay 目录。
- **卡点**：待 [[py-workflows-api-events]] 落地及 [[tauri-updater-cpp-dual-sha]] 完成 `upstream/dev` 冲突消解后，补齐回归测试并在 Android 实机 APK 验收。

## 子任务清单

- [x] 14 文件 `SERVICE_TRANSPORT_OVERLAY_FILES` 私有 overlay 启动加载基座稳定运行（`dev`）
- [x] 实现 `workflows_router` 自动挂载、`auto_fight_event`/`workflows` overlay 同步与轻量 APK 清理陈旧 overlay（`b49d715`）
- [ ] 补齐 `scripts/tests/test_android_bootstrap_preserve.py` 回归测试并随更新器分支合并 `upstream/dev`
- [ ] Android 实机 APK 验收 `/api/v1/workflows/local` 与 `auto_fight_event` 推送

## 关联节点

- **上游依赖**：[[py-workflows-api-events]]、[[tauri-updater-cpp-dual-sha]]
- **解锁下游**：[[raid-e2e-live]]
