---
id: yolo-character-detection-dataset
title: YOLO 角色/Boss 检测数据集扩充、标注治理与黄金评测集
lane: "AI 模型与数据（YOLO / OCR）"
repo: BlueArchive-YOLO-CharacterDetection-dataset
branch: main
owner: pur1fy
phase: STAGE 1 · 底层核心
status: todo
priority: P1
ready: true
deps: []
updated: 2026-12-11
tags:
  - baas-roadmap
  - p1
---

# YOLO 角色/Boss 检测数据集扩充、标注治理与黄金评测集

## 当前上下文与卡点

- **仓库现状**：Windows 本机已检出 `D:\github\BlueArchive-YOLO-CharacterDetection-dataset`（`main` @ `973ce33`，含 `labels.yaml` 与 Hugging Face 元数据，macOS 端暂未检出）。
- **边界说明（仅 YOLO，不建 OCR 数据集）**：本数据集仓及本节点**仅面向 YOLO 角色/Boss 目标检测**；**OCR 暂时不需要构建训练数据集**（OCR 直接基于 PaddleOCR 官方预训练模型升级与推理链路优化推进，详见 [[ai-ocr-upgrade-fast-path]]）。
- **上游依赖链与现状**：当前 `BAAS_Cpp/resources.lock.json` 锁定 `pur1fying/BAAS_resource` `yolo_models-v1.0.0`（`best.onnx` / `best_fp16.onnx` / `data.yaml`），`apps/BAAS/resource/image/shared/image_info/skill_active.json` 仅含 26 名共享学生模板；构建期由 `tools/auto_fight_workflow/generate_resources.py` 按 `BAAS_Yolo_v8::_init_yaml()` 同款行序解析 `data.yaml` 嵌入类别元数据。
- **治理目标**：
  - 按 `1280×720` 无损源（`nemu`/`adb`/`uiautomator2`，禁用有损 `scrcpy`）扩充新实装学生、各期 Boss 及高难战斗帧（高遮挡、技能全屏特效、暗遮罩与镜头缩放帧）；
  - 建立「现网 `best.onnx` 半自动预标 + 人工纠偏 + 自动战斗漏检/误检难例回流」闭环；
  - 按 Boss / 关卡会话（session-level）做防数据泄漏切分，避免同局相邻帧跨入 train/val/test；
  - 固化 `data.yaml` 类别向后兼容规范（新增类别仅尾部追加、不重排既有类别 ID），并冻结离线黄金评测集（Golden Eval Set）用于后续架构升级、矩形输入与量化回归对比。

## 子任务清单

- [ ] 检出数据集仓并按 1280×720 无损规范扩充新实装学生/Boss 与高遮挡/技能特效/暗遮罩难例帧，建立基于现网模型的半自动预标与难例回流流程
- [ ] 建立按 Boss/关卡会话防数据泄漏的 train/val/test 切分规则与 `data.yaml` 类别向后兼容规范（仅追加不重排既有 ID，对齐 `BAAS_Yolo_v8::_init_yaml()` 与 `generate_resources.py`）
- [ ] 冻结 YOLO 离线黄金评测集与分场景指标基线（mAP@50、mAP@50-95、关键角色/Boss 召回率），明确不包含 OCR 数据集

## 关联节点

- **上游依赖**：无（根节点）
- **解锁下游**：[[ai-yolo-train-rect-input]]
