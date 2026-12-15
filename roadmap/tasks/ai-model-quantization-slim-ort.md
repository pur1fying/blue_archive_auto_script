---
id: ai-model-quantization-slim-ort
title: YOLO/OCR 模型量化（INT8·FP16）与 Slim ORT 算子/引擎适配
lane: "AI 模型与数据（YOLO / OCR）"
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: in_progress
priority: P1
ready: false
deps:
  - "[[ai-yolo-train-rect-input]]"
  - "[[ai-ocr-upgrade-fast-path]]"
  - "[[ai-ort-inference-runtime-opt]]"
  - "[[cpp-single-binary-slim-ort]]"
updated: 2026-12-14
tags:
  - baas-roadmap
  - p1
---

# YOLO/OCR 模型量化（INT8·FP16）与 Slim ORT 算子/引擎适配

## 当前上下文与卡点

- **Slim ORT 算子、类型与版本性能代差**：`BAAS_Cpp/deploy/conan/recipes/baas-onnxruntime/required_operators.config`（当前为 `1.22.1-slim1` 生成基线，由 `deploy/conan/scripts/generate_ort_ops_config.py` 扫描现网模型生成）L19 声明 `!globally_allowed_types;MLFloat16,bool,float,int32_t,int64_t,uint8_t`，**缺少 `int8_t`**，且算子白名单不含 `QuantizeLinear`、`DequantizeLinear`、`QLinearConv`、`ConvInteger` 等 INT8/QDQ 算子；同时 2026-12-11 `i7-14700F` 实测当前随仓 ORT `1.22.0`（对应 `1.22.1-slim1`）CPU 推理较上游 ORT `1.27.0` 慢 **`11%–24%`**（`yolov8n 640 4T`: `25.62 → 21.15 ms`，`rec_en_hp 4T`: `23.92 → 18.23 ms`）。自动化重建工具链已就绪（`generate_ort_ops_config.py --static-json --probe-optimized`、`verify_and_package_slim_ort.py` 已支持 `UINT8`/`INT8` 输入冒烟、`build_slim_onnxruntime.yaml` 支持 `rescan_models=true` + `open_recipe_pr`），上线任意 INT8/QDQ 模型前须重跑算子扫描，并同步评估升级上游 ORT tag 一键重建 4 平台（Win CPU/CUDA、Linux x64、macOS arm64）Slim ORT 预编译包。
- **YOLO 推理精度与矩形输入缺口**：`src/yolo/BAAS_yolo.cpp` 当前仅支持 `YOLO_DETECT_V8`（FP32）与 `#ifdef __CUDA__` 强绑定的 `YOLO_DETECT_V8_HALF`（FP16，L96–109/L183–191 拒绝非 CUDA 构建与 CPU 推理），`preprocess_input_image`（L48–83）隐含正方形输入假设；`tools/auto_fight_workflow/generate_resources.py`（L91）与 `resource/static.json`（L4–15）仅接受 `fp32`/`fp16` 类型声明（注：前置的向量化预处理/后处理、ORT 全局线程池与 CUDA `Heuristic` 修复已拆入可立即推进的 [[ai-ort-inference-runtime-opt]]）。
- **执行引擎与 OCR 量化**：`src/inference/OrtSessionRunner.cpp`（L44–72）目前仅接入 CPU、`__CUDA__` 与 `__DIRECTML__`，尚未评估 macOS CoreML、ARM/Android XNNPACK·NNAPI 及 `.ort` 离线图优化序列化；OCR 量化直接基于官方现成预训练模型执行静态/动态 INT8（无需自建 OCR 数据集），重点排查 CTC 解码 / Softmax 敏感层退化。
- **2026-12-13 `Scheme M` 四模型量化与锁单 CCD（`0x00FF`）ORT `1.22.1` 实测完成**（`BAAS_Cpp/tools/quantization/run_scheme_m_quant.py`，外置数据 `D:\github\datasets\baas_scheme_m_quant\scheme_m_quant_final_summary.json`）：
  - **`scheme_m_det`（`v6_tiny_det`, `1.71 MiB`, 98.8% Conv）与 `scheme_m_rec_digits`（`v6_small_rec_digits`, `11.54 MiB`, 91.7% Conv）**：均须**保持 FP32**——前者所有 CPU 量化慢 `1.4–2.3x`；后者 CTC 裁剪已去大头 MatMul，静态 QDQ `4T` 慢 `2.1–2.3x`（`6.66 → 13.96–15.00 ms`）且影响负样本过滤。
  - **`scheme_m_rec_unified`（`v6_small_rec`, `20.17 MiB`, 47.0% MatMul）**：`dynamic_int8_matmul_u8`（`13.19 MiB`, `-34.6%`）与 `s8`（`13.17 MiB`, `-34.7%`）均**零校准、精度反超 FP32**（`90.43%` / `90.49%` vs FP32 `90.42%`），且 **`1T` 提速 `1.09–1.30x`、`4T` 提速 `1.14–1.38x`**（`55×48: 0.99→0.72 ms`、`302×48: 3.87→3.33 ms`）；其中 `u8` **零新增标量类型**（仅 `+4` ops：`Cast`/`DynamicQuantizeLinear`/`MatMulInteger`/`DynamicQuantizeMatMul`）。
  - **`scheme_m_rec_ko`（`korean_v5_rec`, `12.78 MiB`, 49.9% MatMul）**：双赢家——`dynamic_int8_matmul_u8` 缩至 `8.13 MiB`（`-36.4%`, `1-CER 89.14%` 反超 FP32, EM `74.75%` 无损, `4T` `1.02–1.12x`, `+0` 类型）；`mixed_r3_fp32_8`（仅保 `8/51` 节点 FP32：`Conv.5/0/4/8/31` + `MatMul.8/4/5`）缩至 **`3.79 MiB`（`-70.4%`, zip `2.34 MiB`）**、同样通过全部门禁并反超 FP32 `1-CER`（`89.14%`），`1T` 提速 `1.28–1.44x`、`4T` 提速 `1.01–1.15x`（`+int8_t` + `5` QLinear ops）。
  - **FP16 结论**：4 个 `Scheme M` 模型在 FP16 下 **100% 通过精度门禁**（`46.31 → 23.40 MiB`, `-49.5%`, `+0` 标量类型），但 x86 CPU 慢 `1.3–4.3x`，仅留作未来 CUDA / Android ARM64 FP16 / Apple Silicon 档位。
  - **整包选型（含 3 字典，未切包待拍板）**：基线 FP32 `46.31 MiB`（zip `37.86 MiB`）；**方案 1A（`MatMul-U8`）** `34.68 MiB`（`-25.1%`, zip `30.97 MiB`, **`+0` 标量类型** + 7 ops）；**方案 2（`s8 + ko mixed8`）** `30.32 MiB`（`-34.5%`, zip `26.60 MiB`, `+int8_t` + 9 ops）。
- **2026-12-14 已完成 `Scheme M + 方案 1A (MatMul-U8)` 与 `ORT 1.32.0-slim1` 四平台发版及 Conan 切换（`BAAS_Cpp` `pur1fy_dev` `c9612d5`..`3ab53be`、`BAAS_resource@ocr_models-v2.0.0`、`BAAS_Cpp@prebuilt-ort-1.32.0-slim1`）**：
  - **资源与算子切包**：`BAAS_resource@ocr_models-v2.0.0` 已发布（`34.69 MiB` raw / `30.98 MiB` zip，`-25.1%` / `-18.2%`）；基于 **`ORT 1.32.0`** 刷新 `required_operators.config`（6 活跃模型 / **53 唯一算子**含 ARM64 `FusedConv`/`FusedMatMul` / **0 新增标量类型，无 `int8_t`**）。
  - **Slim ORT `1.32.0-slim1` 四端发布与三层缓存**：`355d4ef` 修 ARM64 `FusedConv` 与 Windows Git `patch.exe`、`89ed589` 禁用 8 项无关 LLM/FlashAttention CUDA 核函数并开 fatbin 压缩、`0976367` 接入成品归档 + `ccache`（`--use_cache`）+ Windows CUDA Sysroot 三层缓存；Run #8 四端全绿并发布 `prebuilt-ort-1.32.0-slim1`（`Win CPU 5.74 MiB` / `Win CUDA 33.71 MiB` / `Linux x64 8.32 MiB` / `macOS arm64 4.93 MiB`，外加 Android `1.32.0` AAR）。
  - **全量 C++ 验收通过（`3ab53be`）**：修复 `update_ort_recipe_from_release.py` 正则分组 bug 并切换默认 `baas-onnxruntime` 至 `1.32.0-slim1`；CPU `onnxruntime.dll 13.83 MiB`（16/16 CTest PASS，`stage_prebuild_package.py` 单包 **`75.33 MiB`**）、CUDA `onnxruntime_providers_cuda.dll 36.03 MiB`（`BAAS_ocr_yolo_test` PASS，净单包 `~109.87 MiB`）。后续剩余 YOLO INT8 量化、`int8_t`/QDQ 算子二次重扫及 `OrtSessionRunner` 多端 EP。

## 子任务清单

- [ ] 完成 YOLO 静态 INT8 PTQ/QDQ 量化（使用真实战斗校准帧并保护回归头/敏感层，掉点时启用上游 QAT 回退配方）与非 CUDA 平台 FP16 验证
- [x] 完成官方现成 OCR 模型的静态/动态 INT8 量化验证（不建 OCR 数据集），重点核验 CTC / Softmax 敏感层与自动战斗纯数字识别退化边界（2026-12-13 已完成旧 v3/v4 与新版 `Scheme M` 全部 4 模型全网格量化、Stage A/B 敏感层恢复、锁单 CCD ORT `1.22.1` 实测及 Slim ORT 算子增量核对）
- [ ] 通过 `deploy/conan/scripts/generate_ort_ops_config.py` 刷新 `required_operators.config`（补齐 `int8_t` 与 `QuantizeLinear`/`DequantizeLinear`/`QLinearConv`/`ConvInteger` 等量化算子），同步评估升级上游 ORT 版本（弥补 `1.22` vs `1.27` 11%–24% CPU 差距）并触发 `.github/workflows/build_slim_onnxruntime.yaml` 发布新版 4 平台 Slim ORT
- [ ] 升级 `src/yolo/BAAS_yolo.cpp`（支持 INT8/QDQ、16:9 矩形输入与非 CUDA FP16）及 `static.json`/`generate_resources.py` 精度枚举，并在 `src/inference/OrtSessionRunner.cpp` 评估 CoreML / DirectML / XNNPACK·NNAPI EP 与 `.ort` 离线序列化

## 关联节点

- **上游依赖**：[[ai-yolo-train-rect-input]]、[[ai-ocr-upgrade-fast-path]]、[[ai-ort-inference-runtime-opt]]、[[cpp-single-binary-slim-ort]]
- **解锁下游**：[[ai-model-release-bench-loop]]
