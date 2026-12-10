---
id: ai-model-release-bench-loop
title: BAAS_resource 模型发版锁、契约联动与跨平台精度/延迟基准回归
lane: "AI 模型与数据（YOLO / OCR）"
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 4 · V2 演进
status: todo
priority: P2
ready: false
deps:
  - "[[ai-model-quantization-slim-ort]]"
  - "[[cpp-simd-hotpath-production]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p2
---

# BAAS_resource 模型发版锁、契约联动与跨平台精度/延迟基准回归

## 当前上下文与卡点

- **发版与资源锁定**：目前 `BAAS_Cpp/resources.lock.json` 仍锁定 `yolo_models-v1.0.0` 与 `ocr_models-v1.0.0`；需要建立可复现的模型导出与量化发版流水线，向 `pur1fying/BAAS_resource` 发布附带 Model Card（输入分辨率、精度/量化方式、评测集指标与算子清单）及 SHA-256 校验值的版本包，并同步更新 `resources.lock.json`。
- **工作流契约向后兼容**：`apps/BAAS/cmake/AutoFightWorkflow.cmake` 在构建期调用 `tools/auto_fight_workflow/generate_resources.py` 生成 `WorkflowResources.cpp`（含内容哈希 `identity`、模型类别与 OCR 模型列表），由 `SchemaService.cpp`、`baas_workflow_check` 与 Contract C WASM 共同消费；模型发版须确保不破坏存量轴文件校验与跨仓资源标识。
- **跨平台基准门禁与技能槽远期探索**：依托 `apps/benchmarks/` 既有 Google Benchmark 基础设施补齐 YOLO/OCR 端到端基准，覆盖 Windows CPU/CUDA、macOS arm64、Linux x64、Android ARM 四类环境的 P50/P99 延迟、峰值内存与精度门禁；同时针对当前 `apps/BAAS/resource/image/shared/image_info/skill_active.json` 仅 26 名共享学生静态模板的维护瓶颈，远期预研轻量技能槽头像分类器或特征向量匹配。

## 子任务清单

- [ ] 建立可复现的 YOLO/OCR 导出与量化发版流水线，发布附带 Model Card 与 SHA-256 的 `pur1fying/BAAS_resource` 模型包并更新 `BAAS_Cpp/resources.lock.json`
- [ ] 重跑 `tools/auto_fight_workflow/generate_resources.py` 验证 `WorkflowResources.cpp` / `SchemaService.cpp` / WASM 对存量轴文件的向后兼容，并在 `apps/benchmarks/` 接入 Win CPU/CUDA、macOS arm64、Linux x64、Android ARM 的 P50/P99 延迟、峰值内存与精度回归门禁
- [ ] 远期预研轻量技能槽头像分类器 / 特征向量匹配方案，评估替代或补充当前 26 名共享学生静态模板库的可行性与端侧开销

## 关联节点

- **上游依赖**：[[ai-model-quantization-slim-ort]]、[[cpp-simd-hotpath-production]]
- **解锁下游**：无（终端演进节点）
