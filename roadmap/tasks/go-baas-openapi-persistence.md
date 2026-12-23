---
id: go-baas-openapi-persistence
title: GO_BAAS 版本化 OpenAPI 契约与无损轴仓库持久化（草稿/发布版本/导入导出）
lane: GO BAAS 服务端
repo: GO_BAAS
branch: feat/autofight-hub-v1
owner: pur1fy
phase: STAGE 4 · V2 演进
status: in_progress
priority: P1
ready: false
deps:
  - "[[cpp-single-binary-slim-ort]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p1
---

# GO_BAAS 版本化 OpenAPI 契约与无损轴仓库持久化（草稿/发布版本/导入导出）

## 当前上下文与卡点

- **已有进展（Windows `GO_BAAS` `feat/autofight-hub-v1` @ `8ad251c`..`b8bf34f`，2026-12-05）**：已在本地重写并落地 v1 Hub 服务端——含 `openapi/v1/openapi.yaml`（1241 行，含 `battle_type` 筛选与 `PUT /api/v1/projects/{projectId}/draft` 别名）、`internal/auth`（账号/PAT 认证）、`internal/projects`（无损原始 UTF-8 字节 + SHA-256）、`internal/storage/{memory,mysql}` + `migrations/0001_init_hub.{up,down}.sql`、`internal/hub`、`internal/api`（含 470 行 E2E 测试）以及 `deploy/` 无密钥 Debian 13 amd64 Docker/systemd/Nginx 部署套件。
- **剩余收尾**：从 `openapi/v1/openapi.yaml` 生成版本化前端 API 类型供 `baas-tauri`（BAAS Raid）消费，并将 `feat/autofight-hub-v1` 合流 `main` 完成线上验证。

## 子任务清单

- [x] 设计并冻结版本化 `openapi/v1/openapi.yaml`（个人命名空间首期 + 预留组织扩展，区分草稿、不可变发布版本与公开 Hub，`8ad251c`、`d7c889e`、`ce8cb66`）
- [x] 实现无损原始轴 JSON 字节存储、项目层级、账号/PAT 认证、MySQL/Memory 仓储与 Debian 13 Docker/systemd/Nginx 部署套件（`8ad251c`、`b8bf34f`）
- [ ] 生成版本化前端 API 类型供 `baas-tauri` (BAAS Raid) 消费并将 `feat/autofight-hub-v1` 合流 `main`

## 关联节点

- **上游依赖**：[[cpp-single-binary-slim-ort]]
- **解锁下游**：[[tauri-autofight-hub-market]]、[[go-baas-runtime-orchestration]]
