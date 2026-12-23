---
id: cpp-single-binary-slim-ort
title: Conan 单文件 BAAS_APP 打包、四平台 Slim ORT 与 pur1fy_dev 合流发版
lane: cpp自动战斗
repo: BAAS_Cpp
branch: pur1fy_dev
owner: pur1fy
phase: STAGE 3 · 跨仓联调与合流
status: in_progress
priority: P0
ready: false
deps:
  - "[[cpp-contract-a-check-cli]]"
  - "[[cpp-authoring-wasm-mcp]]"
  - "[[tauri-updater-cpp-dual-sha]]"
updated: 2026-12-11
tags:
  - baas-roadmap
  - p0
---

# Conan 单文件 BAAS_APP 打包、四平台 Slim ORT 与 pur1fy_dev 合流发版

## 当前上下文与卡点

- **代码现状**：`BAAS_Cpp` `pur1fy_dev`（已推进至 `f39c1ca`，工作区含未提交的可复用 Slim ORT 自动化 + 5 语种 OCR 裁装改动）已交付 Conan 多平台构建、静态链接 OpenCV/最小 H.264 FFmpeg/simdutf + dead-strip、4 平台精简算子 ONNX Runtime `1.22.1-slim1`（tag `prebuilt-ort-1.22.1-slim1`）与单文件 `BAAS_APP` 打包（`d88c825`, `3928552`, `4153f34`, `1d92dbf`, `a802f04`, `c9dbf4e`..`cf7cd7a`）；并已完成可复用 `workflow_dispatch` 化 `build_slim_onnxruntime.yaml`（`rescan_models=true` 驱动 `generate_ort_ops_config.py --static-json --probe-optimized`、`verify_and_package_slim_ort.py --static-json`、`update_ort_recipe_from_release.py` 与可选 `open_recipe_pr`）及 `resource/static.json` + `stage_prebuild_package.py` 5 语种 OCR 严格白名单裁装（剔除 `ru-ru`/`zh-cn_v3`/`ppocr_keys_v1.txt`/`configs.txt`，`ocr_models` 由 `74.98` 降至 `56.18 MiB`，本地 `windows-x64` 完整包 `90.87 MiB` / ZIP `73.27 MiB`，16/16 CTest 与 CLI 冒烟通过，同步更新 `baas-tauri` 中英 `cpp-architecture.mdx`）。
- **P0 发版卡点**：`baas_cpp_release.yaml` 在 `pur1fy_dev` 分支上设置 `publish_channel=none`（仅合入 `main` 才会同步 `BAAS_Cpp_prebuild` `-dev` 分支，仅打 `v*` tag 才会发布 GitHub Release、MirrorChyan 与 `baas-afw-wasm.tar.gz`）；同时 `apps/BAAS/cmake/Version.cmake` 仍停留在 `1.1.5` 需同步递增。

## 子任务清单

- [x] 替换为 Conan 多平台构建，精简无用 IPC/LZ4，源码编译最小 H.264-only FFmpeg 并静态链接 OpenCV/FFmpeg/simdutf + dead-strip（`d88c825`, `4153f34`, `1d92dbf`, `a802f04`）
- [x] 建立 4 平台（Win CPU/CUDA、Linux x64、macOS arm64）精简算子 ONNX Runtime 预构建工作流并切换默认版本至 `1.22.1-slim1`（`c9dbf4e`..`cf7cd7a`）
- [x] 闭环可复用 Slim ORT 扫描→构建→配方同步流水线（`generate_ort_ops_config.py --static-json --probe-optimized`、`update_ort_recipe_from_release.py`、`verify_and_package_slim_ort.py --static-json`、`workflow_dispatch` 化 `build_slim_onnxruntime.yaml`）并按 `resource/static.json` 剔除发行包冗余 OCR 语种（`ru-ru`/`zh-cn_v3`，`ocr_models` `74.98 → 56.18 MiB`，win-x64 `90.87 MiB` / ZIP `73.27 MiB`，16/16 CTest 通过）
- [x] 桌面发布收口为单一 `BAAS_APP` 并启用 `pur1fy_dev` CI 验证（`3928552`）
- [ ] 将 `pur1fy_dev`（23 commits）合并至 `main`，触发 `BAAS_Cpp_prebuild` `-dev` 分支同步（`baas-app-{windows-x64,linux-x64,macos-arm64}-dev`）
- [ ] 更新 `apps/BAAS/cmake/Version.cmake`（当前仍 `1.1.5`）并打 `v*` tag 发布稳定版 GitHub Release / MirrorChyan，与 `baas-tauri` `crates/baas-updater`（安装至 `environment/baas_cpp`）及 Python 端 Runner 联调验收

## 关联节点

- **上游依赖**：[[cpp-contract-a-check-cli]]、[[cpp-authoring-wasm-mcp]]、[[tauri-updater-cpp-dual-sha]]
- **解锁下游**：[[py-baas-cpp-path-ocr-decouple]]、[[raid-e2e-live]]、[[tauri-autofight-wasm-mcp]]、[[baas-wiki-autofight-updater-docs]]、[[go-baas-openapi-persistence]]、[[go-baas-validator-cli-to-cgo]]、[[ai-model-quantization-slim-ort]]
