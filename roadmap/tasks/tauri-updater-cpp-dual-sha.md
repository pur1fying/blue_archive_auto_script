---
id: tauri-updater-cpp-dual-sha
title: BAAS_Cpp 预编译迁至 environment/baas_cpp、双 SHA 检查与 MirrorC 适配
lane: "tauri 更新器 & 文档站"
repo: baas-tauri
branch: origin/feat/autofight-updater-and-runner
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: false
deps:
  - "[[tauri-updater-baasx-core]]"
  - "[[cpp-contract-a-check-cli]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p0
---

# BAAS_Cpp 预编译迁至 environment/baas_cpp、双 SHA 检查与 MirrorC 适配

## 当前上下文与卡点

- **代码现状**：已在 `baas-tauri` `origin/feat/autofight-updater-and-runner` @ `ce23754`（`b49d715` + `dc2b441`，11 files +791/-110）实现桌面 `environment/baas_cpp` 迁移、Android `bin-android/<branch>` + marker 校验、双 SHA 检查与 MirrorC `BAAS_Cpp`/`BAAS_Cpp_cuda` 适配（`crates/baas-updater/src/{repo,workflow,mirrorc,android}.rs`、`crates/baasx-runtime/src/{lib,updates,uninstall}.rs`、`src-tauri/src/{commands,mirrorc_validation,mobile_commands}.rs`）。
- **P0 高冲突风险**：该分支落后 `upstream/dev`（`246f802`）10 个提交，与 `dev` 在 `crates/baas-updater/src/{mirrorc,repo,workflow}.rs` 和 `src-tauri/src/{commands,mirrorc_validation}.rs` 存在大面积重叠修改（`dev` #173/#179/#180 新增了 `backend_source.rs` 并重构 `repo.rs` +1204 行 / `commands.rs` +817 行），亟需合并消解并跑通 `cargo test`。

## 子任务清单

- [x] 桌面 `BAAS_Cpp` 目录无符号链接迁移至 `environment/baas_cpp`，Android 迁至 `bin-android/<branch>` + marker 校验（`b49d715`）
- [x] 桌面/Android/`baasx-runtime` 增加 `BAAS_repo` + `BAAS_Cpp` 双 SHA 检查，支持 Windows x64 MirrorC `BAAS_Cpp`/`BAAS_Cpp_cuda` 及非 SHA release tag（`b49d715`, `dc2b441`）
- [ ] **P0 冲突消解**：合并最新 `upstream/dev`（#173/#179/#180），将双 SHA 逻辑整合进 `backend_source.rs` 与新版 `repo.rs`/`workflow.rs`/`commands.rs` 并跑通 `cargo test`
- [ ] 同步合入 `origin/pur1fy_dev` 并与 `BAAS_Cpp_prebuild` 及 Python 后端新路径联调验证

## 关联节点

- **上游依赖**：[[tauri-updater-baasx-core]]、[[cpp-contract-a-check-cli]]
- **解锁下游**：[[cpp-single-binary-slim-ort]]、[[py-baas-cpp-path-ocr-decouple]]、[[raid-e2e-live]]、[[tauri-raid-workspace-cpp-ui]]、[[tauri-android-service-overlay]]、[[baas-wiki-autofight-updater-docs]]
