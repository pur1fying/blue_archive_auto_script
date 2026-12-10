---
id: tauri-autofight-hub-market
title: AutoFight Hub 轴市场检索、导入与发布 UI
lane: BAAS Raid 前端
repo: baas-tauri
branch: origin/pur1fy_dev
owner: pur1fy
phase: STAGE 4 · V2 演进
status: blocked
priority: P2
ready: false
deps:
  - "[[go-baas-openapi-persistence]]"
  - "[[tauri-autofight-wasm-mcp]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p2
---

# AutoFight Hub 轴市场检索、导入与发布 UI

## 当前上下文与卡点

- **代码现状**：`baas-tauri` `origin/pur1fy_dev` @ `11341a3` 已完成前端预研实现：`src/features/auto-fight/api/hubClient.ts`（对接 `/api/v1/hub/search`、`/api/v1/hub/versions/:id/axis.json`、`/api/v1/projects`、`/{id}/draft`、`/{id}/versions`）、`src/features/auto-fight/hub/HubPanel.tsx` 与 `tests/autofight/hubClient.test.ts`。
- **阻塞原因**：`GO_BAAS` 正式版 OpenAPI 契约、鉴权与服务端部署尚未落地（[[go-baas-openapi-persistence]]），且本地预检依赖 [[tauri-autofight-wasm-mcp]] 解除阻塞。

## 子任务清单

- [x] 完成 Hub 检索筛选、SHA-256 完整性校验下载导入与三步发布客户端及面板 UI（`11341a3`）
- [ ] 对齐 `GO_BAAS` 正式版 OpenAPI 契约与鉴权流程（替换预研假设路径/字段）
- [ ] 与 `GO_BAAS` 服务及 `baas_afw.wasm` 本地预检端到端联调

## 关联节点

- **上游依赖**：[[go-baas-openapi-persistence]]、[[tauri-autofight-wasm-mcp]]
- **解锁下游**：无（终端/独立演进节点）
