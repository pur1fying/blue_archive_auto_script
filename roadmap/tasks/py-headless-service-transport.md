---
id: py-headless-service-transport
title: 无头 FastAPI 服务、4 逻辑通道（HTTP/WS/Pipe/SHM）与旧 PyQt5 冻结迁移
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: master / fix/android-native-device-init
owner: Kiramei
phase: STAGE 1 · 底层核心
status: done
priority: P0
ready: false
deps: []
updated: 2026-12-19
tags:
  - baas-roadmap
  - p0
---

# 无头 FastAPI 服务、4 逻辑通道（HTTP/WS/Pipe/SHM）与旧 PyQt5 冻结迁移

## 当前上下文与卡点

- `Kiramei/baas-dev:refactor/platform-python-runtime`（`4d6ee59b5`）在 `service/android/` 统一维护配置、显示、生命周期、路由、插件和更新。引导包位于 `service/android/backend/`，旧版导入入口位于 `compat/`。同时接管 Darwin 共享内存及 Docker WebUI 入口和测试。Android 首装使用随 APK 构建的后端快照，安装后优先使用所选后端提供的适配器。Linux 验证 Android 180 项和 Docker 29 项通过。MuMu 验证启动、服务目录完整性及应用私有请求的一次性消费。

- [PR #661](https://github.com/pur1fying/blue_archive_auto_script/pull/661) 基于 `6eaf7a37`，Android 专项测试 8 项通过。`106c2827` 使用虚拟屏首帧初始化分辨率并跟随本地端口变化，跳过 ATX 检查和定时刷新。`cbd1c795` 让 Android OCR 安装兼容仅提供 `ResetMode` 的旧 APK，保留原生服务的 HTTP 就绪探测。
- **历史基线**：`blue_archive_auto_script` `master` @ `26263cc13`（关键提交：`d624d0653` PR #430、`2da27c79a`/`53a8492da` Win+Linux SHM、`bb5e25850`/`9f662955d` 设备生命周期收归单 worker、`4ceb59e2a`/`1ffde3549` WebUI 配置快照同步、`d1965a225` PR #622 PyQt5 冻结与迁移提示）。
- **核心模块**：`main.service.py`、`service/{app,runtime,context,injection,android_ocr_client}.py`、`service/{api,auth,channels,conf,transport,remote,update}/`；`default_config.py` 与 `generated_{user,static}_config.py` 实测 0 字段漂移。

## 子任务清单

- [x] 实现 `service.app:app` 无头服务及 `/ws/{control,sync,provider,trigger,remote}` 与 Pipe/SHM（Win、Linux、macOS）传输层（`d624d0653`, `53a8492da`）
- [x] 将设备初始化/截图清理与任务执行收敛至同一 worker 线程，原生 Android 采集通过游戏首帧初始化设备（`bb5e25850`, `9f662955d`）
- [x] 冻结旧版 PyQt5 `gui/` 并提供迁移提示与配置快照，维护 Android 运行时与 Docker WebUI 入口，实现 Android OCR 客户端及 `BAAS_ocr_client` 预编译拉取（`d1965a225`）
- [x] 保持 `default_config.py` 与 `generated_{user,static}_config.py` 零漂移（实测 0 字段差异）

## 关联节点

- **上游依赖**：无（根节点）
- **解锁下游**：[[py-plugin-api-v1]]、[[py-test-harness-ocr-catalog]]、[[py-workflows-api-events]]、[[tauri-client-core-v013]]、[[tauri-updater-baasx-core]]、[[py-shop-catalog-review]]
