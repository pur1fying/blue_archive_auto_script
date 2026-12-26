---
id: baas-wiki-autofight-updater-docs
title: 总力战/BAAS_Cpp/双 SHA 更新器文档合流与旧版自动战斗文档迁移
lane: "tauri 更新器 & 文档站"
repo: baas-tauri
branch: pur1fy_dev / codex/docs-reference-sync / codex/baas-app-cli-docs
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
updated: 2026-12-27
tags:
  - baas-roadmap
  - p1
---

# 总力战/BAAS_Cpp/双 SHA 更新器文档合流与旧版自动战斗文档迁移

## 当前上下文与卡点

- **2026-12-27 中英文武器标注口径与高危防呆条款 1:1 同步提交 `pur1fy_dev`（`8ff53e79`，待推送）**：基于 741 帧人工真值实证与正式拍板，中英文 1:1 同步更新 `docs/content/docs/{zh,en}/reference/{yolo-dataset-rules,yolo-training,battle-recorder}.mdx`（6 文件）：明确学生身体框包含可见手持武器与伸出枪管，严格排除血条、UI 表情气泡、伤害数字、地面投影、枪火/技能粒子与邻近队友，并补充多人重叠/UI 气泡贴边/强光 `DEL` 防呆要点；全站 `docs/content/docs/**/*.mdx` 零残留旧「不含长枪管」表述，与 `BAAS_Cpp@7477bb0` 口径一致（`REVIEW-G0-ANNOTATOR-8ff53e79-7477bb0` PASS）。
- **2026-12-27 费用识别契约、标注工作流与独立 `cost_benchmark/` 评测集双语文档提交 `pur1fy_dev`（`2afc5b14`，待推送）**：在 `baas-tauri` `pur1fy_dev` 中英文 1:1 同步更新 `auto-fight-dev.mdx`（新增 `CostUpdater` 三阶段算法契约、`normal`/`infinite_assault` ROI 与 `cost_mask` 规格及 `Pur1fy/BAAS-Dataset` 独立 `cost_benchmark/samples/` 3,456 帧基线与 29 条负费用难例）、`yolo-dataset-rules.mdx`（明确 `cost_benchmark/` 与 27 局 `battle_recordings/` 物理隔离）和 `battle-recorder.mdx`（补充标注器工作流及 `McapBattleSample` 消费 `cost_benchmark/samples/` 入口），执行 `npm.cmd run build:next` 通过 `229/229` 静态页面构建（`226` 路由），本地已提交 `2afc5b14`（未推送）；同时补齐魔搭仓 `README.md`、`battle_recordings/README.md`、`cost_benchmark/README.md` 与 `AGENTS.md`。
- **2026-12-26 YOLO 训练、Slurm 编排与量化规范归档**：在 `baas-tauri` `pur1fy_dev`（基于 `cf2bfdf5`）中英文 1:1 新增 `docs/content/docs/{zh,en}/reference/yolo-training.mdx`、注册双语 `reference/meta.json`、补充 `yolo-dataset-rules.mdx` 互链，并同步写入 `baas-tauri/AGENTS.md`（覆盖双轨两轮模型矩阵、`640×384` 输入优化与几何对齐、ModelScope Stage 0 自动完整性校验与四图抽样可视化留档（不强制等待人工签收）、2.5D 双轨数据增强、Slurm 多卡调度、6 种量化方式与 Slim ORT 审计、Loss 诊断及 G0–G5 发布门禁）；清 `.next`/`.source` 后执行 `npm.cmd run build:next` 通过 `229/229` 静态页面构建（`226` 路由），未推送。
- **2026-12-26 双目标校准**。基于 `baas-tauri@cf2bfdf5` 的 `pur1fy_dev` 本地改动同步中英文 `battle-recorder.mdx` 和 `yolo-dataset-rules.mdx`，静态构建 226 页通过，未推送。

- **总力战中英文档精简同步（2026-12-23，`pur1fy_dev` @ `7c56ebd`，Ref [Kiramei/baas-tauri#244](https://github.com/Kiramei/baas-tauri/issues/244)）**：更新 `docs/content/docs/{zh,en}/features/combat.mdx`，同步精简后的 7 项总力战用户配置（默认留票 `3`、移除 `Formation`/`AutoFight`/`EnableSweep`）、执行流程与固定 1–4 队车轮战、统一国际服列表参数（`134 px` / `600` / `y <= 588`）、国际服 `19:00 UTC` 日切与 60 天防误读上限，并提交前端适配 Issue #244。
- **BAAS_APP CLI（2026-12-17）**：在 `pur1fy_dev`（`5090903`）基础上创建 `codex/baas-app-cli-docs`，新增 `docs/content/docs/{zh,en}/reference/baas-app-cli.mdx` 与双语导航，在 Python、C++ 和 Tauri 三仓的 `AGENTS.md` 中列出命令树与规范入口。用 `BAAS_Cpp`（`ba3233f`）Windows 测试包核对 `version`、`info`、分层帮助现状与 `check`。教程轴、空对象 `{}`、缺少输入分别退出 `0`、`2`、`1`。`bun run build` 生成 223 个静态页面，5 个文档测试文件共 26 项通过。已核验中英文示例与链接、导出页及搜索索引。此次仅更新文档，未调整 CLI 行为或发布。
- **代码现状（Windows `pur1fy_dev` @ `1a669db`；纯文档 PR 分支 `codex/docs-reference-sync` @ `dba7801`）**：在 `59e46e7`..`7979c4a` 首批 12 份中英文档基础上，已提交 `1269e6e`（术语与四通道）、`afb3959`（`roadmap/` 规则与 `backend-repo-conventions.mdx`/`development.mdx`）、`5d09add`（严禁跨服复制模板红线 `auto-fight-dev.mdx`/`backend-development.mdx`）及 `1a669db`（`ScreenshotFrame`/`FramePool`、Slim ORT 体积汇总与普适效率门禁 `cpp-architecture.mdx`/`performance.mdx`），并已基于最新 `upstream/dev`（`246f802`）维护纯文档 PR 分支 `codex/docs-reference-sync`；**2026-12-20 本地提交 `dba7801` 归档中英文独立参考页 `docs/content/docs/{zh,en}/reference/icon-matcher.mdx`（含 7 张脱敏校验配图、双语 `meta.json` 注册、2026-12-19 89 图盲测基线及 `auto-fight-dev.mdx` 斜切平行四边形暗卡判据与零偏差标定红旗项），清 `.next` 后执行 `npm.cmd run build:next` 通过 `223/223` 静态页面构建**（待推送并提 PR 至 `Kiramei/baas-tauri:dev`）。
- **战斗数据录制器与 ROS 2 MCAP 构建/使用指南（2026-12-24，`pur1fy_dev` @ `cf2bfdf`，对应 `BAAS_Cpp` `22982e5`）**：中英文 1:1 新增 `docs/content/docs/{zh,en}/reference/battle-recorder.mdx`，同步注册双语 `reference/meta.json` 并在 `auto-fight-dev.mdx` 增加双向入口，涵盖零传递依赖私有 Conan 配方（`baas-mcap/2.2.0` + `baas-protobuf/3.21.12` + 手写 CDR1）、`conan-windows-msvc-release-tools` 隔离构建、`baas_battle_collector`/`--pack-png-sample`/`--recover`/`baas_screenshot_bench` CLI 用法、MCAP+Protobuf3 契约与 Python O(1) `mmap`/YOLO 导出流程；清 `.next` 后执行 `npm.cmd run build:next` 通过 `226/226` 静态页面构建。
- **剩余缺口**：`dev` 上 `docs/content/docs/zh/reference/updater-internals.mdx` 尚未记录 `environment/baas_cpp` / 双 SHA / `bin-android`；且 `blue_archive_auto_script/docs/develop_doc/script/` 仍遗留 14 篇旧版 `auto_fight_*.md` 及 `baas_yolo_detection.md` 待依据当前 `BAAS_Cpp` 权威源码重写迁移至 `baas.wiki`。

## 子任务清单

- [x] 同步双目标校准、联合预览和逐框核验的中英文录制器及标注规则文档
- [x] 编写总力战三模式与跨赛季调度、C++ 四层架构、性能基准及跨仓规范/路线图中英文档（`pur1fy_dev`: `59e46e7`..`1a669db`）
- [x] 补充 BAAS_APP CLI 中英设计规范、命令树和三仓开发指南索引，区分既有进程契约与设计建议
- [x] 归档共享图标匹配引擎与自动编队中英文参考页（`reference/icon-matcher.mdx` + 7 张脱敏配图）并在 `auto-fight-dev.mdx` 补充斜切暗卡与零偏差子像素标定红旗项（`codex/docs-reference-sync` @ `dba7801`，`npm.cmd run build:next` 223/223 静态页通过）
- [ ] 与最新 `upstream/dev` 的 `docs/evidence/updater-source-audit.json` 对齐并合流上述文档
- [ ] 在 [[tauri-updater-cpp-dual-sha]] 合流后更新 `updater-internals.mdx`、`setup-toml.mdx` 与审计锁文件
- [ ] 依据 `BAAS_Cpp` 权威源码完成旧版 14 篇 `auto_fight_*.md` 与 AutoFight 工作台用户文档的迁移/编写

## 关联节点

- **上游依赖**：[[baas-wiki-infra-batch1]]、[[tauri-updater-cpp-dual-sha]]、[[tauri-autofight-workbench]]、[[cpp-single-binary-slim-ort]]
- **解锁下游**：无（终端/独立演进节点）
