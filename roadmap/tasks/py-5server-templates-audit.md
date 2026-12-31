---
id: py-5server-templates-audit
title: 5 服实机图像模板补齐（总力战/制约/演习/弹窗）与 x_y_range 尺寸/命名对齐
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: master
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P0
ready: true
deps: []
updated: 2026-12-26
tags:
  - baas-roadmap
  - p0
---

# 5 服实机图像模板补齐（总力战/制约/演习/弹窗）与 x_y_range 尺寸/命名对齐

## 当前上下文与卡点

- **全量静态审计现状**（`src/images/{CN,JP,Global_en-us,Global_zh-tw,Global_ko-kr}`，PNG 总数：CN 770 / JP 593 / en-us 579 / zh-tw 533 / ko-kr 529）：
  - **总力战 P0 阻塞缺口**：`master` 上 `Global_zh-tw` 与 `Global_ko-kr` 仍缺失 `total_assault/` 目录（14 张）且 `Global_en-us` 保留违规下划线 `total_assault_result.png`。**2026-12-19 在 `total-assault-auto-sweep` worktree（`D:\github\blue_archive_auto_script-total-assault-native`，基于 `448709955`，前序路线图同步已提交于 `master` @ `66630574b`）已完成两批国际服三语实截提交（尚未合流 `master`）**：
    - `25b596a09`：通过 `127.0.0.1:16448` 零消耗无损实截（`pointer_location=0`，`7/6 → 7/6`）补齐并校验 54 张三语 `total_assault/` 模板（`verify_fixed_templates.py` `OVERALL_OK=True`，54/54 目标 `1.0000`、跨 60 EN / 34 TW / 33 KO 帧 0 误匹配；当时共 63 张 PNG：EN 24 [改 8 + 增 9]、TW 20 [改 5 + 增 13]、KO 19 [改 5 + 增 13]，含新 `enter-button`、修掉 EN/KO 误匹配 `edit-force` 的 `menu`、2 按钮全灭 `battle-lost-confirm` 左蓝重试、`strategy-info`、`give-up-practice-notice`、`receive-reward-grey` 及 6 张奖励页签模板；三语 `x_y_range/total_assault.py` 均对齐 24 键且该分支已将 `total_assault_result.png` 重命名为 `total-assault-result.png`）。
    - `3541dff3c`：通过精确 1 张实票实截（`7/6 → 6/6`，Normal Perorodzilla）补齐并校验 5 张模板（+4 新增 / 1 替换，**三语累计 67 张 PNG：EN 24 / TW 21 / KO 22**，全部 3 通道 `uint8` BGR、无 `_`、尺寸对齐；5/5 目标 `1.0000`、`rgb20=True`，跨 81 EN [+9 `smoke_en`] / 46 TW / 51 KO 帧 0 意外误匹配）：`Global_en-us/give-up-notice` `(420,289,858,382)`（`438×93`，3 行，替换仅 `0.0036` 的旧 `Quit?`）、`Global_zh-tw/give-up-notice` `(518,303,751,367)`（`233×64`，与 PR #668 重叠 `sim=0.999986`）、`Global_ko-kr/give-up-notice` `(442,304,836,368)`（`394×64`）、`Global_ko-kr/win-reward-confirm` `(744,642,800,676)`（`56×34`，右黄 `[확인]`，按预期与 `19b` 2 按钮全灭右黄一致 `1.0000`，其余 0 误匹配）、`Global_ko-kr/reach-season-highest-record` `(519,152,759,186)`（`240×34`，不含底部黄线）。
    - `ba468be74`（Ref #668）：补齐三语 `inadequate-ticket.png`（修复旧 EN `0.2184 → 1.0000` 并新增 TW/KO `1.0000`）、实机核验 CN 与重裁 EN `use-ticket-notice-insurance.png`（`1.0000`）、移除 4 服废弃 `strategy-info.png`；随后在休赛期三语实机核验 `Global_{en-us,zh-tw,ko-kr}/off-season.png` 均命中 `0.9997`（当前 5 服共 121 张总力战 PNG：CN 26 / JP 26 / EN 24 / TW 22 / KO 23，三语合计 69 张；并已合并 `master` @ `9d1dd1ca8`）。
    - **仍待补采/验收缺口**（低风险非阻塞，未从 PR #668 跨拷）：`Global_zh-tw` `win-reward-confirm`（已有 `normal_task_prize-confirm` 兜底）与 `total-assault-result`；`Global_ko-kr` `total-assault-result`；`Global_{zh-tw,ko-kr}` `use-ticket-notice-insurance` 真机复核；以及 `JP` `reach-season-highest-record.png`。
  - **制约解除决战 P1 缺口**：`final_restriction_rls/state-close.png` 仅 `JP` 具备，**`CN`/`Global_en-us`/`Global_zh-tw`/`Global_ko-kr` 均缺失**（`module/final_restriction_rls.py:95-100` 回退跳过下次开放时间 OCR）。
  - **演习 / 通行证 / 活动回顾 / 基础弹窗缺口**：`joint_firing_drill` 在 `JP` 完全缺失（`module/joint_firing_drill.py:8` 跳过 JP；`Global_zh-tw` 缺 `sweep-complete.png`、`Global_ko-kr` 缺 `sweep-menu.png`）；**CN 演习已完成左卡 `Assault-open` `(73, 234, 150, 257)` 实机无损补采、`Shooting-lock` `(1046, 238, 1180, 282)` 修正、`Shooting-next.png` 大小写修正、`to_drill` 左卡点击点 `(166, 440)` 更新与单测验证**（`master` @ `77ca85936`、`total-assault-auto-fight` @ `ab61eb545`，剩余 `Assault-fighting`/`Assault-lock`/`Assault-next` 待左卡切换至对应状态时实机补采）；`fdead69c7` 新增的 `event_recap/{stage-locked,switch-event}.png` 已于 `ed5437ab1` 在真机模拟器完成 `JP` 与 `Global_{en-us,zh-tw,ko-kr}` 无损补采并通过国际服情人节双活动端到端全通验收（5 服全部实截齐备，见 [[py-event-recap-story-merge]]）；`pass/` 仅 `JP` 有（`module/collect_pass_reward.py:7`）；`Global_ko-kr` 缺 `purchase_ap/notice.png` 与 `main_page/net-work-unstable.png`；`Global_{en-us,ko-kr}` 缺新版 `main_page/news.png`（`pr/631` 仅采 `zh-tw`）。
  - **SchaleDB 共享图标匹配引擎、零偏差标定、批量优化与 5 服 `create/` 物品模板清理（2026-12-20，分支 `feat/auto-formation` @ `18af7aacc..aa512dcd9`）**：新增无头共享包 `core/matcher/`（`engine` 精简至 729 行，内置 3 阶段由粗到精批量 `match_slots_batch`、4 相位 2:1 降采样、`pool_key` 连续缓存、制造零重算品阶回退、`±6 px` 顶边定向扩窗与 `Parallelogram` 斜切暗卡预筛默认 `skip_dimmed=True`）及精简资产包 `src/assets/icon_matcher/`（284 学生头像 + 184 制造材料 + 4 2D 底图 + 516 px 纯底 HSV 带 + 14 份 `zero_bias_v2` 零偏差标定 profile + `manifest.json`）；接入 `module/lesson.py`、`module/create.py` 批量识别与 P2 快捷/制约编队 L1/L2/L3，移除 5 服 783 张旧制造 PNG（净减 1.45 MiB）；并新增统一开发者离线工具链 `develop_tools/icon_matcher/`（`capture` / 仅开发者手动 `sync-schaledb` / `calibrate` / `eval` / `sync-hf` / `smoke`），将 2026-12-19 新采 89 张 5 服日程无损图（`lesson_holdout_20261219`）与最新零偏差资产包按 Git LFS 本地提交至 HF 仓（`e860849`..`895cdca`）。离线全量回归 `multi_ui_v2` `6,712/6,712` Top-1（`FAR = 0`、`BatchDiff = 0`、全 8 视图 `< 0.041 px`）+ 新波次 `lesson_holdout_20261219` 可用房 **`823/823`（`100.00%`）**（国际服三语 `157/157`、`R0` OOG `0/30`、`med_sub=(+0.000,-0.020)`、中位耗时 `10.86 ms`），`pytest tests/core tests/service` 84/84、`tests/self_tests` 77/77、`ocr_catalog` 765 文件 0 错误。
  - **学生练度全量扫描、Canonical 720p 双视图与 5 服 `student/` 模板（2026-12-23，分支 `student_status_scan_report` @ `54058ba99` 已合入 `feat/auto-formation` @ `ca9ceb8e2`，并提交 `dc3edb2d1` 标准化 8 个制造旧拼写键）**：新增 `core/device/resolution.py::to_canonical_720p()` 与 `Baas_thread.get_canonical_frame()` 按帧惰性 720p 视图（零破坏 `latest_img_array`/`ratio`，接入 `compare_image`/`resize_ss_image`）、下沉无状态区域色值与帧差原语至 `core/color.py`/`core/image.py`，并落地 `core/student_status/` + `module/student_status_scan.py` 仅培养项 JSON 扫描器与全 5 服无损实截 `student/{roster-menu,all-tab-selected,detail-basic-info}.png`（共 15 张 PNG + 5 份 `x_y_range/student.py`，`sim=1.0000`）；同期 `dc3edb2d1` 将 `STATIC_DEFAULT_CONFIG` 中 8 个制造材料历史拼写/大小写键对齐为 SchaleDB 标准名并移除 `LEGACY_CRAFTING_KEY_OVERRIDES`。实机全量扫描验收：国际服 `Global_zh-tw` **145/145 映射（0 未映射，40.8s）**、日服 `JP` **215/215 映射（0 未映射，119.3s）**，均完整绕回 `wrapped_to_first_student`；合后 `pytest tests/core` **93/93 通过（7 skipped）**、`test_ocr_evidence` 9/9 通过。
  - **`x_y_range` 尺寸不匹配与下划线违规**：`Global_zh-tw` `main_page/news`(32×29 vs 46×42) & `arena/edit-force`(152×28 vs 151×28)；`Global_ko-kr` `group/join-club`(110×35 vs 124×29)、`shop/refresh-unavailable-notice`(162×33 vs 408×69)、`main_page/insufficient-inventory-space`(406×62 vs 346×62)；以及 5 服 `create/` 批量 1–14px 偏差（CN 3 / JP 11 / Global 各 17 张）与 `CN/cafe/happy_face1..4.png` 下划线命名。
- **采集红线**：须使用 `nemu`/`adb`/`uiautomator2` 无损 `1280×720`（禁用 `scrcpy`），**未经明确许可严禁跨服直接复制模板**，严禁留临时/备份 PNG。

- **2026-12-26 自动编队实机压测与容错加固（`feat/auto-formation` 本地未提交）**：国服 24 轮 `QF 4+2` + `FRR 6+4` 随机换队 + 点击失效注入（单丢点/3 连丢点/20% 随机丢点）实测暴露并修复 6 项实机 Bug（起始技能主槽按物理槽序重排、FRR 5 槽托盘 `x0=268/pitch=86`、起始技能右页滚动位置记忆、Cancel `(516,588)` 点击涟漪洗白 `F5` 红条、选择/滚动条 3 连丢点重试不足与 CN 滚动条绿勾干扰），并新增 O(1) 原地重排快路径与点击等待精简；实测通过率由 **`16/24 (66.7%)` → `24/24 (100.0%)`**，正常换队 `-24.0%`、纯重排 `-70.8% (QF) / -62.7% (FRR)`，`pytest tests/core` **97 passed, 0 failed**。

## 子任务清单

- [x] **[CN 演习实机修复]** 无损补采并更新 CN `joint_firing_drill/Assault-open.png` `(73, 234, 150, 257)`、修正 `Shooting-lock` `(1046, 238, 1180, 282)`、`Shooting-next.png` 大小写与 `to_drill` 左卡点击点 `(166, 440)`，补齐 `tests/core/test_joint_firing_drill.py` 并通过两帧实机 0 重试验证（`master` @ `77ca85936`、`total-assault-auto-fight` @ `ab61eb545`）
- [ ] **[P0 实机采集]** 收尾国际服 `total_assault/` 剩余低风险缺口（`total-assault-auto-sweep` 已提交 `25b596a09`、`3541dff3c` 与 `ba468be74` 并已合并 `master` @ `9d1dd1ca8`，三语共 69 张 / 五服共 121 张 PNG，三语 `inadequate-ticket`、`off-season` 与 CN/EN `use-ticket-notice-insurance` 均已实机验收，已移除 `strategy-info`；仅余 `Global_zh-tw` `win-reward-confirm`/`total-assault-result`、`Global_ko-kr` `total-assault-result`、TW/KO 保险弹窗复核及 `JP` `reach-season-highest-record.png`）
- [ ] **[P1 实机采集]** 休赛期补采 `CN`/`Global_{en-us,zh-tw,ko-kr}` 的 `final_restriction_rls/state-close.png` 以启用全服自动下次开放时间调度
- [ ] **[P1 实机采集]** 补齐 `Global_{en-us,ko-kr}` 新版 `main_page/news.png`、`Global_ko-kr` `purchase_ap/notice.png` & `main_page/net-work-unstable.png`、`Global_{zh-tw,ko-kr}` 演习扫荡缺口（及按需补采 `JP` 演习与非 JP 服通行证）
- [ ] **[P2 资产体检]** 修复非 `create/` 高风险 `x_y_range` 尺寸不匹配（`Global_ko-kr` 3 处、`Global_zh-tw` 2 处；5 服 783 张旧 `create/` 物品模板已随 `core/matcher/` 清理移除）
- [x] **[共享图标匹配引擎与制造/日程/编队接入]** 落地 `core/matcher/` + `src/assets/icon_matcher/`（3.78 MiB），接入 `module/lesson.py` / `module/create.py` 与 P2 编队 L1/L2/L3（含双形态 `LinkedCharacterId`/`StyleId`、点击滚动条翻页、脏筛选自动重置与起始技能），移除 5 服 783 张旧 `create/` 物品 PNG（5.23 MiB），离线 5 服 7,428 槽 0 FAR（`feat/auto-formation` @ `18af7aacc..b2601f933`，`pytest tests/core` 81/81）
- [x] **[图标匹配零偏差标定、三阶段批量优化、开发者 CLI 与新波次盲测入库]** 14 份 `zero_bias_v2` 零偏差标定（全 8 视图 `< 0.041 px`）、精简 `engine.py`（`925→729` 行）并接入三阶段批量匹配与 `±6 px` 顶边扩窗，新增 `develop_tools/icon_matcher/` 统一离线工具链（集成 `multi_ui_v2` 6,712 槽 + 2026-12-19 89 图 `lesson_holdout_20261219` 823/823 可用房 100% 盲测门禁）、`manifest.json` 与 `core/matcher/README.md`，同步 HF LFS 仓（`e860849`..`895cdca`）（`feat/auto-formation` @ `039f64447..aa512dcd9`，`pytest tests/core tests/service` 84/84、`tests/self_tests` 77/77）
- [x] **[CN 行动点弹窗坐标修正]** 国服 `src/images/CN/x_y_range/purchase_ap.py` 两处 y `151,182` → `159,190`（1280 空间，下移 8px）；1920×1080 实机截图 TM_CCOEFF_NORMED 相似度 0.4394 → 0.9890（峰值 dy=+8），修复体力不足时「购买行动点」弹窗认不出导致的 600s 超时与整队列中止（PR #664）
- [x] **[学生练度全量扫描、Canonical 720p 双视图与 5 服学生页模板]** 落地 `to_canonical_720p()` / `Baas_thread.get_canonical_frame()`、`core/{color,image}.py` 区域原语、`core/student_status/` + `module/student_status_scan.py` 及 5 服 15 张无损实截 `student/` 模板；实机通过 `Global_zh-tw` 145/145（40.8s）与 `JP` 215/215（119.3s）100% 映射全量扫描，并顺带标准化 `STATIC_DEFAULT_CONFIG` 8 个制造旧拼写键、移除 `LEGACY_CRAFTING_KEY_OVERRIDES`（`54058ba99` / `ca9ceb8e2` / `dc3edb2d1`，`pytest tests/core` 93/93 通过）

## 关联节点

- **上游依赖**：无（根节点）
- **解锁下游**：[[py-total-assault-cpp-runner]]、[[py-open-pr-daily-bugfixes]]
