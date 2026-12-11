---
id: ai-model-quantization-slim-ort
title: YOLO/OCR 模型量化（INT8·FP16）与 Slim ORT 算子/引擎适配
lane: "AI 模型与数据（YOLO / OCR）"
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: todo
priority: P1
ready: false
deps:
  - "[[ai-yolo-train-rect-input]]"
  - "[[ai-ocr-upgrade-fast-path]]"
  - "[[ai-ort-inference-runtime-opt]]"
  - "[[cpp-single-binary-slim-ort]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p1
---

# YOLO/OCR 模型量化（INT8·FP16）与 Slim ORT 算子/引擎适配

## 当前上下文与卡点

- **Slim ORT 算子、类型与版本性能代差**：`BAAS_Cpp/deploy/conan/recipes/baas-onnxruntime/required_operators.config`（由 `deploy/conan/scripts/generate_ort_ops_config.py` 扫描现网 12 个模型生成）L19 当前声明 `!globally_allowed_types;MLFloat16,bool,float,int32_t,int64_t,uint8_t`，**缺少 `int8_t`**，且算子白名单不含 `QuantizeLinear`、`DequantizeLinear`、`QLinearConv`、`ConvInteger` 等 INT8/QDQ 算子；同时 2026-12-11 `i7-14700F` 实测当前随仓 ORT `1.22.0`（对应 `1.22.1-slim1`）CPU 推理较上游 ORT `1.27.0` 慢 **`11%–24%`**（`yolov8n 640 4T`: `25.62 → 21.15 ms`，`rec_en_hp 4T`: `23.92 → 18.23 ms`）。上线任意 INT8/QDQ 模型前须重跑算子扫描，并经 `.github/workflows/build_slim_onnxruntime.yaml` 同步评估升级上游 ORT tag 重建 4 平台（Win CPU/CUDA、Linux x64、macOS arm64）Slim ORT 预编译包。
- **YOLO 推理精度与矩形输入缺口**：`src/yolo/BAAS_yolo.cpp` 当前仅支持 `YOLO_DETECT_V8`（FP32）与 `#ifdef __CUDA__` 强绑定的 `YOLO_DETECT_V8_HALF`（FP16，L96–109/L183–191 拒绝非 CUDA 构建与 CPU 推理），`preprocess_input_image`（L48–83）隐含正方形输入假设；`tools/auto_fight_workflow/generate_resources.py`（L91）与 `resource/static.json`（L4–15）仅接受 `fp32`/`fp16` 类型声明（注：前置的向量化预处理/后处理、ORT 全局线程池与 CUDA `Heuristic` 修复已拆入可立即推进的 [[ai-ort-inference-runtime-opt]]）。
- **执行引擎与 OCR 量化**：`src/inference/OrtSessionRunner.cpp`（L44–72）目前仅接入 CPU、`__CUDA__` 与 `__DIRECTML__`，尚未评估 macOS CoreML、ARM/Android XNNPACK·NNAPI 及 `.ort` 离线图优化序列化；OCR 量化直接基于官方现成预训练模型执行静态/动态 INT8（无需自建 OCR 数据集），重点排查 CTC 解码 / Softmax 敏感层退化。

## 子任务清单

- [ ] 完成 YOLO 静态 INT8 PTQ/QDQ 量化（使用真实战斗校准帧并保护回归头/敏感层，掉点时启用上游 QAT 回退配方）与非 CUDA 平台 FP16 验证
- [ ] 完成官方现成 OCR 模型的静态/动态 INT8 量化验证（不建 OCR 数据集），重点核验 CTC / Softmax 敏感层与自动战斗纯数字识别退化边界
- [ ] 通过 `deploy/conan/scripts/generate_ort_ops_config.py` 刷新 `required_operators.config`（补齐 `int8_t` 与 `QuantizeLinear`/`DequantizeLinear`/`QLinearConv`/`ConvInteger` 等量化算子），同步评估升级上游 ORT 版本（弥补 `1.22` vs `1.27` 11%–24% CPU 差距）并触发 `.github/workflows/build_slim_onnxruntime.yaml` 发布新版 4 平台 Slim ORT
- [ ] 升级 `src/yolo/BAAS_yolo.cpp`（支持 INT8/QDQ、16:9 矩形输入与非 CUDA FP16）及 `static.json`/`generate_resources.py` 精度枚举，并在 `src/inference/OrtSessionRunner.cpp` 评估 CoreML / DirectML / XNNPACK·NNAPI EP 与 `.ort` 离线序列化

## 关联节点

- **上游依赖**：[[ai-yolo-train-rect-input]]、[[ai-ocr-upgrade-fast-path]]、[[ai-ort-inference-runtime-opt]]、[[cpp-single-binary-slim-ort]]
- **解锁下游**：[[ai-model-release-bench-loop]]
