---
id: tauri-autofight-hub-market
title: AutoFight Hub 轴市场检索、导入与发布 UI
lane: BAAS Raid 前端
repo: baas-tauri
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 4 · V2 演进
status: in_progress
priority: P2
ready: false
deps:
  - "[[go-baas-openapi-persistence]]"
  - "[[tauri-autofight-wasm-mcp]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p2
---

# AutoFight Hub 轴市场检索、导入与发布 UI

## 当前上下文与卡点

- **阻塞缓解与进展（Windows `pur1fy_dev` @ `4ff82ed`）**：在 `11341a3` 完成 `hubClient.ts` / `HubPanel.tsx` / `hubClient.test.ts` 基础上，`495e5ef` 与 `4ff82ed` 已同步调整 `hubClient.ts` 与测试，且上游 `GO_BAAS` v1 OpenAPI / Hub 服务端（`feat/autofight-hub-v1` @ `b8bf34f`）及前端 `baas_afw.wasm` 校验（`79b66cb`）均已在 Windows 本地落地。
- **剩余收尾**：待 `GO_BAAS` 生成版本化前端 API 类型并合流部署后，完成正式 OpenAPI 字段/鉴权对齐与端到端联调。

## 子任务清单

- [x] 完成 Hub 检索筛选、SHA-256 完整性校验下载导入与三步发布客户端、面板 UI 与单测更新（`11341a3`、`495e5ef`、`4ff82ed`）
- [ ] 对齐 `GO_BAAS` 正式版 OpenAPI 契约与鉴权流程（接入生成类型替换手写假设）
- [ ] 与 `GO_BAAS` 服务及 `baas_afw.wasm` 本地预检端到端联调

## 关联节点

- **上游依赖**：[[go-baas-openapi-persistence]]、[[tauri-autofight-wasm-mcp]]
- **解锁下游**：无（终端/独立演进节点）
