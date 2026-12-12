---
id: py-baas-cpp-path-ocr-decouple
title: "桌面 environment/baas_cpp 与独立 OCR 路径解耦及遗留 gui.* 桩清理"
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: master
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: in_progress
priority: P1
ready: false
deps:
  - "[[py-total-assault-cpp-runner]]"
  - "[[tauri-updater-cpp-dual-sha]]"
  - "[[cpp-single-binary-slim-ort]]"
updated: 2026-12-12
tags:
  - baas-roadmap
  - p1
---

# 桌面 environment/baas_cpp 与独立 OCR 路径解耦及遗留 gui.* 桩清理

## 当前上下文与卡点

- **已完成（全路径去 `service/injection.py` 与 `gui.*` 顶层导入清理，`1961b17d2`）**：移除 `core/config/config_set.py` 顶层 `gui.util.*` 导入（改为运行时检测已加载旧 GUI 翻译器 / 延迟导入 `BoundComponent`，`core/` 与 `module/` 顶层 `gui.*` 导入清零）；将原 `service/injection.py` 与 `service/gesture_compat.py` 的全部 7 块猴补丁（`Logger` `jsonify`/`log_collector`、`Main` 无头参数与结构化初始化异常、`Baas_thread`、`Connection`/`Control`/`Screenshot`/`U2Client`、`NemuControl.swipe` 时长控制、`core/device/android_local.py`、`core/ocr/baas_ocr_client/android_client.py`）迁入 `core/` 与 `main.py` 全路径原生生效，原 `service/injection.py` 与 `service/gesture_compat.py` 仅留轻量 no-op 兼容壳供旧 Android APK 过渡；同步完成 PR #641 的初始化失败状态上报（`core/exception.py` `RuntimeInitializationError` + `service/runtime.py` 状态持久化与重试恢复 + `service/channels/provider.py` 双向兼容防护，避免旧/新 Android Overlay 错配崩溃），验收：`pytest tests/core` 66/66、`unittest discover -s tests/self_tests` 63/63、`python -m tests.tasks.ocr_catalog` 0 错误。
- **剩余缺口**：`core/ocr/baas_ocr_client/server_installer.py`（L70–72）仍写死 `bin` 与 `bin-android/<branch>` 且 `branch_map` 仅映射 `win32/amd64`、`linux/x86_64`、`darwin/arm64`；`service/update/setup_schema.py`（L22/42）仅含占位字段 `current_baas_cpp_sha`、`cpp_sources`；待上游双 SHA 更新器与单文件 `BAAS_APP` 发版合流后完成桌面双路径隔离与协议对齐。
- **边界参考**：桌面独立 OCR 边界已冻结于 [[cpp-ocr-server-frozen-boundary]]（不作阻塞上游依赖，仅作路径不互覆约束），需确保 `environment/baas_cpp` 与 `core/ocr/baas_ocr_client/bin` 严格隔离，并核对 Android 14 文件 overlay 协议兼容。

## 子任务清单

- [ ] 明确并实现 Python 端桌面 `environment/baas_cpp`（由 `baas-tauri` 双 SHA 更新器托管）与 `core/ocr/baas_ocr_client/bin`（独立冻结 OCR）双路径定位逻辑，避免互相覆盖
- [ ] 对齐 `service/update/setup_schema.py` `current_baas_cpp_sha`/`cpp_sources` 读写与 [[tauri-updater-cpp-dual-sha]] 新协议，核对 Android 14 文件 overlay 兼容
- [x] 移除 `core/config/config_set.py` 顶层 `gui.util.*` 导入，并将 `service/injection.py` 与 `service/gesture_compat.py` 全部逻辑迁入 `core/` 与 `main.py` 全路径原生实现（保留 no-op 兼容壳并同步吸收 PR #641 初始化状态上报与 Android Overlay 兼容防护；`1961b17d2`，`pytest tests/core` 66/66、`tests/self_tests` 63/63）

## 关联节点

- **上游依赖**：[[py-total-assault-cpp-runner]]、[[tauri-updater-cpp-dual-sha]]、[[cpp-single-binary-slim-ort]]
- **解锁下游**：无（终端/独立演进节点）
- **边界/迁移参考（非阻塞依赖）**：[[cpp-ocr-server-frozen-boundary]]
