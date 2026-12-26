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
updated: 2026-12-26
tags:
  - baas-roadmap
  - p1
---

# YOLO 模型迭代训练（架构升级、16:9 矩形输入与 QAT 预研）

## 当前上下文与卡点

- **2026-12-26 训练、Slurm 编排与量化规范归档（`baas-tauri` `pur1fy_dev` `docs/content/docs/{zh,en}/reference/yolo-training.mdx` + `AGENTS.md`）**：固化两轮双轨模型矩阵——轨道 A（全角色生产 `640×384`）第 1 轮直跑 `YOLO26n/s`（原生 `end2end=True`）+ `YOLO11s`（叠条/密集重叠对照）+ 同权重 `640×640` vs `640×384` A/B 验证，第 2 轮看远景/血条短板加测 `YOLO26n-p2/s-p2` 与 `0.5 CIoU + 0.5 NWD`；轨道 B（标注器 `0: student [+ 1: stu_h_bar]`）第 1 轮直跑 `YOLO26m + YOLO26m-p2`，第 2 轮按需加测 `YOLO12m` / `RT-DETR-l`（冷启动期临时以 `YOLOE-26m` Visual Prompt 离线对标）。同步确立 ModelScope `Pur1fy/BAAS-Dataset` 锁定拉取与 Stage 0 自动完整性校验 + 四图抽样可视化留档（自动生成供随时查阅，不强制阻塞等待人工签收）、2.5D 双轨增强配方（保色相+乘法 EX 暗屏 vs 强 HSV/灰度/通道重排脱敏）、Slurm 5 阶段流水线（`n/s` 1 卡 Job Array 优于小模型 DDP、`$SLURM_TMPDIR` 防 NFS IOPS、CPU/GPU 分区错峰、`USR1` 抢占续训、不可变 `RunSpec`）、Loss 曲线自动诊断与 6 种量化方式横评（对齐 `BAAS_Cpp/tools/quantization/` 与 Slim ORT 算子 diff）。
- **代码与模型现状**：`BAAS_Cpp/resources.lock.json` 当前锁定 `yolo_models-v1.0.0`（`best.onnx` / `best_fp16.onnx` / `data.yaml`）；`src/yolo/BAAS_yolo.cpp`（L48–83、L113–118）与 `include/yolo/BAAS_yolo.h`（L96–97）默认使用正方形 `640×640` 输入，将 `1280×720`（16:9）战斗画面等比缩放至 `640×360` 后上下/底部补黑边填充至 `640×640`，导致约 **44% 有效像素与前向算力被黑边浪费**（且 `preprocess_input_image` 隐含 `img_size.first == img_size.second` 正方形假设）。
- **模型演进方向**：
  - 在冻结的 YOLO 离线黄金评测集上按两轮矩阵系统评估 `YOLO26n/s`（`end2end=True`）+ `YOLO11s`（叠条/密集对照）及第 2 轮 `YOLO26n-p2/s-p2` 架构收益，并权衡「单一全量模型」与「按 Boss 分域轻量模型」在精度、体积与维护复杂度间的取舍；
  - 训练并导出适配 16:9 战斗画面的矩形输入 ONNX（如 `640×384`，`H=384, W=640`，32 步长对齐），大幅削减无效像素计算与锚点数量；
  - 提前预研 INT8 量化友好训练配方（QAT 量化感知训练或知识蒸馏回退方案），避免下游 PTQ 阶段在定位回归头/小目标学生上出现显著精度掉点；
  - **双轨训练架构（生产细粒度识别 vs 离线预标注粗分类定位器，规范见 `baas-tauri` `yolo-dataset-rules.mdx` §8）**：严禁在生产多类模型内叠标 `person`/`student` 超类（规避 TAL 单 GT `one_hot` 冲突与 `BAAS_Yolo_v8` 逐 Anchor `minMaxLoc` 吞噬具体角色）；基于同一份 `.mcap + labels.pb` 真源派生导出独立离线粗定位训练集（SchaleDB 学生白名单零长尾门槛合并为 `0: student`，全血条齐备批次可选联合 `1: stu_h_bar`，显式排除 Boss/T.S. 载具与局部漏标帧），采用 `640×384` + 强化 HSV 色彩脱敏增强（联合血条时叠加 `0.5 CIoU + 0.5 NWD` 损失）单独训练，在 **Unseen-Student Holdout** 未见角色留出集上验收召回率/IoU 并仅离线反哺 `YoloModelManager` `tier_b`（不入 `BAAS_Cpp/resources.lock.json`）；
  - 校验导出产物及 `data.yaml` 与 `tools/auto_fight_workflow/generate_resources.py`（L24–38 `classes_from_yaml`、L89–99 模型注册校验）及构建期生成的 `WorkflowResources.cpp` 完全兼容。

## 子任务清单

- [ ] 在 YOLO 离线黄金评测集上对比 YOLOv8n/s 与 YOLO11n/s，完成单全量模型 vs Boss 分域模型权衡并敲定候选主干架构
- [ ] 完成 16:9 矩形输入（如 `640×384`）训练与 ONNX 导出，并预研 QAT / 蒸馏回退配方为下游 INT8 量化保底
- [ ] 训练并迭代离线预标注专用粗分类定位模型（`640×384` + 强 HSV 脱敏增强，`0: student` 与条件联合 `1: stu_h_bar`，与生产细粒度模型双轨解耦），在 Unseen-Student Holdout 未见角色留出集上验收召回率/IoU 并反哺 `YoloModelManager` `tier_b`
- [ ] 验证新模型 `data.yaml` 与输出张量排布兼容 `tools/auto_fight_workflow/generate_resources.py` 及构建期生成 `WorkflowResources.cpp`（不破坏存量轴文件角色名）

## 关联节点

- **上游依赖**：[[yolo-character-detection-dataset]]、[[cpp-arch-workflow-core]]
- **解锁下游**：[[ai-model-quantization-slim-ort]]
