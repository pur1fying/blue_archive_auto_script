---
id: ai-yolo-train-rect-input
title: YOLO 模型迭代训练（架构升级、16:9 矩形输入与 QAT 预研）
lane: "AI 模型与数据（YOLO / OCR）"
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: todo
priority: P1
ready: false
deps:
  - "[[yolo-character-detection-dataset]]"
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p1
---

# YOLO 模型迭代训练（架构升级、16:9 矩形输入与 QAT 预研）

## 当前上下文与卡点

- **代码与模型现状**：`BAAS_Cpp/resources.lock.json` 当前锁定 `yolo_models-v1.0.0`（`best.onnx` / `best_fp16.onnx` / `data.yaml`）；`src/yolo/BAAS_yolo.cpp`（L48–83、L113–118）与 `include/yolo/BAAS_yolo.h`（L96–97）默认使用正方形 `640×640` 输入，将 `1280×720`（16:9）战斗画面等比缩放至 `640×360` 后上下/底部补黑边填充至 `640×640`，导致约 **44% 有效像素与前向算力被黑边浪费**（且 `preprocess_input_image` 隐含 `img_size.first == img_size.second` 正方形假设）。
- **模型演进方向**：
  - 在冻结的 YOLO 离线黄金评测集上系统评估 `YOLOv8n/s` → `YOLO11n/s` 架构收益，并权衡「单一全量模型」与「按 Boss 分域轻量模型」在精度、体积与维护复杂度间的取舍；
  - 训练并导出适配 16:9 战斗画面的矩形输入 ONNX（如 `640×384`，`H=384, W=640`，32 步长对齐），大幅削减无效像素计算与锚点数量；
  - 提前预研 INT8 量化友好训练配方（QAT 量化感知训练或知识蒸馏回退方案），避免下游 PTQ 阶段在定位回归头/小目标学生上出现显著精度掉点；
  - 校验导出产物及 `data.yaml` 与 `tools/auto_fight_workflow/generate_resources.py`（L24–38 `classes_from_yaml`、L89–99 模型注册校验）及构建期生成的 `WorkflowResources.cpp` 完全兼容。

## 子任务清单

- [ ] 在 YOLO 离线黄金评测集上对比 YOLOv8n/s 与 YOLO11n/s，完成单全量模型 vs Boss 分域模型权衡并敲定候选主干架构
- [ ] 完成 16:9 矩形输入（如 `640×384`）训练与 ONNX 导出，并预研 QAT / 蒸馏回退配方为下游 INT8 量化保底
- [ ] 验证新模型 `data.yaml` 与输出张量排布兼容 `tools/auto_fight_workflow/generate_resources.py` 及构建期生成 `WorkflowResources.cpp`（不破坏存量轴文件角色名）

## 关联节点

- **上游依赖**：[[yolo-character-detection-dataset]]、[[cpp-arch-workflow-core]]
- **解锁下游**：[[ai-model-quantization-slim-ort]]
