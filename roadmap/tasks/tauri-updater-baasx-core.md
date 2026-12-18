---
id: tauri-updater-baasx-core
title: Rust 更新器统一源校验、baasx-cli (0.1.8) 与多平台发版管线
lane: "tauri 更新器 & 文档站"
repo: baas-tauri
branch: dev / codex/winget-stable-releases
owner: Kiramei
phase: STAGE 1 · 底层核心
status: done
priority: P0
ready: false
deps:
  - "[[py-headless-service-transport]]"
updated: 2026-12-18
tags:
  - baas-roadmap
  - p0
---

# Rust 更新器统一源校验、baasx-cli (0.1.8) 与多平台发版管线

## 当前上下文与卡点

- [PR #218](https://github.com/Kiramei/baas-tauri/pull/218)（`229f2c59`，待合入 `dev`）允许 0.x 正式版和 post 版本在 CNB 同步成功后进入 WinGet 流程，仍跳过 RC 并检查包注册状态。已验证常规和恢复发布条件，未触发实际发布。
- baasx 工作台和独立命令的固定目录启动日志已通过 [#208](https://github.com/Kiramei/baas-tauri/pull/208) 合入 `dev`，并通过 [#211](https://github.com/Kiramei/baas-tauri/pull/211) 合入 `main`（`44c5360`）。更新和后端输出共用相对时间，终端限流期间仍记录完整行。已通过 10 份轮换、100 MB 裁剪、脱敏、Node 和 Linux 独立包测试。
- **历史基线**：`baas-tauri` `dev` @ `246f802` / `upstream/main` @ `4894563`（`0e9249e` #173 `backend_source.rs`、`590c7b5` #179、`a0ea8c0` #180、`efeac45` #186 `baasx-cli 0.1.8`、`ead6a75` #176 QQ 通知、`4f9b6c1` #151 macOS DMG、`e9e81b1` #120 旧版迁移）。
- **核心目录**：`crates/baas-updater/`、`crates/baasx-runtime/`、`baasx/`。

## 子任务清单

- [x] `crates/baas-updater` 统一桌面脚本检查与安装来源（`backend_source.rs`）、镜像失败分类与更新前托管进程退出校验
- [x] `baasx-cli` 0.1.8 npm 发布、交互工作台会话、自更新链路与启动日志归档
- [x] Windows Portable / macOS DMG / Linux AppImage / Docker WebUI ARM64、WinGet 发布规则与 CNB QQ 发版通知

## 关联节点

- **上游依赖**：[[py-headless-service-transport]]
- **解锁下游**：[[tauri-updater-cpp-dual-sha]]
