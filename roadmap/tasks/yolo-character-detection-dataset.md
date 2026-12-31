---
id: yolo-character-detection-dataset
title: YOLO 角色/Boss 检测数据集扩充、标注治理与黄金评测集
lane: "AI 模型与数据（YOLO / OCR）"
repo: BlueArchive-YOLO-CharacterDetection-dataset
branch: main
owner: pur1fy
phase: STAGE 1 · 底层核心
status: in_progress
priority: P1
ready: true
deps: []
updated: 2026-12-27
tags:
  - baas-roadmap
  - p1
---

# YOLO 角色/Boss 检测数据集扩充、标注治理与黄金评测集

## 当前上下文与卡点

- **2026-12-27 全 27 段（`30,920` 去重帧）独立视觉复核收尾与武器口径定调**：完成 `27/27` 段 / `30,920` 去重画面（排除 30 盲测 + 202 重复）/ `838` 页初审与 `14/14` 交接计划（`7,629/7,629` 项全闭环：上稿 `7,165`、同现稿 `184`、保留原框 `280`），AI 提议框 `238,147 → 244,692`，血槽超量帧 `3,342 → 0`、同非血槽重复帧 `51 → 0`、槽宽异常 `3,862 → 72`、校验提示帧 `12,053 → 8,252`；全部 `30,920` 帧保持本地 `pending/open` 待人工终审采纳，`labels.pb` 与 741 帧保护真值零改动，`integrity.py --decode`（27 段 / 20,368 张 `.webp`）与 `test_view.py` 全过。经 741 帧历史人工真值实证后正式定调「学生身体框包含可见手持武器与伸出枪管」，已同步至 `baas-tauri@8ff53e79` 中英参考文档与 `BAAS_Cpp@7477bb0` 标注工具链。
- **2026-12-27 日服 Cost Detection 评测集独立入库（ModelScope `Pur1fy/BAAS-Dataset@cbcc0d8c`）**：将本地旧库 `D:\github\datasets\baas_autofight\cost_recognition\JP\` 全部 8 档 `max_cost`（`10.0/10.5/11.0` 3 槽与 `20.0/20.5/21.0/21.5/22.0` 5 槽制约解除 Chokmah，共 **3,456 张** `1280×720` 无损唯一 PNG / `3.74 GiB`，`0` 脏帧 / `0` 隐私泄露）经 `baas_battle_collector.exe --pack-png-sample` 逐字节无重编码打包为 8 个标准 ROS 2 MCAP，独立存放于 **`cost_benchmark/samples/202602*_jp_cost_*_*f/`**（与 `battle_recordings/` 27 局 CN YOLO 录制及标注台物理隔离）；同级提供 `max_cost_frames.parquet`（`3,456×15`）、`dataset_manifest.json`、`baseline_cost_updater_v1.json`、`README.md` 及 `assets/cost_benchmark_bars_1to1.png`，实测记录现行 `CostUpdater` v1 基线（正费用 `3,218/3,218 = 100.00%`、负费用 `Cost Over` `209/238 = 87.82%`、总准确率 `99.16%`，定位 29 条 5 槽负费用 ±0.5 档难例），远端 SHA-256 校验全过。
- **2026-12-26 双目标校准**。原始 61 帧均可读，31 个校准和回归画面已走通联合预览与像素对照。30 帧盲测未用于调参。初始双项确认 0/61，人工复核前不得冻结为真值或用合并旧框的补标结果计算模型召回率。

- **仓库现状与统一 SSOT 上线（2026-12-25 已全量推送至魔搭私有主仓）**：全量私有 SSOT 主仓已切换并全量上线至 **ModelScope `Pur1fy/BAAS-Dataset`**（`private`，国内免代理直连 `6.44 MiB/s` 耗时 `95 min`、0 代理流量、远端审计通过：`1,779` 文件 = `ui_benchmark/` `1,439` PNG + `battle_recordings/` `27/27` MCAP + `labels.pb` + 3 张统计 Parquet，共 `36.68 GiB`）；HF 仓 `Pur1fy/BlueArchive-YOLO-CharacterDetection-dataset` 已打 `legacy-yolo-v1` 标签留底（`cc104aa`）并更新根结构（待确认是否回滚或仅留公开轻量评测仓）。
- **已验证数据与工具基线（`battle-raw-v1-cn-30k`）**：
  - 将原 `741` 张 CVAT 标注图（`2,912` 框、`1` 张负样本、`17` 类）用 `baas_battle_collector.exe --pack-png-sample` 零重编码打包为 `battle_recordings/samples/legacy_cvat_yolo_v1_cn_741f/`（`.mcap = 962.17 MiB`、`labels.pb = 64.4 KB`），通过 `741/741` 帧逐字节 SHA-256 与 `export_yolo_split.py --only-verified` 往返校验（`2,912/2,912` 框最大坐标误差 `0.00e+00`、`1/1` 负样本保留）。
  - 合并首批国服 `26` 局 `30 FPS` 纯战斗 MCAP（`30,411` 帧 / `30,209` 去重无损 PNG / `34.89 GiB` / `71` 名学生，覆盖总力战耶索德×12、制约解除 5 槽×3、主线普通×4、困难×3、特殊委托×2、活动×2，`26/26` 零脏帧且完整回填 `formation`），全仓共 `27` 局 / `31,152` 帧 / `35.83 GiB`。
  - 落地 `yolo_classes.yaml`（严格保留 `0..16` append-only 永不重排）、`baas_battle_recording.proto` `label_source`/`valid_mask` 状态位约定与 `BAAS_Cpp` `sync_battle_index.py` 一键索引同步工具，生成 `24.3 KB` 三表 Parquet 看板（`manifest.parquet`、`tables/class_stats.parquet` `74` 行、`tables/mode_stats.parquet` `8` 桶）+ `dataset_index.pb` + `annotation_tasks.json`。
- **边界说明（仅 YOLO，不建 OCR 数据集）**：本数据集仓及本节点**仅面向 YOLO 角色/Boss 目标检测**；**OCR 暂时不需要构建训练数据集**（OCR 直接基于 PaddleOCR 官方预训练模型升级与推理链路优化推进，详见 [[ai-ocr-upgrade-fast-path]]）。
- **上游依赖链**：当前 `BAAS_Cpp/resources.lock.json` 锁定 `pur1fying/BAAS_resource` `yolo_models-v1.0.0`（`best.onnx` / `best_fp16.onnx` / `data.yaml`），构建期由 `tools/auto_fight_workflow/generate_resources.py` 按 `BAAS_Yolo_v8::_init_yaml()` 同款行序解析 `data.yaml` 嵌入类别元数据。
- **离线预标注粗分类定位器规范（2026-12-26 已归档至 `baas-tauri` `pur1fy_dev` `docs/content/docs/{zh,en}/reference/yolo-dataset-rules.mdx` §8）**：
  - **定位与双轨隔离**：严禁向 `yolo_classes.yaml` 或生产细粒度模型叠标 `person`/`student` 超类（规避 Ultralytics TAL 单 GT 分配冲突与 `BAAS_Yolo_v8` 逐 Anchor `minMaxLoc` 吞噬具体学生）；面向未见/新角色的粗分类定位器仅离线服务 `YoloModelManager` `tier_b`，不进入 `BAAS_Cpp` 实机发版锁。
  - **样本分类与导出映射**：严禁对原始多类导出无脑开启 `single_cls=True`；由导出层按语义白名单动态归并——命中 SchaleDB `students_index_5lang.json` 的全部学生身体框零长尾门槛合并为 `0: student`、`#12 · stu_h_bar` 仅在所选样本全量血条补齐（`frames_missing_hp_bars_with_chars == 0`）时条件联合为 `1: stu_h_bar`，Boss / T.S. 载具 / 召唤物 / 机制灯笼显式剥离框并保留画面作为 `student` 真实负样本；仅准入全员标齐的 `HUMAN_VERIFIED (2)` 帧，严禁喂入局部漏标帧。
- **后续推进**：在魔搭 `Pur1fy/BAAS-Dataset` 网页端为当前 `master` 创建 `battle-raw-v1-cn-30k` 标签（并决定 HF 仓处置方式），落地粗分类定位器派生导出与初版训练，结合现网 `best.onnx` + 离线 `student` 粗定位器 + `formation` 候选名单对 26 局 CN MCAP 执行预标与人工纠偏，并补采 JP/Global 多服战斗 MCAP 与冻结离线黄金评测集（含未见角色留出验证集）。

## 子任务清单

- [x] 固定 24 帧校准、7 帧回归和 30 帧独立盲测清单，完成只读候选检查及人工参考回执流程
- [ ] 检出数据集仓并按 1280×720 无损规范扩充新实装学生/Boss 与高遮挡/技能特效/暗遮罩难例帧，建立基于现网模型的半自动预标与难例回流流程
- [x] 建立按 Boss/关卡会话防数据泄漏的 train/val/test 切分规则与 `data.yaml` 类别向后兼容规范（仅追加不重排既有 ID，对齐 `BAAS_Yolo_v8::_init_yaml()` 与 `generate_resources.py`）
- [ ] 在 `export_yolo_split.py` / `baas-annotator` 落地离线粗分类定位器派生导出模式（SchaleDB 白名单零门槛归并 `0: student`、按血条齐备度条件并入 `1: stu_h_bar`、显式排除 Boss/机制物与局部漏标帧），训练初版离线粗定位模型接入 `YoloModelManager` `tier_b` 加速未见角色预标
- [ ] 冻结 YOLO 离线黄金评测集与分场景指标基线（mAP@50、mAP@50-95、关键角色/Boss 召回率及 Unseen-Student Holdout 未见角色留出集），明确不包含 OCR 数据集

## 关联节点

- **上游依赖**：无（根节点）
- **解锁下游**：[[ai-yolo-train-rect-input]]
