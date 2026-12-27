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
updated: 2026-12-28
tags:
  - baas-roadmap
  - p1
---

# 自动战斗 720p 无损录制器、30 FPS 定频吐帧与截图压测套件

## 当前上下文与卡点

- **2026-12-28 敌方学生支持、批量标注工作流与可移植 `m4_swarm` (`OPT-01..21`) 提交 `pur1fy_dev`（`b012785`、`fd4b83b`，领先 `origin/pur1fy_dev` 2 commits、待推送）**：纯 Python 工具链增量（0 触碰 C++/CMake，全套 `pytest tests/` **94/94 全绿**）：
  - `b012785`：提交 `baas_annotator/` 敌方学生/交流会 4 色敌方血条拦截、`SKILL.md` 敌方学生口径、`sync_battle_index.py`、`workflows/batch_annotate_workflow.py` + `batch_pipeline_helper.py` 及配套单测（21 文件）；
  - `fd4b83b`：新增去硬编码可移植多 Agent 生产流水线 `workflows/m4_swarm/`（14 个 `.py` 脚本 + `README.md` + `HANDOFF_PROMPT.md` + 5 份提示词卡，覆盖 `M4` 新战局、`Legacy L1/L2` 武器框修正、通用双 CAS `proposal_committer.py` 与 `OPT-21` 低流量阅后即焚轮换 / 无状态 `google-genai` 批处理 `stateless_vision_batch.py`；0 处本机路径硬编码、14/14 `py_compile` + 实库 dry-run 通过）。
- **2026-12-27 `baas_annotator` 视觉审查、高危触发器与 Prompt 升级提交 `pur1fy_dev`（`7477bb0`，待推送）**：纯 Python 工具链增量（`apps/tools/battle_recorder/python/` 8 文件，0 触碰 C++/CMake，14 MCP 工具与默认 2 图 100% 向后兼容）：`pixel_review.py` 新增外置 `1/5/10 px` 游标刻度尺（≥3× 最近邻无损、零压盖目标像素）、单目标高亮 + 邻人淡灰虚线隔离、UI 表情气泡警示层与 CLAHE 三联高危审查图；新增确定性高危触发器 `detect_high_risk_review_targets`（`OVERLAP_CROWDED` / `UI_BUBBLE_NEAR_EDGE` / `OPENING_OR_FLASH_FRAME`）；`SKILL.md` 与 `vlm_grounder.py` 统一含可见手持武器/枪管口径、反锚定 `Raw -> T/B/L/R` 核查与 100% 零轮廓 `DEL` 举证；`pytest` **71/71 全绿**，真实 `#11 normal_ch_m3 f=0` 4× 无损三联样图核验通过（`REVIEW-G0-ANNOTATOR-8ff53e79-7477bb0` PASS）。
- **2026-12-27 旧库日服 Cost Detection 3,456 帧无损 MCAP 独立入库**：通过 `baas_battle_collector.exe --pack-png-sample` 将 `baas_autofight/cost_recognition/JP/{10..22}` 共 3,456 张 `1280×720` PNG（3.74 GiB）逐字节无损打包为 8 个 ROS 2 MCAP 并校验 3,456/3,456 SHA-256 一致，独立推送至 ModelScope `Pur1fy/BAAS-Dataset@cbcc0d8c` 的 `cost_benchmark/samples/`（与 `battle_recordings/` 27 局 CN YOLO 录制隔离，配套 `max_cost_frames.parquet` 与 `CostUpdater` v1 基准报告 `3,427/3,456 = 99.16%`）；旧库 5,953 图中已迁入 741（YOLO）+ 3,456（JP Cost）= 4,197 帧，余 `raw/` 1,014 帧待评估是否导入。
- **2026-12-27 标注器后端与配套工具提交 `pur1fy_dev`（`d0755e6`、`2569ecd`，待推送）**：已将基于 `BAAS_Cpp@22982e5` 开发的 `baas_annotator/` 标注服务端/MCP CLI/标定与 `assist/` 模块、`sync_battle_index.py`、新版 `export_yolo_split.py`、`baas_battle_recording.proto` 状态位说明、`skill/baas-battle-annotator/SKILL.md` 及 5 套测试提交为 `d0755e6`（`pytest` 65/65 全绿），同步提交 `AGENTS.md` 更新为 `2569ecd`；此前 2026-12-26 回环 8765 与 stdio 已验收 14 个工具，耶索德 f=43 第 3 条从 `[453,518,515,525]` 精修到 `[453,519,515,527]`。

- **代码现状（基于 `BAAS_Cpp` `pur1fy_dev` @ `22982e5`）**：建立在 Plan B `ScreenshotFrame` / `FramePool` 与 AVX2 `NemuPixelConvert` 之上，完成了零 `.clone()` 录制、定频吐帧与 **ROS 2 MCAP + Protobuf3 零 JSON 存储升级**：
  - **Layer 1（`BAAS::Util`）**：共享 `BAASWaitTimer`、零依赖 `.npy` 读写器 `BAASNpyIO`、`FramePool::set_max_idle()`；
  - **Layer 2（`BAAS::Device`）**：可复用 `BAASPacedFrameStream`（`10/20/30` 自定义 FPS 绝对节拍、`Skip-to-Next-Slot`、指针/`memcmp` 判重）及 `BAASScreenshot::set_native_pool_capacity()`；
  - **Layer 3/4（独立开发工具 `BUILD_BAAS_TOOLS=ON` / `conan-windows-msvc-release-tools`，零污染 `BAAS_APP.exe`）**：
    - **零传递依赖 Conan 私有配方**：新增 `baas-mcap/2.2.0`（header-only + `MCAP_COMPRESSION_NO_LZ4/ZSTD`）与 `baas-protobuf/3.21.12`（`protobuf_WITH_ZLIB=OFF`、零 Abseil、`protoc` + `libprotobuf`），仅 `use_battle_tools=True` / `BUILD_BAAS_TOOLS=ON` 引入并隔离到 `build/conan/windows-msvc-release-tools/`，常规 `BAAS_APP`/OCR/Android/默认 `ctest` 保持 `--no-remote` 且零依赖；
    - **ROS 2 MCAP + Protobuf3 存储契约**：新增精简 `baas_battle_recording.proto`（`SampleMetadata`、`TimelineIndex`、`BattleLabelTable`、`DatasetIndex`）、手写 ~35 行 OMG CDR1-LE `Ros2CdrEncoder`（`sensor_msgs/msg/CompressedImage`，免 `fast-cdr`）、多线程乱序编码 + 有序提交的 `McapRos2Writer`（`Compression::None` 未压缩 Chunk + 精确 PNG 字节偏移追踪，内嵌 `baas/sample_meta.pb` 与 `baas/timeline_index.pb` Attachment 并输出标准 ROS 2 `metadata.yaml`）、`McapDatasetTools`（原子更新 `dataset_index.pb` 与 `--pack-png-sample` 存量无损打包）以及 `baas_battle_collector`（默认 `--storage mcap`、`--package` 与 Winsock/`GameServer::init` 修复）；
    - **Python 消费端**：新增 `apps/tools/battle_recorder/python/mcap_dataset_reader.py`（纯 stdlib MCAP Footer/AttachmentIndex + `mmap` $O(1)$ 直读，免外部 `mcap` 包）与 `export_yolo_split.py`（按去重关键帧 + CSR YOLO 框流式导出 Ultralytics 数据集）。
- **已通过验收**：
  - `conan-windows-msvc-release-tools` 60/60 零报错编译，新增 `BAAS_mcap_recorder_test` **5/5 测试组全绿**（CDR1 对齐往返、MCAP 去重/O(1) 偏移与 `McapReader` 逐字节比对、多 Chunk 高熵帧、`--pack-png-sample` 逐字节无损、10w 帧/50w YOLO 框 `BattleLabelTable` 写 `8.35 ms` / 读 `20.07 ms` / `12.87 MiB`）；
  - `conan-windows-msvc-release-baas`（不含 Protobuf/MCAP 工具链）重新编译并跑通 `BAAS_battle_recorder_test` **7/7 全绿**，证实生产构建零污染；
  - 国服 Yesod Extreme 零票模拟战首批 3 组 30 FPS 实采样本（`b01`/`b02`/`b03`，`2,853` 帧 / `2,787` 张无损 PNG / `2.48 GiB`）已通过 `--pack-png-sample` 转为标准 `.mcap + metadata.yaml + dataset_index.pb`，Python `McapBattleSample` 实测 **932 MiB 单包打开 `0.48 ms`、末帧 `mmap` 切片 `0.39 ms`、2,787/2,787 张 PNG 逐字节 100% 一致**，`export_yolo_split.py` 端到端通过。
- **剩余缺口**：待用户释放模拟器后修复 PR #684 国服 4 处编队边界 Bug 并继续三服（CN/JP/Global，总力战 3 槽 + 制约解除决战 5 槽）原生 MCAP 采集；待落地预标初始化写入 `labels.pb` 并回接 [[cpp-simd-hotpath-production]] / [[yolo-character-detection-dataset]]。

## 子任务清单

- [x] MCP 已接入学生与血条联合预标、像素对照、覆盖核查和逐帧人工采纳门禁
- [x] 落地 Layer 1 `BAASWaitTimer` / `BAASNpyIO`（无 pickle 标准 `.npy`）、`FramePool::set_max_idle` 与 Layer 2 `BAASPacedFrameStream`（自定义 FPS 绝对节拍、`Skip-to-Next-Slot`、指针/`memcmp` 判重）
- [x] 落地 Layer 3/4 `BattleFrameRecorder`（严格 720p、`session`/`ring_clip`/`still` 三模式、1024 MiB 背压、48B 崩溃日志恢复）、`baas_screenshot_bench` 与 `baas_battle_collector`，通过 `BUILD_BAAS_TOOLS` 隔离构建、16/16 CTest 与 10 万帧 Python `np.memmap` 互通实测
- [x] 落地工具链隔离私有 Conan 配方（`baas-mcap/2.2.0`、`baas-protobuf/3.21.12`，0 传递依赖）、手写 CDR1 编码器、ROS 2 MCAP + `metadata.yaml` + Protobuf3 列式索引/标注契约、`--pack-png-sample` 及 Python O(1) `mmap`/YOLO 导出工具（`McapRecorderTest` 5/5 + `BattleRecorderTest` 7/7 + 2,787 张实采 PNG 逐字节验证通过）
- [ ] 在 MuMu 12（60 FPS）补齐三服（CN/JP/Global，总力战 3 槽 + 制约解除 5 槽）零票模拟战原生 MCAP 数据采集与压测基线
- [ ] 落地预标直接写入 `labels.pb` 初始值与旧库 5,953 张图导入，回接 SkillName / Cost / OCR 与 YOLO 离线评测

## 关联节点

- **上游依赖**：[[cpp-arch-workflow-core]]
- **关联协同**：为 [[cpp-simd-hotpath-production]]（SkillName L0/L1 真机验收）与 [[yolo-character-detection-dataset]]（后续无损采集）提供统一 720p 采集与 10 万帧二进制数据底座
