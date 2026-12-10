---
id: go-baas-validator-cli-to-cgo
title: GO_BAAS 轴校验层接入（首期 baas_workflow_check CLI → 远期 CGO 静态链接）
lane: GO BAAS 服务端
repo: GO_BAAS
branch: 待检出确认
owner: pur1fy
phase: STAGE 4 · V2 演进
status: todo
priority: P1
ready: false
deps:
  - "[[cpp-contract-a-check-cli]]"
  - "[[cpp-single-binary-slim-ort]]"
  - "[[cpp-cgo-static-validator-abi]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p1
---

# GO_BAAS 轴校验层接入（首期 baas_workflow_check CLI → 远期 CGO 静态链接）

## 当前上下文与卡点

- **本机状态**：当前 macOS 本机未检出（依据 `BAAS_Cpp/AGENTS.md` §1.4 跨仓约定建档）。
- **演进路径**：`BAAS_Cpp` `baas_cpp_release.yaml` 已具备零 OpenCV 的 `baas-workflow-check-linux-x64` 发布产物，首期可通过 CLI 子进程调用记录契约与资源身份；远期待 [[cpp-cgo-static-validator-abi]] 就绪后切换 CGO 零 IPC 静态链接。

## 子任务清单

- [ ] 首期集成 `BAAS_Cpp` 发布的零 OpenCV `baas_workflow_check` CLI 校验入库轴文件并记录契约/资源身份
- [ ] 远期切换至 [[cpp-cgo-static-validator-abi]] 实现零 IPC 单二进制校验

## 关联节点

- **上游依赖**：[[cpp-contract-a-check-cli]]、[[cpp-single-binary-slim-ort]]、[[cpp-cgo-static-validator-abi]]
- **解锁下游**：无（终端/独立演进节点）
