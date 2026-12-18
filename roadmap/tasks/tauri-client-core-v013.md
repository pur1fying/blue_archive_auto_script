---
id: tauri-client-core-v013
title: 多端客户端基座与核心运行时（v0.0.13）
lane: BAAS Raid 前端
repo: baas-tauri
branch: dev
owner: Kiramei
phase: STAGE 1 · 底层核心
status: done
priority: P0
ready: false
deps:
  - "[[py-headless-service-transport]]"
  - "[[py-plugin-api-v1]]"
updated: 2026-12-18
tags:
  - baas-roadmap
  - p0
---

# 多端客户端基座与核心运行时（v0.0.13）

## 当前上下文与卡点

- [#208](https://github.com/Kiramei/baas-tauri/pull/208) 已合入 `dev`（`5f35d4b`），随后通过 [#211](https://github.com/Kiramei/baas-tauri/pull/211) 合入 `main`（`44c5360`）。启动日志时间列统一为 `+HH:MM:SS.mmm`。Linux 桌面端与 Redmi K30 均按启动归档更新和运行日志，固定保留最近 10 份，每份最多 100 MB，超限从文件开头按行清理。真机验证了后端重启后续写、记录列表与分享面板。
- 测试包 `ad0a8eb` 支持并行检查 APK 与后端版本。Redmi K30 全新安装后 8 项引导检查通过，使用真机桥接验证初始化和端口变化后的截图。平板横竖屏布局已通过浏览器视口验证。
- **历史基线**：`baas-tauri` `dev` @ `246f802`、`upstream/main` @ `4894563`（2026-12-10，仅落后 `dev` 1 个提交 #188；关键提交：`eba0a7d` v0.0.13、`6135b81` #167、`d11b671` #162、`b1bf080` #170、`016e1a0` #164、`85cd1e8` #144、`0165d42` #153、`246f802` #188）。
- **核心模块**：`src/App.tsx`、`src/android/App.tsx`、`src/transport/*`、`src/pages/*`、`src-tauri/src/*`，三端基座与 Plugin API v1 前端页面均已稳定交付。

## 子任务清单

- [x] Desktop/Android/WebUI 三端构建与 WS/Pipe/SHM 传输层（桌面默认 WS）稳定化
- [x] 托盘关闭策略、白屏修复、配置切换日志跟随、按配置档自启动与 Setup 客户端更新，适配 Android 的 APK 检查及平板布局，支持桌面和 Android 的启动日志归档
- [x] Android 横屏侧栏运行控制、Android 17 虚拟显示输入适配与制约解除决战赛季状态展示
- [x] Plugin API v1 前端管理页、结果视图与首页快捷布局

## 关联节点

- **上游依赖**：[[py-headless-service-transport]]、[[py-plugin-api-v1]]
- **解锁下游**：[[tauri-autofight-workbench]]、[[py-shop-catalog-review]]
