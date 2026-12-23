---
id: ai-ocr-upgrade-fast-path
title: OCR 现成模型升级（PP-OCRv4/v5）与战斗数字直连单行 Rec 快速通道
lane: "AI 模型与数据（YOLO / OCR）"
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P1
ready: true
deps:
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-14
tags:
  - baas-roadmap
  - p1
---

# OCR 现成模型升级（PP-OCRv4/v5）与战斗数字直连单行 Rec 快速通道

## 当前上下文与卡点

- **明确约束（不自建 OCR 数据集）**：**OCR 暂时不需要构建训练数据集**；本节点不涉及 OCR 采集标注或从头微调，全部工作基于 PaddleOCR 官方现成预训练权重升级与 `BAAS_Cpp` 推理链路裁剪优化完成，回归验证依托冻结的零泄漏双域基准（`D:\github\datasets\baas_quant_bench\dataset_manifest.json` 5 服公开 GT + 2 组 Det 公开集 + 200 张 BAAS `battle_digits` 裁切）与 180 张自动战斗无数字负样本集（`D:\github\datasets\baas_ocr_bench\negatives\negatives_manifest.json`）。
- **2026-12-12 Track B 已完成（`BAAS_Cpp` `pur1fy_dev` 本地待提交，16/16 CTest PASS）**：
  - **彻底移除 `AngleNet` / `cls`**：删除 `include/ocr/AngleNet.h`、`src/ocr/AngleNet.cpp`，从 `cmake/BAASInferenceTargets.cmake` 仅移除 1 行并从 `resource/static.json` 全部 5 语 `ocr_model_name` 移除 `"cls"` 字段（暂不切线上 `det`/`rec`/`dict` 文件名）；更新 `stage_prebuild_package.py`（`det` 可选、`rec`/`dict` 必填、剔除 `cls`）、`generate_ort_ops_config.py`、`verify_and_package_slim_ort.py`、`model_registry.py`（4 脚本 `py_compile` 通过；本地 staging 冒烟确认剔除 `ch_ppocr_mobile_v2.0_cls_infer.onnx` `585,532 B` / `-0.56 MiB`，产包 12 个 OCR 文件 `55.62 MiB`；`--probe-optimized --check` 算子严格为现网 `required_operators.config` 真子集，整段删去 `ai.onnx;11` 与 `com.microsoft;1;FusedConv`）。
  - **线程安全 `DbNet` 懒加载与 `only_rec` 模式**：`DbNet` 新增 `init_mutex_` + 原子 acquire/release `initialized_` + `ensure_initialized()`（`configure()` 重置、异常失败可重试、`getTextBoxes()` 入口懒初始化）；`OcrLite` 允许 `db_net == nullptr`（`only_rec` 调用 `ocr()`/`get_text_boxes()` 抛出 `RuntimeError`）并在 `TextBlock` 填充默认正立元数据（`angleIndex=0, angleScore=1.0f, angleTime=0.0`），确保 `BAASOCR::ocrResult2json(..., 0b001)` 对 Android `libBAAS_ocr_server.so` 与 Python 客户端 100% 协议兼容（参见 [[cpp-ocr-server-frozen-boundary]]）；`BAASOCR::init()` 仅急加载 `CrnnNet` 并新增 `det_model_loaded()`；清理 `CrnnNet::getTextLines` 两处冗余双 `cv::flip` 空操作；`tests/stage3/OcrYoloTest.cpp` 新增 4 项定向单测，`ctest --preset conan-windows-msvc-release-baas` 16/16 PASS（`BAAS_ocr_yolo_test` `0.55–0.64s`）。
  - **C++ 实机冷启动与 Peak RSS 收益（CCD0 `0x00FF`、Slim ORT `1.22.1-slim1`、4T，`cpp_probe_results.json`）**：对比改造前急加载 `Det+Cls+Rec`，`baseline_en_us` 冷启动 `147.0 → 90.8 ms`（**-38.2%**）、单行推理 PeakWS `57.7 → 48.2 MiB`（PrivWS `32.2 → 22.7 MiB`，**-29.5%**，`only_rec` `48.1 / 21.7 MiB`）；`baseline_zh_cn` 冷启动 `178.3 → 113.5 ms`（**-36.3%**）、单行推理 PeakWS `56.2 → 45.0 MiB`（PrivWS `37.4 → 25.1 MiB`，**-32.9%**）；触发懒加载后稳态 PrivWS 仍低于改造前（`en-us 30.0 MiB`、`zh-cn 35.7 MiB`）。
- **2026-12-12 Track A 全谱系选型基准已完成（待用户审阅 `ocr_model_selection_report.md` 拍板后切线上权重）**：
  - 新增 `tools/quantization/ctc_prune.py`（无损离线 CTC 分类头 16 类切片，`max_logit_diff = 0.0`，`200/200` 掩码一致）与 `tools/quantization/benchmark_ocr_models.py`（均通过 Py 3.9/3.13 `py_compile`），完成 19 模型 ORT `1.22.1` 单 CCD (`0x00FF`) 多尺寸 `1T/4T` + `Batch=3` + 5 服公开 GT（2,000 样本）+ 2 组 Det（700 图）+ 人工核验 `battle_digits`（166 净数字 + 21 空 FRR 槽 + 12 遮挡 + 1 边界 `/`）+ 180 负样本 + Slim ORT 算子差分 + 28 方案聚合（`ocr_benchmark_summary.json`、`latency_ort122_ccd0.json`、`ctc_prune_validation.json`、`battle_digits_verified_gt.json`、`cpp_probe_results.json`）。
  - **核心选型结论**：
    1. **首选 `[PASS]` 方案 `scheme_P_v4_det_v6_small_rec_unified3`**（`baseline_det_v4 + v6_small_rec + ko_v5_rec`，总包 **`37.47 MiB`** ≤ 50 MiB）：5 服宏平均 `1-CER = 0.9015`（相对基线 `0.8197` **`+8.19pp`**，全 5 语零 OOV 且全面跃升：`zh-tw +20.57pp`、`ja-jp +7.82pp`、`ko-kr +6.39pp`、`en-us +4.27pp`、`zh-cn +1.90pp`）、Det Hmean `0.5353`、核验 `battle_digits` **`165/166 (99.40%)`**（唯一超越基线 `98.80%` 且 ≥ `99.0%` 的候选架构）、负样本 FP@0.30 `6.67%`、AF 组合帧 4T C++ E2E `10.27 ms`（Python ORT `15.23 ms`）。
    2. **极简备选 `[WARN]` 方案 `scheme_D_v6_tiny_det_unified3`**（换 `v6_tiny_det`，总包 **`34.66 MiB`**，全屏 Det 快 **2.1×** 且游戏 UI `BAAS_UI20` Hmean `91.4%–94.9%` 持平 `det_v4`，仅在街景 ReCTS/MLT2019 `pad=50/unclip=1.6` 报 advisory warn）。
    3. **极速 AF 条件方案 `scheme_P2` (`49.01 MiB`) / `scheme_M` (`46.20 MiB`)**：额外配 CTC 裁剪 `v6_small_rec_digits`（`20.17 → 11.54 MiB`），AF 组合帧 4T 压至 **`7.13 ms`**（`Batch=3` `6.95 ms`）、`battle_digits` `99.40%`；因 16 类 Softmax 分母收缩，须同步将 `SkillCostUpdater` 置信阈值由 `0.30` 提至 `0.95`（180 负样本 FP 由 `41.11%` 骤降至 **`1.11%`**，真空槽 `0/35`，正样本召回 `39/40 = 97.5%`）。而 `v6_tiny_rec`/`en_v5_rec`/`en_v4_rec`/`v5_mobile_rec` 均因 `battle_digits` 仅 `63.25%–89.76%` 判 `[FAIL]`。
    4. **Slim ORT 迁移门槛**：现网 `1.22.1-slim1` 对全部 12 个外部 v4/v5/v6 模型均需重建（缺失 `ai.onnx;14/16` 与 `Erf`/`HardSwish`/`SimplifiedLayerNormalization`/`com.microsoft;1;Gelu`，零新增标量类型）。
- **2026-12-14 已完成 `Scheme M + 方案 1A (MatMul-U8) + ORT 1.32.0-slim1` 远端发版与全链路收口（`BAAS_Cpp` `pur1fy_dev` `c9612d5`..`3ab53be`、`BAAS_resource@ocr_models-v2.0.0`、`BAAS_Cpp@prebuilt-ort-1.32.0-slim1`）**：
  - **资源包已上线**：`BAAS_resource@ocr_models-v2.0.0`（压缩 `30.98 MiB`、解压 `34.69 MiB`，相对全 FP32 缩容 `-25.1%` / `-18.2%`，`SHA256 = 7a4bb7293028b4f8e92cde31e3db8da029f113ee6739f8ed4ee6113dc6fb8e45`），含 `PP-OCRv6_tiny_det_infer.onnx`（FP32 `1.71 MiB`）、`PP-OCRv6_small_rec_digits_infer.onnx`（FP32 `11.54 MiB`）、`PP-OCRv6_small_rec_infer.onnx`（`MatMul-U8` `13.19 MiB`）、`korean_PP-OCRv5_rec_infer.onnx`（`MatMul-U8` `8.13 MiB`）+ 3 词典 + 5 语 `test_images/`，已锁定至 `resources.lock.json`（`v2.0.0`）并同步 `resource/static.json`（`skill_cost_score_threshold=0.95`）。
  - **四平台 Slim ORT `1.32.0-slim1` 已正式发布并接通三层 CI 缓存**：Run #8（`0976367`）四端全绿并发布 `prebuilt-ort-1.32.0-slim1`——`Windows x64 CPU 5.74 MiB`（`onnxruntime.dll 13.83 MiB`）、`Windows x64 CUDA 33.71 MiB`（`onnxruntime_providers_cuda.dll 36.03 MiB`，较官方 ~400+ MiB 缩小 >11×）、`Linux x64 CPU 8.32 MiB`、`macOS arm64 CPU 4.93 MiB`，另含 Android `1.32.0` AAR；同时为 `build_slim_onnxruntime.yaml` 接入成品归档、`ccache`（`--use_cache`）与 Windows CUDA Sysroot 三层缓存（9 条合计 `1.11 GiB`，仓库总缓存 `4.96/10 GiB`）。
  - **全量 C++ 实测收口（`3ab53be`）**：修复 `update_ort_recipe_from_release.py` `\1` 数字分组 bug 并切换默认 `baas-onnxruntime` 至 `1.32.0-slim1`；Conan 实拉 CPU & CUDA 预编译包均通过 SHA256 校验；MSVC Release 119/119 编译 + **16/16 CTest 100% PASS（`23.40s`，`BAAS_ocr_yolo_test` `0.54s`）** + CUDA 135/135 编译与 `BAAS_ocr_yolo_test` PASS（`0.65s`）；`stage_prebuild_package.py` 单文件产包实测压至 **`75.33 MiB`**（176 文件，`ocr_models/ 34.68 MiB`、`onnxruntime.dll 13.83 MiB`、`BAAS_APP.exe 8.56 MiB`），净 CUDA 包 `~109.87 MiB`。
- **剩余待办热点（2026-12-11 `i7-14700F` + `RTX 5080` 实测）**：
  - **`BossHealth` 巨宽放大热点**：`static.json` 整条血量框 `[549,47,775,64]`（`226×17 → 638×48`）占 `AutoFight` 单轮 OCR 耗时过半；`max` 血量整局不变，常态仅认 `current_ocr_region`（`107×17 → 302×48`）即可大幅削减该项延迟。
  - **GPU 动态宽度 cuDNN 单槽缓存抖动（CPU 零惩罚，须区分策略）**：ORT CUDA `Conv::UpdateState()` 仅缓存上一次输入尺寸；`AutoFight` 三个固定 ROI（`48×55 / 266 / 638`）交替输入触发 3 次全网 cuDNN 算法重搜（RTX 5080 `4.29 ms → 156–172 ms`）；GPU 路径需定宽批推理或按宽分 Session，而 CPU（MLAS）严禁把窄图 pad 成宽图。

## 子任务清单

- [x] 多语现成模型全谱系实测评估与无损 CTC 裁剪验证（19 模型 ORT `1.22.1` 单 CCD `0x00FF` 多尺寸延迟 + 5 服公开 GT / 2 Det / 核验 `battle_digits` / 180 负样本 + `ctc_prune.py` & `benchmark_ocr_models.py` + 28 方案排名，输出 `ocr_benchmark_summary.json` 与 `cpp_probe_results.json`，不建 OCR 数据集）
- [x] 彻底移除 `AngleNet`/`cls`（删除 `AngleNet.{h,cpp}`、1 行精简 `BAASInferenceTargets.cmake`、清空 `static.json` 5 语 `"cls"` 并更新 4 项打包/算子/注册脚本，`stage_prebuild_package.py` 立减 `0.56 MiB`），在 `OcrLite` + `BAASOCR::ocrResult2json` 保留 `angle_net={index:0, score:1.0, time:0}` 兼容 Android `libBAAS_ocr_server.so` 与 Python 协议边界
- [x] 在 `DbNet` / `OcrLite` / `BAASOCR` 实现线程安全 `DbNet` 懒加载与 `only_rec` 配置模式（`init_mutex_` + 原子 `initialized_` + `det_model_loaded()`、`only_rec` 抛 `RuntimeError` 护栏、清理 `CrnnNet` 双 `flip` 空操作；4 项新 `OcrYoloTest` 单测 + 16/16 CTest PASS；C++ 实测冷启动 `-36.3%～-38.2%`、AutoFight PrivWS `-29.5%～-32.9%`）
- [x] 完成 `Scheme M + 方案 1A` 生产权重与 `ORT 1.32.0-slim1` 远端发版收口：`BAAS_resource@ocr_models-v2.0.0`（`30.98 MiB`）与 `BAAS_Cpp@prebuilt-ort-1.32.0-slim1`（四端 `5.74 / 33.71 / 8.32 / 4.93 MiB` + 三层 CI 缓存）均已正式发布，Conan 切换 `3ab53be` 通过 CPU 16/16 CTest、CUDA `BAAS_ocr_yolo_test` 及 `stage_prebuild_package.py`（单包 `75.33 MiB`）全验
- [ ] 自动战斗上层快速通道收尾：`auto_fight_digits`（`only_rec`）与 `SkillCostUpdater` `score_threshold=0.95` 已接入；剩余 `BossHealth` 常态仅认 `current_ocr_region`（避开 `638×48` 巨宽放大）与可选 `SkillCost` `Batch=3`
- [ ] 治理 GPU 模式下 `CrnnNet` 动态宽度导致的 cuDNN 单槽缓存抖动：`AutoFight` 固定 ROI 在 GPU 路径启用定宽批推理或按宽度分 Session，通用 `CrnnNet::getTextLines` 支持按宽排序分桶小 Batch，同时保持 CPU 路径原始动态宽度（不做宽 padding）

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **解锁下游**：[[ai-model-quantization-slim-ort]]
