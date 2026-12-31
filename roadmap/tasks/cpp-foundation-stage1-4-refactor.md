---
id: cpp-foundation-stage1-4-refactor
title: BAAS_Cpp 底座与四阶段全仓重构（TextUtil / Logging / CliCore / AppHost → P1 止血与瘦身）
lane: cpp自动战斗
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P1
ready: true
deps:
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-28
tags:
  - baas-roadmap
  - p1
---

# BAAS_Cpp 底座与四阶段全仓重构（TextUtil / Logging / CliCore / AppHost → P1 止血与瘦身）

## 当前上下文与卡点

- **2026-12-28 Stage 1 零破坏底座重构已合入本地 `BAAS_Cpp` `pur1fy_dev`（`cbe526e84112467692428f62263ab8e8d7b8dfb0`，领先 `origin/pur1fy_dev` 13 commits、待推送）**：
  - **合并与波次签字链**：从 `7477bb0` 起分支 `refactor/baas-stage1-foundation @ 94476e2` 经 4 波次独立只读评审全绿后，`--no-ff` 零冲突合入 `pur1fy_dev`（落于 `fd4b83b` 之上，临时 worktree 与 5 条 `refactor/baas-stage1*` 分支已清理；评审签字与阶段总结已归档至 `g0-agent-bus` `REVIEW-STAGE1-FOUNDATION-cbe526e`、`2026-12-28-baas-cpp-stage1-foundation-refactor.md`）：
    - **Wave 1A**（`a09f8d88`，`reviewer-1a` PASS）：拆分零 OpenCV 的 `BAAS_text_util`（`BAASTextUtil`/`RuntimePaths`/`BAASStringUtil`/`BAASSystemUtil` 无 Shell 参数数组进程执行器）与 `BAAS_logging`（风格 A 异步 `BAASModuleLogger`、跨零点 JSONL、非阻塞防撕裂 stderr、512 条黑匣子、Android `android_sink`），删 `src/simdutf.cpp` 与 `include/external_renderer_ipc.h`，新增 3 套单元测试；
    - **Wave 1B Track 1**（`1edf6542`，`reviewer-1b-log` PASS）：104 文件全仓原子迁移至风格 A 日志（332 处调用核验），删除旧 `BAASLogger.{h,cpp}`，剥离 `BAASConfig` 等裸指针并更新 Layer 0 边界黑名单；
    - **Wave 1B Track 2**（`6fcfbebc`，`reviewer-1b` PASS）：落地零 OpenCV/ORT/`httplib`/`simdutf`/`spdlog` 的 6 阶无异常 `BAAS_cli_core`、`constexpr` 命令树与 `BAASCliCoreTest`，由 `BAAS_APP` 与独立 `baas_workflow_check` 共享；
    - **Wave 1B Track 3**（`f9cb5176`，`reviewer-1b-host` PASS）：落地零 OpenCV/`BAAS.h` 的 RAII `BAAS_app_host`（`BAASControlChannel`/`BAASEventPublisher`/`BAASBattleControlToken`/`BAASCrashReport`/`BAASRuntimeInstanceLock`/`BAASProcessControl`）与纯只读 `BAASOcrRuntimeSettings` 及 `BAASAppHostTest`；
    - **Wave 1R**（`42635c06` + `94476e26`，`reviewer-s1` PASS）：拆分 L3 `BAAS_auto_fight_runtime` vs L4 薄入口、再删 14 个旧文件（共删 18 文件），固化 `AutoFight`/`OcrServer` 停机后确定性逆序析构与双向 `BAAS_IPC_TOKEN` 脱敏。
  - **规模与验证矩阵**：全量 diff `200 files changed, +20,865 / -63,246`（净减 **`-42,381`** 行；53 新增生产/CMake、6 新增测试、18 删除、123 重构调用方）；冻结红线（`static.json`/`global_setting.json`/`SafeQueue.h`/`android/exports.h`/oracle harness/`battle_recorder/python`）均 0 字节改动；**12/12 高危红线审计 PASS**；合并后 `pur1fy_dev @ cbe526e` `conan-windows-msvc-release-baas` **26/26 CTest PASS (100%, 29.95s)**（0 `/W3` 警告、0 `D9025`），`94476e2` 通过 Tools **1/1**、Benchmarks 干净构建、独立 `workflow_core` **8/8**（0 OpenCV / 0 `simdutf`）与 Android NDK `android-26` **9/9 (`-Wall -Wextra -fsyntax-only`, 0 warnings)**。
- **非阻断遗留与下一阶段入口**：
  - 4 份双平台 `.cpp`（`BAASControlChannel`/`BAASSystemUtil`/`BAASLogSystem`/`BAASLogSinks`）留待 Stage 3 按平台助手拆细；全量 Android `.so` 链接留待 CI 复核（本机 Conan 缺 `armv8` 预编包）；`BAAS_util`/`BAAS_legacy_util` 过渡目标待 Stage 2/3 清理。
  - 已就绪进入 **Stage 2**（集中止血已审计的 P1 崩溃、堆越界与并发缺陷）。

## 子任务清单

- [x] Stage 1 · Wave 1A：拆分零 OpenCV `BAAS_text_util`/`BAAS_logging` 与无 Shell `BAASSystemUtil`，删除 `src/simdutf.cpp` 与 `external_renderer_ipc.h`，补齐 3 套单测（`a09f8d88`，`reviewer-1a` PASS）
- [x] Stage 1 · Wave 1B：全仓迁移至风格 A 日志并删旧 `BAASLogger.{h,cpp}`（`1edf6542`）、落地零依赖 6 阶 `BAAS_cli_core`（`6fcfbebc`）与 RAII `BAAS_app_host` + 只读 `BAASOcrRuntimeSettings`（`f9cb5176`）（三轨独立 Reviewer PASS）
- [x] Stage 1 · Wave 1R & 合并：拆分 L3/L4、共删 18 旧文件净减 42,381 行、修复停机逆序 UAF 并 `--no-ff` 合入本地 `pur1fy_dev`（`cbe526e`，26/26 CTest + Tools 1/1 + 独立 Core 8/8 + NDK 9/9 + 12/12 红线全绿，`reviewer-s1` PASS）
- [ ] Stage 2 · P1 崩溃/堆越界/并发止血：修复 `fight.json:144`、`auto_fight.cpp:1067` `or_cond`、`BAASImageResource` 哨兵竞态、`BAASConnectionAttr` ACP、`BAASChronoUtil` `steady_clock`、`BAASExternalIPC`、`BAASScrcpyClient` EOF 死锁、`BAASLdopengl`/`BAASAdbUtils`、`OcrUtils::unClip()` 越界、`CrnnNet` CTC、`BAAS_Yolo_v8` 无状态化、`OrtSessionRunner` 降级 + `BAASOcrServer` 调度与 8 Updater 边界
- [ ] Stage 3 · 结构瘦身与构建卫生：`BAAS.h/.cpp` 瘦身 `BattleSession`、`AutoFight` 统一 `BattleSessionContext`、`FeatureCache` 防每帧重建与环检测、`ThreadPool` 切 `std::queue` 后删 `SafeQueue.h`、`McpServer.cpp` 拆分、`BAASConfig` 瘦身 `RunConfig` + `StaticAppCatalog`、大 `.cpp` 平台拆分、清 `/W0` 与翻 `BAAS_BUNDLE_ADB=OFF`
- [ ] Stage 4 · 锁频性能门禁与 RFC 契约升级：过 `AGENTS.md §3.4` 锁频门禁落地 OCR/YOLO 去整屏拷贝与 SIMD；经 Standard RFC 推进 `condition_runtime_evaluator`/`is_first_frame`、`fight.contract_a.v2` 继承句柄控制信道与 `action_fail_transition` 策略升级

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **关联协同**：为 [[cpp-contract-a-check-cli]]、[[cpp-authoring-wasm-mcp]]、[[cpp-single-binary-slim-ort]]、[[cpp-simd-hotpath-production]] 与 [[ai-ort-inference-runtime-opt]] 提供统一底座（`BAAS_text_util`/`BAAS_logging`/`BAAS_cli_core`/`BAAS_app_host`）与 Stage 2–4 稳定化演进
