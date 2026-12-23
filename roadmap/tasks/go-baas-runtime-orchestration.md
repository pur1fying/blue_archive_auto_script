---
id: go-baas-runtime-orchestration
title: GO_BAAS BAAS 实例编排、Contract A 事件协议中继与 MCP 客户端启动器
lane: GO BAAS 服务端
repo: GO_BAAS
branch: feat/autofight-hub-v1（待开发）
owner: pur1fy
phase: STAGE 4 · V2 演进
status: todo
priority: P2
ready: false
deps:
  - "[[go-baas-openapi-persistence]]"
  - "[[cpp-contract-a-check-cli]]"
  - "[[cpp-authoring-wasm-mcp]]"
  - "[[py-workflows-api-events]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p2
---

# GO_BAAS BAAS 实例编排、Contract A 事件协议中继与 MCP 客户端启动器

## 当前上下文与卡点

- **仓库现状**：Windows 本机已检出 `D:\github\GO_BAAS`（`feat/autofight-hub-v1` @ `b8bf34f` 已完成 Hub v1 持久化与 Contract B 校验，见 [[go-baas-openapi-persistence]] / [[go-baas-validator-cli-to-cgo]]）；实例编排与 MCP 代理属 V2 阶段待开发。
- **职责边界**：仅负责版本化运行编排、携带稳定 `workflow`/`version`/`run` 标识的 Contract A 事件中继以及按需启动/代理 `BAAS_APP --mcp` 进程；绝不内置模型、不自行裁决战斗策略、不拥有独立校验规则。

## 子任务清单

- [ ] 定义与 `BAAS_Cpp` / Python 后端对接的版本化运行编排协议，透传带稳定 `workflow`/`version`/`run` 标识的 Contract A 事件给前端高亮渲染
- [ ] 按需封装 `BAAS_APP --mcp` 进程启动/代理客户端（不内置模型、不拥有 Schema/校验权威）

## 关联节点

- **上游依赖**：[[go-baas-openapi-persistence]]、[[cpp-contract-a-check-cli]]、[[cpp-authoring-wasm-mcp]]、[[py-workflows-api-events]]
- **解锁下游**：无（终端/独立演进节点）
