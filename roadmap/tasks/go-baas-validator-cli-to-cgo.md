---
id: go-baas-validator-cli-to-cgo
title: GO_BAAS 轴校验层接入（首期 baas_workflow_check CLI → 远期 CGO 静态链接）
lane: GO BAAS 服务端
repo: GO_BAAS
branch: feat/autofight-hub-v1
owner: pur1fy
phase: STAGE 4 · V2 演进
status: in_progress
priority: P1
ready: false
deps:
  - "[[cpp-contract-a-check-cli]]"
  - "[[cpp-single-binary-slim-ort]]"
  - "[[cpp-cgo-static-validator-abi]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p1
---

# GO_BAAS 轴校验层接入（首期 baas_workflow_check CLI → 远期 CGO 静态链接）

## 当前上下文与卡点

- **首期 CLI 校验已落地（Windows `GO_BAAS` `feat/autofight-hub-v1` @ `8ad251c`、`d7c889e`）**：已实现 `internal/validation/checker.go`（调用无 OpenCV `baas_workflow_check` CLI 并记录 `baas_cpp_commit` / `resource_identity` 契约身份）、`checker_test.go` 以及 `internal/api/live_cpp_integration_test.go`（262 行 5 服真实 `baas_workflow_check` 端到端集成测试）。
- **远期演进路径**：待 [[cpp-cgo-static-validator-abi]] 就绪后，由 CLI 子进程校验升级为 CGO 静态链接零 IPC 单二进制校验。

## 子任务清单

- [x] 首期集成 `BAAS_Cpp` 零 OpenCV `baas_workflow_check` CLI 校验入库轴文件、记录契约/资源身份并通过 5 服 live E2E 集成测试（`8ad251c`、`d7c889e`）
- [ ] 远期切换至 [[cpp-cgo-static-validator-abi]] 实现零 IPC 单二进制校验

## 关联节点

- **上游依赖**：[[cpp-contract-a-check-cli]]、[[cpp-single-binary-slim-ort]]、[[cpp-cgo-static-validator-abi]]
- **解锁下游**：无（终端/独立演进节点）
