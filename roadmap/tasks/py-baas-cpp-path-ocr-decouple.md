---
id: py-baas-cpp-path-ocr-decouple
title: "桌面 environment/baas_cpp 与独立 OCR 路径解耦及遗留 gui.* 桩清理"
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: master
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: todo
priority: P1
ready: false
deps:
  - "[[py-total-assault-cpp-runner]]"
  - "[[tauri-updater-cpp-dual-sha]]"
  - "[[cpp-single-binary-slim-ort]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p1
---

# 桌面 environment/baas_cpp 与独立 OCR 路径解耦及遗留 gui.* 桩清理

## 当前上下文与卡点

- **代码现状**：`core/ocr/baas_ocr_client/server_installer.py`（L70–72）仍写死 `bin` 与 `bin-android/<branch>` 且 `branch_map` 仅映射 `win32/amd64`、`linux/x86_64`、`darwin/arm64`；`service/update/setup_schema.py`（L22/42）仅含占位字段 `current_baas_cpp_sha`、`cpp_sources`；`core/config/config_set.py` L7–8 仍残留全仓唯一 2 处 `gui.*` 导入依赖 `service/injection.py` 桩替换。
- **边界参考**：桌面独立 OCR 边界已冻结于 [[cpp-ocr-server-frozen-boundary]]（不作阻塞上游依赖，仅作路径不互覆约束），需确保 `environment/baas_cpp` 与 `core/ocr/baas_ocr_client/bin` 严格隔离，并核对 Android 14 文件 overlay 协议兼容。

## 子任务清单

- [ ] 明确并实现 Python 端桌面 `environment/baas_cpp`（由 `baas-tauri` 双 SHA 更新器托管）与 `core/ocr/baas_ocr_client/bin`（独立冻结 OCR）双路径定位逻辑，避免互相覆盖
- [ ] 对齐 `service/update/setup_schema.py` `current_baas_cpp_sha`/`cpp_sources` 读写与 [[tauri-updater-cpp-dual-sha]] 新协议，核对 Android 14 文件 overlay 兼容
- [ ] 评估移除 `core/config/config_set.py` L7–8 的历史 `gui.util.*` 直接导入，减轻无头模式对 `service/injection.py` 桩的耦合

## 关联节点

- **上游依赖**：[[py-total-assault-cpp-runner]]、[[tauri-updater-cpp-dual-sha]]、[[cpp-single-binary-slim-ort]]
- **解锁下游**：无（终端/独立演进节点）
- **边界/迁移参考（非阻塞依赖）**：[[cpp-ocr-server-frozen-boundary]]
