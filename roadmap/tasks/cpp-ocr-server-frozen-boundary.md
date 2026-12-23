---
id: cpp-ocr-server-frozen-boundary
title: 历史 BAAS_ocr_server（桌面 CI 解耦冻结 / Android .so 边界保留）
lane: cpp自动战斗
repo: BAAS_Cpp
branch: main
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: parked
priority: P2
ready: false
deps:
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p2
---

# 历史 BAAS_ocr_server（桌面 CI 解耦冻结 / Android .so 边界保留）

## 当前上下文与卡点

- **代码现状**：`apps/ocr_server/`、`CMakePresets.json`（`BUILD_BAAS_OCR`、Android `arm64-v8a`/`x86_64`）、`a08d6f7`、`3928552` 与 `BAAS_Cpp/AGENTS.md` §1.1 已明确桌面与 Android 的解耦边界。
- **挂起原因**：桌面发布包已于 `3928552` 移除 `BAAS_ocr_server`，Python 端保持 `core/ocr/baas_ocr_client/bin` 独立冻结不动；仅在 Android `libBAAS_ocr_server.so` 或 OCR 协议确需变更时按需唤醒维护。

## 子任务清单

- [x] 完成底层 OCR 线程安全与 `OrtSessionRunner` 统一适配（`a08d6f7`）
- [x] 桌面发行包移除 `BAAS_ocr_server`，Python 端保持 `core/ocr/baas_ocr_client/bin` 独立不动（`3928552`）
- [ ] 仅在 Android `libBAAS_ocr_server.so` 或 OCR 协议确需变更时按需维护/恢复独立构建

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **解锁下游**：无（终端/独立演进节点）
