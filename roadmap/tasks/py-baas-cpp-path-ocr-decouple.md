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
updated: 2026-12-14
tags:
  - baas-roadmap
  - p1
---

# 桌面 environment/baas_cpp 与独立 OCR 路径解耦及遗留 gui.* 桩清理

## 当前上下文与卡点

- **已完成（全路径去 `service/injection.py`、`gui.*` 顶层导入清理、`Baas_thread` 单一职责拆分与初始化日志/规范收口，`1961b17d2` 及后续重构）**：移除 `core/config/config_set.py` 顶层 `gui.util.*` 导入（改为运行时检测已加载旧 GUI 翻译器 / 延迟导入 `BoundComponent`，`core/` 与 `module/` 顶层 `gui.*` 导入清零）；将原 `service/injection.py` 与 `service/gesture_compat.py` 的全部 7 块猴补丁迁入 `core/` 与 `main.py` 全路径原生生效（原文件留轻量 no-op 兼容壳供旧 Android APK 过渡）；同步完成 PR #641 初始化失败状态上报与 Android Overlay 双向兼容防护；将 `core/Baas_thread.py` 从 1190 行精简至 475 行（按职责拆出 `core/main_page.py`、`core/game_assets.py`、`core/device/emulator_lifecycle.py`、`core/device/resolution.py`、`core/ocr/language.py`、`core/config/daily_refresh.py` 并保留全部 Android `bootstrap.py` 补丁锚点），在 `core/utils.py` 新增 `Logger.section()`/`Logger.kv()` 统一对齐初始化日志，移除 `tests/core/` 下 7 个非必要零散单测并将 `tests/` 准入、脚本化采集、初始化日志与 `Baas_thread` 边界规范持久化至 `AGENTS.md`（压回 24 KB 上限内）与 `tests/README.md`；验收：`pytest tests/core` 15/15、`unittest discover -s tests/self_tests` 63/63、`python -m tests.tasks.ocr_catalog` 0 错误、零 `gui.*` 导入。
- **已完成（Android 适配去重）**：抽离共享模块 `core/ocr/baas_ocr_client/android_paths.py`（原生支持 `android_backend.process_abi.machine()` 并与 `server_installer.py` 共用 ABI/路径/版本标记读取）；将 `core/ocr/baas_ocr_client/android_client.py` 从 507 行精简至 204 行（继承 `Client.BaasOcrClient`/`ServerConfig`，复用 HTTP/OCR 派发与 `_wait_for_server` 404 就绪及线程存活校验，保留 `service/android_ocr_client.py` 导出与 `_prepare_android_runtime_folder` hook 兼容 `baas-tauri` `ocr_runtime_cache.py`）；修复 `core/ocr/ocr.py` `test_models` 路径硬编码；合并 `core/device/connection.py` 服务器区域映射表、`service/update/checks.py` `no_update`/Android 分支重复逻辑，并全仓统一使用 `core.utils.env_enabled("BAAS_ANDROID")` 与 `android_u2_serial()`（`pytest tests/core` 15/15、`tests/self_tests` 63/63、`ocr_catalog` 0 错误、零 `gui.*` 导入、`baas-tauri` 补丁锚点全通过）。
- **已完成（PR #647 OCR 子进程生命周期合入与 `master` 适配，`6eaf7a37a`）**：合入 `saki3525` PR #647（`Ref #646`，补齐与 `#648`、`baas-tauri#179/#180` 的 4-PR 联动链），覆盖 `start_server()` 就绪失败 `_discard_server()` 回收、`stop_server(timeout=10)` 幂等/强杀/失败保句柄与 `Baas_ocr.close()`；同步完成 `master` 兼容修复（`_Logger.kv()/section()`、`getattr(residual, "pid", None)` 兼容 Android 线程句柄、`android_client.stop_server(timeout=10)` 与启动失败回收、`_discard_server`/`_force_stop` 绝不抛异常及关闭 stdin 重试免满超时空等；验收：`pytest tests/core` 46/46 含 `test_subprocess_lifecycle.py` 13/13、`tests/self_tests` 63/63、`ocr_catalog` 0 错误）。
- **剩余缺口**：`core/ocr/baas_ocr_client/server_installer.py`（L55–65）仍写死 `bin` 与 `bin-android/<branch>` 且 `branch_map` 仅映射 `win32/amd64`、`linux/x86_64`、`darwin/arm64`；`service/update/setup_schema.py`（L22/42）仅含占位字段 `current_baas_cpp_sha`、`cpp_sources`；待上游双 SHA 更新器与单文件 `BAAS_APP` 发版合流后完成桌面双路径隔离与协议对齐。
- **边界参考**：桌面独立 OCR 边界已冻结于 [[cpp-ocr-server-frozen-boundary]]（不作阻塞上游依赖，仅作路径不互覆约束），需确保 `environment/baas_cpp` 与 `core/ocr/baas_ocr_client/bin` 严格隔离，并核对 Android 14 文件 overlay 协议兼容。

## 子任务清单

- [ ] 明确并实现 Python 端桌面 `environment/baas_cpp`（由 `baas-tauri` 双 SHA 更新器托管）与 `core/ocr/baas_ocr_client/bin`（独立冻结 OCR）双路径定位逻辑，避免互相覆盖
- [ ] 对齐 `service/update/setup_schema.py` `current_baas_cpp_sha`/`cpp_sources` 读写与 [[tauri-updater-cpp-dual-sha]] 新协议，核对 Android 14 文件 overlay 兼容
- [x] 移除 `core/config/config_set.py` 顶层 `gui.util.*` 导入，并将 `service/injection.py` 与 `service/gesture_compat.py` 全部逻辑迁入 `core/` 与 `main.py` 全路径原生实现（保留 no-op 兼容壳、完成 `Baas_thread` 6 模块单一职责拆分并同步吸收 PR #641 初始化状态上报与 Android Overlay 兼容防护；`1961b17d2`，`pytest tests/core` 15/15、`tests/self_tests` 63/63）

## 关联节点

- **上游依赖**：[[py-total-assault-cpp-runner]]、[[tauri-updater-cpp-dual-sha]]、[[cpp-single-binary-slim-ort]]
- **解锁下游**：无（终端/独立演进节点）
- **边界/迁移参考（非阻塞依赖）**：[[cpp-ocr-server-frozen-boundary]]
