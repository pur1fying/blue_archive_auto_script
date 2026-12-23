---
id: py-total-assault-cpp-runner
title: 总力战三模式重构、BAAS_Cpp 自动战斗 Runner 与 default_config 契约同步
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: total-assault-auto-sweep / total-assault-auto-fight
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: false
deps:
  - "[[py-workflows-api-events]]"
  - "[[py-5server-templates-audit]]"
  - "[[cpp-contract-a-check-cli]]"
updated: 2026-12-19
tags:
  - baas-roadmap
  - p0
---

# 总力战三模式重构、BAAS_Cpp 自动战斗 Runner 与 default_config 契约同步

## 当前上下文与卡点

- **已有进展（Windows `total-assault-auto-sweep` worktree @ `3541dff3c`）**：`c45e91127`..`448709955` 已重写 `module/total_assault.py` 并扩展 `core/config/default_config.py` / `generated_user_config.py`，支持 `manual_only`/`auto`/`manual_high` 三模式、留票与送票兼容、三段跨赛季调度、未完成续打/放弃、JP/Global 实票弹窗处理与零消耗模拟战开关；`master` 上目前仍为旧禁用态，尚未合流。
- **2026-12-19 国际服实机验证与修复（`D:\github\blue_archive_auto_script-total-assault-native`，已提交 `25b596a09` + `3541dff3c`，前序路线图同步已提交于 `master` @ `66630574b`）**：针对 `448709955` 在 `Global_{en-us,zh-tw,ko-kr}` 真机（`127.0.0.1:16448`，Perorodzilla）暴露的 P0/P1 问题，已完成 `module/total_assault.py` 手术式修复（`+91/-35`，随 `25b596a09` 连同 [[py-5server-templates-audit]] 54 张零消耗三语模板提交，`core/Baas_thread.py` 与 `core/config/*` 未动）：移除模拟总力战残留的 `_SERVER_UI["Global"]` 覆写并继承 `_BASE_UI`（`ticket_region=(938,108,1010,138)`、`row_pitch=134`、`ongoing_btn=(1157,219)`）及删除 `has_unfinished_fight` 模拟分支；新增 `_LOCALE_UI` + `_get_ui()` 按三语 `enter-button` 紧框映射到共享难度 OCR 框 `x=668..786, y=166..196`（避开 Boss 竖边 `~790`）并规范化 `"Very Hard"`；为 Global 改用语言无关的 `_has_unusable_banner()`（突击位红带上下跳变 + 支援位纯红底栏，兼容残编与红衣学生如切里诺/椿，CN/JP OCR 路径保持不变）；2 按钮全灭 `battle_lost_confirm=(772,659)`（匹配左蓝 `Restart`，保留 `normal_task_fail-confirm` `(640,658)` 处理 1 按钮撤退与 `Tip!`）；修正 `room_close=(1151,136)`、`sweep_plus=(1043,289)`、`enter_room=(1075,545)`、`practice_room=(790,544)`、`give_up_btn=(778,544)`；`detect_rank_reward_window` 追加 `–`（保留 `y0=578`）；`_is_last_season_day` 修复 Global 固定 `19:00 UTC`（`reset_tz_hours=9`）日切；修复 `_parse_season_period` 跨年开赛前偏移并在 `_resolve_next_season_open_dt` 增加 60 天 OCR 误读上限；调整 `co_detect` 弹窗由深到浅排序。已通过 `verify_code_fixes.py`（`264/264 PASS`）、独立只读审计（0 阻塞、`py_compile`/`ocr_catalog`/`git diff --check` 通过、`tests/self_tests` 58/59 仅剩既有 `test_nemu_stress.py:100`）与 EN 零消耗实机冒烟（`7/7 PASS`，含完整 Normal 模拟战 E2E `83.66s`）。随后完成 **1 票实机验证**（`7/6 → 6/6`，Normal Perorodzilla，`Kr` 实打通关 `45.3s` / `951,176` 分 / `+40` 币，0 领奖，AP/信用点/青辉石 0 消耗，收尾切回 `En`）：`is_formation_usable()` 在 KO 实机区分撤退后不可用 2 队（`False`）与可用 1 队（`True`）；三语（EN/TW/KO）`is_sweep_available()` 均为 `True` 且 `sweep_plus (1043,289)` 实点 OCR `'1' → '2'`（未扫荡）、`is_reward_claimable()` 均为 `True`（`receive-reward-grey` 被 `rgb20=False` 拒绝，`d≈130–134`）、`detect_highest_unlocked_difficulty(7)` 均返回 `[Normal(0), Hard(1)]`（`best=1, locked_next=True`）；`use-ticket-notice`（`en_01`）与 KO 战后 `battle-win-confirm` 均 `1.0000`（Normal 通关依次经过 `Battle Complete` → `보상 획득!` → `시즌 최고 기록 달성!`，未弹出独立 `total-assault-result`）。新裁 5 张 1 票模板已提交于 `3541dff3c`（三语共 67 张 PNG，5/5 `1.0000`、0 意外误匹配）；待推送并变基合流 `master`。
- **变基与 PR #668 核查**：`total-assault-auto-sweep`（`3541dff3c`）相对 `master`（`66630574b`）存在 2 处合并冲突（`core/Baas_thread.py` 对比 `master` `core/main_page.py` 拆分 `2fbf9532c`，以及 `module/total_assault.py` `MAIN_PAGE_BUS_BUTTON`），且早于 `1961b17d2`（无头 `config_set.py`）与 `2180fe8a9`（`main_page_news` 多尺度）等提交。PR #668（`e3c5922a7`）仍为旧禁用态（`return True`）且含过期 `get_region_res` 签名、`time.sleep(1)`、奖励 `rgb_ends` 对调、缺 `LUNATIC` 及过期 EN `total-assault-info.png`（`0.3766`）/TW `win-reward-confirm.png`（裁左蓝按钮）；仅其 `room_close=(1151,136)` 与 2 按钮全灭左蓝 `Restart` → `(772,659)` 约定已验证并采纳。
- **剩余缺口**：尚缺 `cpp_workflow` 开关与按难度轴绑定配置（需对齐 `baas-tauri` `TacticalConfig.tsx` 并重新运行 `develop_tools/generate_dataclass_code.py`），以及 Python 端 `BAAS_APP` 自动战斗子进程 Runner（传入 `--event-stream --workflow-id --run-id --parent-pid` 并将 Contract A NDJSON 事件转发至 [[py-workflows-api-events]]）。

## 子任务清单

- [x] 在 `total-assault-auto-sweep` 分支重写 `module/total_assault.py` 并扩展 `default_config.py` / `generated_user_config.py`（三模式 `manual_only`/`auto`/`manual_high`、留票/送票兼容、三段跨赛季调度、模拟战与 JP/Global 实票弹窗，`c45e91127`..`448709955`）
- [ ] 补齐 `cpp_workflow` 开关与按难度轴绑定配置（对齐 `baas-tauri` `TacticalConfig.tsx`）并重新运行 `develop_tools/generate_dataclass_code.py` 同步 dataclass
- [ ] 实现 Python 端 `BAAS_APP` 自动战斗子进程 Runner（定位 `environment/baas_cpp/BAAS_APP` / Android `bin-android/<branch>`、解析 Contract A NDJSON 推送至 [[py-workflows-api-events]]），补齐单测与 5 服实机模拟战验收后合流 `master`

## 关联节点

- **上游依赖**：[[py-workflows-api-events]]、[[py-5server-templates-audit]]、[[cpp-contract-a-check-cli]]
- **解锁下游**：[[py-baas-cpp-path-ocr-decouple]]、[[raid-e2e-live]]
