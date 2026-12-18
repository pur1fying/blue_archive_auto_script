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
updated: 2026-12-19
tags:
  - baas-roadmap
  - p0
---

# 5 服实机图像模板补齐（总力战/制约/演习/弹窗）与 x_y_range 尺寸/命名对齐

## 当前上下文与卡点

- **全量静态审计现状**（`src/images/{CN,JP,Global_en-us,Global_zh-tw,Global_ko-kr}`，PNG 总数：CN 770 / JP 593 / en-us 579 / zh-tw 533 / ko-kr 529）：
  - **总力战 P0 阻塞缺口**：`master` 上 `Global_zh-tw` 与 `Global_ko-kr` 仍缺失 `total_assault/` 目录（14 张）且 `Global_en-us` 保留违规下划线 `total_assault_result.png`。**2026-12-19 在 `total-assault-auto-sweep` worktree（`D:\github\blue_archive_auto_script-total-assault-native`，基于 `448709955`，当前未暂存/未提交）已通过 `127.0.0.1:16448` 零消耗无损实截（`pointer_location=0`，`7/6 → 7/6`）补齐并校验 54 张国际服三语 `total_assault/` 模板**（`verify_fixed_templates.py` `OVERALL_OK=True`，54/54 目标 `1.0000`、跨 60 EN / 34 TW / 33 KO 帧 0 误匹配；共 63 张 PNG：EN 24 [改 8 + 增 9]、TW 20 [改 5 + 增 13]、KO 19 [改 5 + 增 13]，含新 `enter-button`、修掉 EN/KO 误匹配 `edit-force` 的 `menu`、2 按钮全灭 `battle-lost-confirm` 左蓝重试、`strategy-info`、`give-up-practice-notice`、`receive-reward-grey` 及 6 张奖励页签模板；三语 `x_y_range/total_assault.py` 均对齐 24 键且该分支已将 `total_assault_result.png` 重命名为 `total-assault-result.png`）。**仍待补采/验收缺口**（未从 PR #668 跨拷）：需 1 张实票的 `give-up-notice`（TW/KO 缺，EN 未实测）、`win-reward-confirm`（TW/KO 缺，EN 未实测且与 2 按钮全灭右黄 `Confirm` 重叠 `1.0000`）、`total-assault-result`（TW/KO 缺，EN 未实测）、`reach-season-highest-record`（KO 缺，EN/TW 未实测）；需 0 票的 `inadequate-ticket`（TW/KO 缺，EN 未实测）；休赛期正样本 `off-season`（EN/TW/KO 仍为 5 服同 SHA 无文字 Arona 副本，待正样本复核）；`use-ticket-notice-insurance`（三语缺，本次 `Preservation Count 1/1` 下 Normal/Hard 未触发）；以及 `JP` `reach-season-highest-record.png`。
  - **制约解除决战 P1 缺口**：`final_restriction_rls/state-close.png` 仅 `JP` 具备，**`CN`/`Global_en-us`/`Global_zh-tw`/`Global_ko-kr` 均缺失**（`module/final_restriction_rls.py:95-100` 回退跳过下次开放时间 OCR）。
  - **演习 / 通行证 / 活动回顾 / 基础弹窗缺口**：`joint_firing_drill` 在 `JP` 完全缺失（`module/joint_firing_drill.py:8` 跳过 JP；`Global_zh-tw` 缺 `sweep-complete.png`、`Global_ko-kr` 缺 `sweep-menu.png`）；**CN 演习已完成左卡 `Assault-open` `(73, 234, 150, 257)` 实机无损补采、`Shooting-lock` `(1046, 238, 1180, 282)` 修正、`Shooting-next.png` 大小写修正、`to_drill` 左卡点击点 `(166, 440)` 更新与单测验证**（`master` @ `77ca85936`、`total-assault-auto-fight` @ `ab61eb545`，剩余 `Assault-fighting`/`Assault-lock`/`Assault-next` 待左卡切换至对应状态时实机补采）；`fdead69c7` 新增的 `event_recap/{stage-locked,switch-event}.png` 已于 `ed5437ab1` 在真机模拟器完成 `JP` 与 `Global_{en-us,zh-tw,ko-kr}` 无损补采并通过国际服情人节双活动端到端全通验收（5 服全部实截齐备，见 [[py-event-recap-story-merge]]）；`pass/` 仅 `JP` 有（`module/collect_pass_reward.py:7`）；`Global_ko-kr` 缺 `purchase_ap/notice.png` 与 `main_page/net-work-unstable.png`；`Global_{en-us,ko-kr}` 缺新版 `main_page/news.png`（`pr/631` 仅采 `zh-tw`）。
  - **`x_y_range` 尺寸不匹配与下划线违规**：`Global_zh-tw` `main_page/news`(32×29 vs 46×42) & `arena/edit-force`(152×28 vs 151×28)；`Global_ko-kr` `group/join-club`(110×35 vs 124×29)、`shop/refresh-unavailable-notice`(162×33 vs 408×69)、`main_page/insufficient-inventory-space`(406×62 vs 346×62)；以及 5 服 `create/` 批量 1–14px 偏差（CN 3 / JP 11 / Global 各 17 张）与 `CN/cafe/happy_face1..4.png` 下划线命名。
- **采集红线**：须使用 `nemu`/`adb`/`uiautomator2` 无损 `1280×720`（禁用 `scrcpy`），**未经明确许可严禁跨服直接复制模板**，严禁留临时/备份 PNG。

## 子任务清单

- [x] **[CN 演习实机修复]** 无损补采并更新 CN `joint_firing_drill/Assault-open.png` `(73, 234, 150, 257)`、修正 `Shooting-lock` `(1046, 238, 1180, 282)`、`Shooting-next.png` 大小写与 `to_drill` 左卡点击点 `(166, 440)`，补齐 `tests/core/test_joint_firing_drill.py` 并通过两帧实机 0 重试验证（`master` @ `77ca85936`、`total-assault-auto-fight` @ `ab61eb545`）
- [ ] **[P0 实机采集]** 提交并收尾国际服 `total_assault/` 剩余缺口（`total-assault-auto-sweep` worktree 已**未暂存**补齐三语 54 张零消耗模板并重命名 `total-assault-result.png`；尚待补采/复核需实票的 `give-up-notice`/`win-reward-confirm`/`total-assault-result`/`reach-season-highest-record` (KO)、0 票 `inadequate-ticket`、休赛期正样本 `off-season`、`use-ticket-notice-insurance` 及 `JP` `reach-season-highest-record.png`）
- [ ] **[P1 实机采集]** 休赛期补采 `CN`/`Global_{en-us,zh-tw,ko-kr}` 的 `final_restriction_rls/state-close.png` 以启用全服自动下次开放时间调度
- [ ] **[P1 实机采集]** 补齐 `Global_{en-us,ko-kr}` 新版 `main_page/news.png`、`Global_ko-kr` `purchase_ap/notice.png` & `main_page/net-work-unstable.png`、`Global_{zh-tw,ko-kr}` 演习扫荡缺口（及按需补采 `JP` 演习与非 JP 服通行证）
- [ ] **[P2 资产体检]** 修复非 `create/` 高风险 `x_y_range` 尺寸不匹配（`Global_ko-kr` 3 处、`Global_zh-tw` 2 处）并逐步清理 5 服 `create/` 尺寸偏差
- [x] **[CN 行动点弹窗坐标修正]** 国服 `src/images/CN/x_y_range/purchase_ap.py` 两处 y `151,182` → `159,190`（1280 空间，下移 8px）；1920×1080 实机截图 TM_CCOEFF_NORMED 相似度 0.4394 → 0.9890（峰值 dy=+8），修复体力不足时「购买行动点」弹窗认不出导致的 600s 超时与整队列中止（PR #664）

## 关联节点

- **上游依赖**：无（根节点）
- **解锁下游**：[[py-total-assault-cpp-runner]]、[[py-open-pr-daily-bugfixes]]
