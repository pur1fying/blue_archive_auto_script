---
id: cpp-simd-hotpath-production
title: 自动战斗识别热路径 SIMD 向量化落地（SkillName / NMS / RGB / Nemu）
lane: cpp自动战斗
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 4 · V2 演进
status: in_progress
priority: P2
ready: true
deps:
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p2
---

# 自动战斗识别热路径 SIMD 向量化落地（SkillName / NMS / RGB / Nemu）

## 当前上下文与卡点

- **代码现状**：`BAAS_Cpp` `pur1fy_dev`（`a6d59df` 建立 SkillName / NMS 锁频基准；`1bbc4dc` 固化 `AGENTS.md` 帧与锁频门禁；`f39c1ca` 落地实现）已将首条运行时分发 SIMD/AVX2 生产热路径与统一帧模型（Plan B `ScreenshotFrame`/`FramePool`）合入核心源码：
  - 新增 Layer 1 `ScreenshotFrame`/`FramePool`（原生高分 `native()` + `std::call_once` 池化懒生成 `canonical_1280()`，720p 零拷贝），打通 Nemu / LDOpenGL / Scrcpy / Adb 四大后端、`BAAS`、`Feature` 与 `AutoFight` 全部 Updater，消除每帧整帧 `.clone()` 与 `MatchTemplateFeature` 重复 `resize`；
  - 新增 Layer 2 `NemuPixelConvert`（单遍融合底向上 RGBA → 顶向下 BGR + 垂直翻转，运行时分发 `AVX2 / OpenCV SIMD128 / Scalar`，独立 `/arch:AVX2` 编译单元），同步完成 `BAASNemu` RAII/Unicode DLL/MuMu 15/`weak_ptr` 缓存/`ipc_mtx_`/高分辨率等待计时器及 `MuMu_serial2instance_id` `±2` 端口修复，以及 `FilterRGBMatchTemplateFeature` 非黑掩码与均值预计算缓存；
  - 已通过 `conan-windows-msvc-release-baas` 15/15 全量 CTest（零警告）与 AMD Ryzen 9 9950X 锁频（4300 MHz Base、Boost OFF、DDR5-4800 双通道、单核绑核 0、`Repetitions=10`、随机交错）`baas_nemu_convert_benchmark` 前后对照验证（全项 Mann-Whitney U `p = 1.57e-04`）：720p Hot `584.35 → 72.73 us`（**8.03×**）、720p Cold `633.64 → 287.25 us`（**2.21×**）、1080p Hot `1146.24 → 171.85 us`（**6.67×**）、1080p Cold `1332.19 → 553.11 us`（**2.41×**）、1080p×4 Feature Plan B `36174.88 → 5148.66 us`（**7.03×**，720p 零拷贝 `0.06 us`）、FilterRGB 预计算 `25.74 → 12.55 us`（**2.05×**）。
- **剩余缺口**：`SkillNameUpdater` 与 `BAASImageNms` 生产路径尚未接入 `apps/benchmarks/skill_name/` 与 `nms/` 已验证收益的运行时分发 SIMD 实现；`f39c1ca` 待推送并随 `pur1fy_dev` 合流 `main` 后在真机 MuMu 模拟器复核。

## 子任务清单

- [x] 建立锁频 Google Benchmark 套件与 AVX2 `SkillMatchCandidates` / NMS 基准对照（`a6d59df`）
- [x] 落地统一 `ScreenshotFrame`/`FramePool`（Plan B）、Nemu 运行时分发 AVX2/SIMD128 融合像素转换与 `FilterRGBMatchTemplateFeature` 预计算缓存，并通过 15/15 CTest 与锁频前后对比基准（`baas_nemu_convert_benchmark` 2.05×–8.03×，`pur1fy_dev`: `1bbc4dc` / `f39c1ca`）
- [ ] 将验证收益的运行时分发 SIMD / OpenCV HAL 向量化合入 `SkillNameUpdater` 与 `BAASImageNms` 生产路径（保留标量回退、等价单测与锁频前后对比）

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **解锁下游**：[[ai-model-release-bench-loop]]
