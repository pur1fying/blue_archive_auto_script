---
id: raid-e2e-live
title: BAAS Raid 跨仓实机 E2E 联调、多分支合流与首版发布验收
lane: BAAS Raid 前端
repo: baas-tauri
branch: dev / master / main
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: todo
priority: P0
ready: false
deps:
  - "[[tauri-autofight-workbench]]"
  - "[[py-total-assault-cpp-runner]]"
  - "[[cpp-single-binary-slim-ort]]"
  - "[[tauri-android-service-overlay]]"
  - "[[tauri-updater-cpp-dual-sha]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p0
---

# BAAS Raid 跨仓实机 E2E 联调、多分支合流与首版发布验收

## 当前上下文与卡点

- **里程碑定位**：STAGE 3 跨仓合流与实机闭环总验收节点，串联 `BAAS_Cpp`（`pur1fy_dev` → `main`）、`blue_archive_auto_script`（`master` 总力战 Runner + 工作流 API）与 `baas-tauri`（`origin/pur1fy_dev` + `origin/feat/autofight-updater-and-runner` → `dev`）。
- **实机安全底线**：依据 `AGENTS.md` §7，实机联调默认启用模拟战零消耗开关 `BAAS_TA_PRACTICE_ONLY=1`，严禁未经明确许可消耗总力战券/体力/青辉石等不可逆资源。

## 子任务清单

- [ ] 桌面端零消耗实机 E2E：验证更新器安装 `environment/baas_cpp/BAAS_APP` → Python `/api/v1/workflows/local` & `BAAS_TA_PRACTICE_ONLY=1` 模拟战运行 → Contract A `auto_fight_event` 实时高亮 BAAS Raid 状态图
- [ ] Android 实机 APK E2E：验证 `bin-android/<branch>` 拉取与 `bootstrap.py` 14 文件 overlay 挂载 `workflows_router` / `auto_fight_event` 推送
- [ ] 完成三仓主力分支合流：`BAAS_Cpp` `pur1fy_dev` → `main`、`blue_archive_auto_script` 工作流与总力战分支 → `master`、`baas-tauri` 工作台与更新器分支 → `dev`
- [ ] 执行全量跨仓无回归检查（`pytest tests/core`、`tests/self_tests`、`cargo test`、`vitest`、5 服模拟战模板核验）并验收首版 BAAS Raid 集成发布

## 关联节点

- **上游依赖**：[[tauri-autofight-workbench]]、[[py-total-assault-cpp-runner]]、[[cpp-single-binary-slim-ort]]、[[tauri-android-service-overlay]]、[[tauri-updater-cpp-dual-sha]]
- **解锁下游**：无（终端/独立演进节点）
