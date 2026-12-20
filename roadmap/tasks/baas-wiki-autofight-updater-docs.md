---
id: baas-wiki-autofight-updater-docs
title: 总力战/BAAS_Cpp/双 SHA 更新器文档合流与旧版自动战斗文档迁移
lane: "tauri 更新器 & 文档站"
repo: baas-tauri
branch: codex/baas-app-cli-docs
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: in_progress
priority: P1
ready: false
deps:
  - "[[baas-wiki-infra-batch1]]"
  - "[[tauri-updater-cpp-dual-sha]]"
  - "[[tauri-autofight-workbench]]"
  - "[[cpp-single-binary-slim-ort]]"
updated: 2026-12-20
tags:
  - baas-roadmap
  - p1
---

# 总力战/BAAS_Cpp/双 SHA 更新器文档合流与旧版自动战斗文档迁移

## 当前上下文与卡点

- **BAAS_APP CLI（2026-12-17）**：在 `pur1fy_dev`（`5090903`）基础上创建 `codex/baas-app-cli-docs`，新增 `docs/content/docs/{zh,en}/reference/baas-app-cli.mdx` 与双语导航，在 Python、C++ 和 Tauri 三仓的 `AGENTS.md` 中列出命令树与规范入口。用 `BAAS_Cpp`（`ba3233f`）Windows 测试包核对 `version`、`info`、分层帮助现状与 `check`。教程轴、空对象 `{}`、缺少输入分别退出 `0`、`2`、`1`。`bun run build` 生成 223 个静态页面，5 个文档测试文件共 26 项通过。已核验中英文示例与链接、导出页及搜索索引。此次仅更新文档，未调整 CLI 行为或发布。
- **代码现状（Windows `pur1fy_dev` @ `1a669db`；纯文档 PR 分支 `codex/docs-reference-sync` @ `1b60757` + 本地待提交图标匹配归档）**：在 `59e46e7`..`7979c4a` 首批 12 份中英文档基础上，已提交 `1269e6e`（术语与四通道）、`afb3959`（`roadmap/` 规则与 `backend-repo-conventions.mdx`/`development.mdx`）、`5d09add`（严禁跨服复制模板红线 `auto-fight-dev.mdx`/`backend-development.mdx`）及 `1a669db`（`ScreenshotFrame`/`FramePool`、Slim ORT 体积汇总与普适效率门禁 `cpp-architecture.mdx`/`performance.mdx`），并已基于最新 `upstream/dev`（`246f802`）创建干净的纯文档 PR 分支 `codex/docs-reference-sync`（12 commits、18 个 `docs/` 文件、不含 `AGENTS.md` 或前端代码）；2026-12-12 补充新增图标/头像 UI 标定 Debug 报告规范至中英文 `auto-fight-dev.mdx`；**2026-12-20 归档中英文独立参考页 `docs/content/docs/{zh,en}/reference/icon-matcher.mdx`（含 7 张脱敏校验配图、双语 `meta.json` 注册及 `auto-fight-dev.mdx` 零偏差标定红旗项与跨页链接），清 `.next` 后执行 `npm.cmd run build:next` 通过 `223/223` 静态页面构建**（待与同分支未提交改动统一审校提交并提 PR 至 `Kiramei/baas-tauri:dev`）。
- **剩余缺口**：`dev` 上 `docs/content/docs/zh/reference/updater-internals.mdx` 尚未记录 `environment/baas_cpp` / 双 SHA / `bin-android`；且 `blue_archive_auto_script/docs/develop_doc/script/` 仍遗留 14 篇旧版 `auto_fight_*.md` 及 `baas_yolo_detection.md` 待依据当前 `BAAS_Cpp` 权威源码重写迁移至 `baas.wiki`。

## 子任务清单

- [x] 编写总力战三模式与跨赛季调度、C++ 四层架构、性能基准及跨仓规范/路线图中英文档（`pur1fy_dev`: `59e46e7`..`1a669db`）
- [x] 补充 BAAS_APP CLI 中英设计规范、命令树和三仓开发指南索引，区分既有进程契约与设计建议
- [x] 归档共享图标匹配引擎与自动编队中英文参考页（`reference/icon-matcher.mdx` + 7 张脱敏配图）并在 `auto-fight-dev.mdx` 补充零偏差子像素标定红旗项（`npm.cmd run build:next` 223/223 静态页通过）
- [ ] 与最新 `upstream/dev` 的 `docs/evidence/updater-source-audit.json` 对齐并合流上述文档
- [ ] 在 [[tauri-updater-cpp-dual-sha]] 合流后更新 `updater-internals.mdx`、`setup-toml.mdx` 与审计锁文件
- [ ] 依据 `BAAS_Cpp` 权威源码完成旧版 14 篇 `auto_fight_*.md` 与 AutoFight 工作台用户文档的迁移/编写

## 关联节点

- **上游依赖**：[[baas-wiki-infra-batch1]]、[[tauri-updater-cpp-dual-sha]]、[[tauri-autofight-workbench]]、[[cpp-single-binary-slim-ort]]
- **解锁下游**：无（终端/独立演进节点）
