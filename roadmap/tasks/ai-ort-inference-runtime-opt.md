---
id: ai-ort-inference-runtime-opt
title: ORT 推理运行时调优（全局线程池 / CUDA cuDNN 修复 / 前后处理向量化与 Bug 清理）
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

# ORT 推理运行时调优（全局线程池 / CUDA cuDNN 修复 / 前后处理向量化与 Bug 清理）

## 当前上下文与卡点

> 实测基线环境：`Intel Core i7-14700F`（8P+12E，20 核 28 线程，AVX2/AVX-VNNI）+ `NVIDIA GeForce RTX 5080`（16 GB，CUDA 13.0），使用 `BAAS_Cpp` 随仓 `libonnxruntime.so.1.22.0` 与上游 ORT `1.27.0` 交叉验证（2026-12-11）。所有问题均属于**零模型重训、立即生效的 C++ 推理底座改造**，因此前置为 `STAGE 2 · ready: true` 独立节点。

- **GPU 致命配置缺陷（`OrtSessionRunner.cpp` L50）**：
  - `cuda_options.cudnn_conv_algo_search = OrtCudnnConvAlgoSearchDefault` 并非启用 ORT 默认搜索（`OrtCUDAProviderOptions` 结构体真正默认值为 `Exhaustive`），而是禁用 cuDNN 算法搜索、强制写死 `CUDNN_CONVOLUTION_FWD_ALGO_IMPLICIT_PRECOMP_GEMM`，在 PP-OCR 深度可分离卷积与新架构 GPU 上全部触发 `conv.cc:436 Fallback mode`。
  - RTX 5080 实测仅改为 `OrtCudnnConvAlgoSearchHeuristic` 即可恢复正常性能：`rec_en_PP-OCRv3`（`48×266`）`25.22 → 0.86 ms`（36 层卷积 `26.17 → 0.40 ms`，**65×**）、`ch_PP-OCRv3_det`（`640×1120`）`32.79 → 2.61 ms`（**12.6×**）、`yolov8n`（`640×640`）`5.13 → 1.82 ms`（**2.8×**）。
- **CPU 线程池超订、默认自旋抢核与 Arena 策略（`OrtSessionRunner.cpp` L14–85）**：
  - 当前 `shared_ort_env()` 未使用全局线程池，每个 `Ort::Session` 各自建独立 4 线程 `intra_op` 池（`inter_op` 也冗余设为 4）且默认开启忙等自旋（`spin=1`）、关闭 CPU Memory Arena（`enable_cpu_memory_arena=false`，导致 `DbNet` 慢 13%–16%）。
  - 在 `AutoFight`（`BattleUpdaterScheduler` 4 线程并发 1×YOLO + 3×共享 `CrnnNet`）和 `BAAS_ocr_server`（三网并发）下会拉起 10–16 个活跃线程溢入混合架构 E-Core 并互相空转抢核。
  - 实测 `libonnxruntime.so.1.22.0` 切换为 `CreateEnvWithGlobalThreadPools` + `DisablePerSessionThreads()` + `SetGlobalSpinControl(0)` + `Global 6T` + `inter=1` + `arena=1` 后，三类工况全面改善：单跑 YOLO `23.04 → 18.98 ms`（**-18%**）、`AutoFight` 4 路并发 `68.20 → 48.82 ms`（**-28%**，P95 `86.14 → 59.67 ms`）、`OCR` 三网并发 `102.58 → 64.38 ms`（**-37%**）；低核/省资源场景 `Global 4T spin=0` 亦可将并发 P95 压至 `58.37 ms`（不牺牲单跑性能）。
- **YOLO / OCR 前后处理标量热点与代码 Bug**：
  - `src/yolo/BAAS_yolo.cpp`：先对原图全分辨率 `cvtColor` 再 `resize`，`fill_blob_from_image`（L24–44）采用三层标量 `img.at<cv::Vec3b>` 循环（`720p/1080p → 640×640` 需 `0.99–1.13 ms`，改为先 `resize` 后 `cvtColor` + `cv::split` + `convertTo` 降至 `0.49–0.52 ms`，**2×**）；后处理（L262–366）先对 `[84, 8400]` 全量转置 `rawData.t()` 再逐 anchor 构造 8400 次 `cv::Mat` 调 `cv::minMaxLoc`（`0.70 ms` → 免转置直接扫类行 `0.16 ms`，**4.2×**）。
  - `src/ocr/CrnnNet.cpp`：`getTextLines`（L269–270/289–290）在每次识别前无意义连续调用两次 `cv::flip(..., 1)`；`scoreToTextLine`（L125–129/168–172）对同一区间连续调用两次 `std::max_element`，且 `if (stop > dataSize - 1) stop = (i + 1) * w - 1` 存在边界 Bug，在最后一个时间步会丢弃末位字符（空格）。
  - `src/ocr/DbNet.cpp`（L162–174）将输出概率图先拷进 `outputData` 再拷进 `predData`（双重拷贝）；`src/ocr/OcrUtils.cpp` `substractMeanNormalize`（L343–364）每次新分配 `std::vector<float>` 且标量散写 3 通道（`1120×640` 需 `1.39 ms` → 复用缓冲 + `cv::split`/`convertTo` 降至 `0.31 ms`，**4.4×**）。

## 子任务清单

- [ ] 修复 `src/inference/OrtSessionRunner.cpp` L50 `OrtCudnnConvAlgoSearchDefault` → `OrtCudnnConvAlgoSearchHeuristic`，消除 CUDA 推理 `Fallback mode` 3×–65× 性能劣化
- [ ] 在 `src/inference/OrtSessionRunner.cpp` 将 `shared_ort_env()` 升级为 ORT 进程级全局线程池（`CreateEnvWithGlobalThreadPools` + `SetGlobalSpinControl(0)` + `SetGlobalInterOpNumThreads(1)` + 默认 `4–6T` 核预算），在 `load_session()` 启用 `DisablePerSessionThreads()` 并对 YOLO / `DbNet` 默认开启 CPU Memory Arena，补齐并发回归单测与 `OcrYoloTest` 验证
- [ ] 重构 `src/yolo/BAAS_yolo.cpp` 预处理与后处理热路径（先 `resize` 后 `cvtColor` + 向量化 `split`/`convertTo` 替代三层 `Mat::at`，移除 `rawData.t()` 与 8400× `cv::minMaxLoc` 改为免转置类行扫描），附数值等价单测
- [ ] 清理 OCR 推理热路径 Bug 与冗余：移除 `src/ocr/CrnnNet.cpp` 双 `cv::flip`、双 `std::max_element` 并修复 `stop > dataSize - 1` 末时间步截断 Bug；消除 `src/ocr/DbNet.cpp` 双重拷贝并向量化 `src/ocr/OcrUtils.cpp` `substractMeanNormalize`

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **解锁下游**：[[ai-model-quantization-slim-ort]]
