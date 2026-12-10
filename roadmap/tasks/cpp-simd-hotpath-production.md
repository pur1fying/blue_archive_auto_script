---
id: cpp-simd-hotpath-production
title: 自动战斗识别热路径 SIMD 向量化落地（SkillName / NMS / RGB）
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

# 自动战斗识别热路径 SIMD 向量化落地（SkillName / NMS / RGB）

## 当前上下文与卡点

- **代码现状**：`BAAS_Cpp` `pur1fy_dev` (`a6d59df`) 已建立 Google Benchmark 套件 `apps/benchmarks/skill_name/{SkillMatchCandidates.h/.cpp,SkillMatchSimdAvx2.cpp,baas_skill_name_benchmark.cpp}` 与 `apps/benchmarks/nms/baas_nms_benchmark.cpp`。
- **当前缺口**：生产源码 `src/` 与 `apps/BAAS/src/` 当前接入 0 处自定义 SIMD intrinsics（仅使用默认 OpenCV/ORT/`simdutf`），需将验证收益的向量化实现按运行时分发合入生产路径并保持标量回退等价性。

## 子任务清单

- [x] 建立锁频 Google Benchmark 套件与 AVX2 `SkillMatchCandidates` / NMS 基准对照（`a6d59df`）
- [ ] 将验证收益的运行时分发 SIMD / OpenCV HAL 向量化合入 `SkillNameUpdater`、`BAASImageNms` 及 RGB 滤波生产路径（保留标量回退与等价单测）

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **解锁下游**：[[ai-model-release-bench-loop]]
