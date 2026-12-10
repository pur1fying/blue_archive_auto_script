---
id: ai-ocr-upgrade-fast-path
title: OCR 现成模型升级（PP-OCRv4/v5）与战斗数字直连单行 Rec 快速通道
lane: "AI 模型与数据（YOLO / OCR）"
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: todo
priority: P1
ready: true
deps:
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p1
---

# OCR 现成模型升级（PP-OCRv4/v5）与战斗数字直连单行 Rec 快速通道

## 当前上下文与卡点

- **明确约束（不自建 OCR 数据集）**：**OCR 暂时不需要构建训练数据集**；本节点不涉及 OCR 采集标注或从头微调，全部工作基于 PaddleOCR 官方现成预训练权重升级与 `BAAS_Cpp` 推理链路裁剪优化完成，回归验证直接依托现有 `ocr_test_images`（`resources.lock.json` `ocr-test-images-v1.0.0`）与 `ocr_models/test_images/`。
- **代码与模型现状**：
  - `BAAS_Cpp/resource/static.json`（L119–162 `ocr_model_name`）中当前**仅 `zh-cn` 使用 PP-OCRv4**（`ch_PP-OCRv4_det_infer.onnx` + `rec_ch_PP-OCRv4_infer.onnx`），其余 `zh-tw`、`ja-jp`、`en-us`、`ko-kr`、`ru-ru`（及 `zh-cn_v3`）仍停留在 PP-OCRv3，且所有语种均强绑定 `ch_ppocr_mobile_v2.0_cls_infer.onnx`；
  - 自动战斗内 `BossHealth`、`BattleTime`、`Skill.slot.cost_ocr`（`static.json` L22–57）均指定 `en-us` 对固定裁切纯数字/时间小框做识别；尽管 `BossHealthUpdater.cpp`、`BattleTimeUpdater.cpp`、`SkillCostUpdater.cpp` 推理期调用 `BAASOCR::ocr_for_single_line`（`src/ocr/OcrLite.cpp` L244–268 直调 `CrnnNet`），但初始化期 `BAASOCR::init_single_locked`（`src/ocr/BAASOCR.cpp` L176–207）仍无条件加载全套 `DbNet` + `AngleNet` + `CrnnNet`，造成自动战斗场景多余的 Det/Cls 模型加载与内存开销，且缺少专用 Rec-only 懒加载与轻量单行数字快速通道；
  - 通用检测识别路径 `OcrLite::detect` / `detect_padded`（`include/ocr/OcrLite.h` L97 `const bool doAngle = true`、`src/ocr/OcrLite.cpp` L315–332）始终执行 `AngleNet`（`ch_ppocr_mobile_v2.0_cls_infer.onnx`），在横屏固定 UI 场景下存在可跳过开销；任何改造须保持 Android `libBAAS_ocr_server.so` 协议边界兼容（参见 [[cpp-ocr-server-frozen-boundary]]）。

## 子任务清单

- [ ] 将 `zh-tw`/`ja-jp`/`en-us`/`ko-kr`/`ru-ru` 现成预训练权重由 PP-OCRv3 升级评估至官方 PP-OCRv4/v5 ONNX，使用现有 `ocr_test_images` 与 `ocr_models/test_images/` 完成多语精度与延迟对比（不建 OCR 数据集）
- [ ] 在 `src/ocr/BAASOCR.cpp` 与 `OcrLite.cpp` 为自动战斗 `BossHealth`/`BattleTime`/`Skill.slot.cost_ocr` 增加 Rec-only 按需初始化与直连单行数字 Rec 快速通道（免加载 Det/Cls、固定数字候选集优化）
- [ ] 评估在横屏游戏 UI 通用 `OcrLite::detect` 链路下可选跳过 `ch_ppocr_mobile_v2.0_cls_infer.onnx`（使 `doAngle` 可配置并懒加载 `AngleNet`），确保兼容 Android `libBAAS_ocr_server.so` 协议边界

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **解锁下游**：[[ai-model-quantization-slim-ort]]
