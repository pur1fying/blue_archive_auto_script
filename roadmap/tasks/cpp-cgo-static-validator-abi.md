---
id: cpp-cgo-static-validator-abi
title: 面向 GO_BAAS 的无 OpenCV 静态 C-ABI 校验库（CGO 零 IPC）
lane: cpp自动战斗
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 4 · V2 演进
status: todo
priority: P2
ready: false
deps:
  - "[[cpp-authoring-wasm-mcp]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p2
---

# 面向 GO_BAAS 的无 OpenCV 静态 C-ABI 校验库（CGO 零 IPC）

## 当前上下文与卡点

- **代码现状**：依据 `BAAS_Cpp/AGENTS.md` §1.4 规划；当前仅存在 Emscripten WASM `baas_afw`（`apps/BAAS/wasm/baas_afw_wasm.h` `extern "C"` ABI）与独立 CLI `baas_workflow_check`，尚未导出面向 Go CGO 静态链接的原生 `.a` 校验库目标。
- **前置依赖**：待 [[cpp-authoring-wasm-mcp]] 稳定并合入 `main` 后，复用 `BAAS::AutoFightWorkflowCore` / `AutoFightAuthoringPure` 零 OpenCV 核心封装稳定 C-ABI。

## 子任务清单

- [ ] 导出独立原生静态库目标（`.a` + 稳定 `extern "C"` 头文件，零 OpenCV/ORT 依赖，`try/catch` 错误码边界）
- [ ] 在 CI 产出 Linux/macOS/Windows 静态库与校验和供 `GO_BAAS` CGO 静态链接

## 关联节点

- **上游依赖**：[[cpp-authoring-wasm-mcp]]
- **解锁下游**：[[go-baas-validator-cli-to-cgo]]
