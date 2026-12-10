---
id: go-baas-openapi-persistence
title: GO_BAAS 版本化 OpenAPI 契约与无损轴仓库持久化（草稿/发布版本/导入导出）
lane: GO BAAS 服务端
repo: GO_BAAS
branch: 待检出确认
owner: pur1fy
phase: STAGE 4 · V2 演进
status: todo
priority: P1
ready: false
deps:
  - "[[cpp-single-binary-slim-ort]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p1
---

# GO_BAAS 版本化 OpenAPI 契约与无损轴仓库持久化（草稿/发布版本/导入导出）

## 当前上下文与卡点

- **本机状态**：当前 macOS 本机未检出（依据 `blue_archive_auto_script/AGENTS.md` §9 与 `BAAS_Cpp/AGENTS.md` §1.4 & §6 跨仓约定建档）。
- **架构边界**：远端既有早期草图中的 MySQL 表、邮件代码与包结构不是已批准架构约束；新设计以 CVAT（项目层级/REST/OpenAPI/账号/异步导入导出）与 Activepieces/Windmill（可变草稿 vs 不可变发布版本）为参考，强制保持原始轴 JSON 字节无损，且不接管轴 Schema 或校验语义权威。

## 子任务清单

- [ ] 设计并冻结版本化 OpenAPI 规范（个人命名空间首期 + 预留组织扩展，区分草稿、不可变发布版本、导出任务与运行实例）
- [ ] 实现无损原始轴 JSON 字节存储、项目层级、账号认证与异步导入/导出作业（参考 CVAT / Activepieces 设计边界）
- [ ] 生成版本化前端 API 类型供 `baas-tauri` (BAAS Raid) 消费

## 关联节点

- **上游依赖**：[[cpp-single-binary-slim-ort]]
- **解锁下游**：[[tauri-autofight-hub-market]]、[[go-baas-runtime-orchestration]]
