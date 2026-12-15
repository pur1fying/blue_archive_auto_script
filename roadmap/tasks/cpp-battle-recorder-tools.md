---
id: cpp-battle-recorder-tools
title: 自动战斗 720p 无损录制器、30 FPS 定频吐帧与截图压测套件
lane: cpp自动战斗
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P1
ready: true
deps:
  - "[[cpp-arch-workflow-core]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p1
---

# 自动战斗 720p 无损录制器、30 FPS 定频吐帧与截图压测套件

## 当前上下文与卡点

- **代码现状（基于 `BAAS_Cpp` `pur1fy_dev` @ `f39c1ca`，工作区待提交）**：建立在 Plan B `ScreenshotFrame` / `FramePool` 与 AVX2 `NemuPixelConvert` 之上，完成了零 `.clone()` 录制与定频吐帧 M1 全套基础设施：
  - **Layer 1（`BAAS::Util`）**：从 `BAASNemu.cpp` 上提共享 `BAASWaitTimer`（Win10+ `CREATE_WAITABLE_TIMER_HIGH_RESOLUTION` + 可选亚毫秒自旋收尾）；新增零第三方依赖、无 pickle 标准 NumPy v1.0 `.npy` 读写器 `BAASNpyIO`（10 种数值 dtype、1D/2D/3D、原子替换）；扩展 `FramePool::set_max_idle()`；
  - **Layer 2（`BAAS::Device`）**：新增可复用 `BAASPacedFrameStream`（支持 `10/20/30` 等自定义 FPS 纳秒级绝对节拍、`Skip-to-Next-Slot` 超时跳过、Scrcpy `O(1)` 指针判重 + Nemu/LDOpenGL/Adb AVX2 `memcmp` 逐字节判重、FIFO 队列与 `latest_only` 双消费模式）及 `BAASScreenshot::set_native_pool_capacity()`；
  - **Layer 3/4（独立开发工具 `BUILD_BAAS_TOOLS=ON` / `conan-windows-msvc-release-tools`，零污染 `BAAS_APP.exe`）**：落地 `AsyncPngWriter`（多线程 `PNG_COMPRESSION=1` + 默认 `1024 MiB` 有界非阻塞背压）、`TimelineJournal`（48B 定长崩溃保护日志 → 原子编译 8 个 `timeline/*.npy` 与 `dataset_manifest.json`）、`BattleFrameRecorder`（严格强制 `1280×720`、`session`/`ring_clip`/`still` 三模式、分辨率突变安全封存、`--recover` 崩溃恢复），以及纯 CLI/控制台工具 `baas_screenshot_bench.exe` 与 `baas_battle_collector.exe`。
- **已通过验收**：
  - `conan-windows-msvc-release-tools` 51/51 目标零警告编译、`baas_screenshot_bench --help` 与 `baas_battle_collector --help` 通过；
  - `conan-windows-msvc-release-baas -DBUILD_TESTING=ON` **16/16 CTest 全绿**（含新增 `BAAS_battle_recorder_test` 7 大测试组，覆盖 30 FPS 超时跳过、720p 强校验、去重、`ring_clip`、`still`、背压丢帧、分辨率突变封存与崩溃日志恢复），`dumpbin /dependents BAAS_APP.exe` 证实零工具/benchmark 依赖；`conan-windows-msvc-release-benchmarks` 同步重编通过；
  - **10 万帧 C++ → Python `np.memmap` 跨语言互通实测**：C++ `--recover` 100,000 行日志写 8 个 `.npy`（`3.82 MiB`）仅 **`70.01 ms`**，Python `np.load(..., mmap_mode='r', allow_pickle=False)` 全开 8 文件仅 **`1.94 ms`**，96 帧窗口切片仅 **`0.029 ms`**。
- **剩余缺口**：待在 MuMu 12（游戏 60 FPS）实跑 `baas_screenshot_bench` 采集 `nemu`/`adb`/`scrcpy` 真实 10/20/30 FPS 压测基线并按剧本采齐 P0 亮背景/强特效/五服数据；待落地 `baas_battle_prelabel`（预标注直接初始化 `labels/*.npy` + `review_flags` + v5 位图）与旧库 5,953 张图冷启动导入，回接 [[cpp-simd-hotpath-production]] 的 SkillName 真机准确率验收。

## 子任务清单

- [x] 落地 Layer 1 `BAASWaitTimer` / `BAASNpyIO`（无 pickle 标准 `.npy`）、`FramePool::set_max_idle` 与 Layer 2 `BAASPacedFrameStream`（自定义 FPS 绝对节拍、`Skip-to-Next-Slot`、指针/`memcmp` 判重）
- [x] 落地 Layer 3/4 `BattleFrameRecorder`（严格 720p、`session`/`ring_clip`/`still` 三模式、1024 MiB 背压、48B 崩溃日志恢复）、`baas_screenshot_bench` 与 `baas_battle_collector`，通过 `BUILD_BAAS_TOOLS` 隔离构建、16/16 CTest 与 10 万帧 Python `np.memmap` 互通实测
- [ ] 在 MuMu 12（60 FPS）实机运行 `baas_screenshot_bench` 获取 `nemu`/`adb`/`scrcpy` 10/20/30 FPS 稳定性基线，并按零票模拟战剧本采集 P0 亮背景/强特效/五服数据
- [ ] 落地 `baas_battle_prelabel`（预标直接写入 `labels/*.npy` 初始值 + `review_flags` 与 v5 位图）及旧库 5,953 张图冷启动导入，回接 SkillName / Cost / OCR 离线评测

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **关联协同**：为 [[cpp-simd-hotpath-production]]（SkillName L0/L1 真机验收）与 [[yolo-character-detection-dataset]]（后续无损采集）提供统一 720p 采集与 10 万帧二进制数据底座
