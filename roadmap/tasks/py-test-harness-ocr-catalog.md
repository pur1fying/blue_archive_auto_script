---
id: py-test-harness-ocr-catalog
title: 任务测试工具、OCR 区域静态清单与 MuMu/Nemu 截图诊断压测
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: master
owner: pur1fy
phase: STAGE 1 · 底层核心
status: done
priority: P1
ready: false
deps:
  - "[[py-headless-service-transport]]"
updated: 2026-12-10
tags:
  - baas-roadmap
  - p1
---

# 任务测试工具、OCR 区域静态清单与 MuMu/Nemu 截图诊断压测

## 当前上下文与卡点

- **代码现状**：`master` @ `26263cc13`（`f4baebf9c` 任务测试器与截图取证、`5750edcbe` Nemu 超时与重连恢复、`79374b4b4` 实时 trace 校验、`50df2b362`/`6d2c2cad9` `AGENTS.md`）；目录覆盖 `tests/{runner,support,self_tests,stress,tasks,core}/`。
- **说明**：为后续 5 服任务回归、无设备配置同步校验与 Nemu 实机排障提供基础设施。

## 子任务清单

- [x] 交付 `python -m tests` 计划执行器、`--check` 只读占用核查、全局 Ctrl+C 强停、自动 OCR 标注取证与人工复核报告（`f4baebf9c`）
- [x] 交付纯静态源码扫描 `tests.tasks.ocr_catalog` 与 7 套无设备 `tests/self_tests/`（含 `test_config_sync.py`、`test_service_worker.py`）
- [x] 交付 MuMu/Nemu 截图压力测试 `tests.stress.nemu_capture` 与 `BAAS_TEST_NEMU_TRACE` 触摸/截图追踪（`5750edcbe`, `79374b4b4`）

## 关联节点

- **上游依赖**：[[py-headless-service-transport]]
- **解锁下游**：[[py-frr-daily-modules-stabilize]]、[[py-rolling-events-maintenance]]
