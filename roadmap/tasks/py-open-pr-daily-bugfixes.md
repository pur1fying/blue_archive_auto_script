---
id: py-open-pr-daily-bugfixes
title: "社区待合入修复 PR 审阅收口（#631/#642）与仓库/工作树卫生清理"
lane: "日常/活动 & 附属资产"
repo: blue_archive_auto_script
branch: master / pr/642 / fix/android-global-language-241
owner: pur1fy
phase: STAGE 2 · 模块实现与端侧适配
status: in_progress
priority: P1
ready: false
deps:
  - "[[py-5server-templates-audit]]"
updated: 2026-12-26
tags:
  - baas-roadmap
  - p1
---

# 社区待合入修复 PR 审阅收口（#631/#642）与仓库/工作树卫生清理

## 当前上下文与卡点

- [PR #678](https://github.com/pur1fying/blue_archive_auto_script/pull/678)（MiohalationM）改用条件变量等待视频帧，macOS SHM 空闲时阻塞等待。流退出时清除存活标记并唤醒截图线程（`5e9fe6967`），同样处理解码器初始化失败（`e10ea97b2`）。Redmi K30 验证连续截图、停止、断流和注入解码异常，另在本地模拟初始化失败。macOS SHM 原生测试 10/10 通过。

- [Kiramei/baas-tauri#241](https://github.com/Kiramei/baas-tauri/issues/241) 在本地分支 `fix/android-global-language-241` 修复（后端 `bc0f0392f`，客户端 `9786653a`）。Android 通过 Shizuku 读取游戏 `DeviceOption`，按配置档支持手动选择语言。MuMu 使用 0.0.14.post2 和 0.0.15 的 APK 适配代码验证。国际服安装包实读英文，隔离测试包验证繁中、韩文、英文与超时重启。繁中邮箱模板回放命中 `mail_menu`，尚未在荣耀手机上跑完整收件任务。

- **已完成（社区 PR #675 macOS 运行时兼容合入）**：2026-12-23 将 `pr/675`（`MiohalationM:fix/macos-adb-and-ocr-runtime`，`e232a3777`、`23c2f7cf8`）无冲突合入 `master`（`1594f41d3`），补齐 macOS Finder/Dock 最小 `PATH` 下 `adb` 兜底探测（`core/device/adb_path.py`，接入 `core/device/connection.py` 与 `service/remote/scrcpy.py`）、`BAAS_ocr_server` 跨 POSIX 原生 `os.chmod` 执行权限补齐与 macOS 31 字节 POSIX SHM 名称确定性规范化（`core/ocr/baas_ocr_client/Client.py`、`core/Baas_thread.py`），并补充 `Baas_ocr.create_shared_memory` 返回状态码校验（`core/ocr/ocr.py`）与单元测试（`tests/self_tests/test_macos_{adb_path,ocr_runtime}.py`）；`py_compile`、`tests/core/ocr/test_subprocess_lifecycle.py`（14/14）与 `tests.tasks.ocr_catalog`（744 files，0 parse errors）全通过，本机 macOS 实测确认 30/31 字节 `ENAMETOOLONG` 边界。
- 2026-12-18 在 `master` 工作区回退此前制造缺券的超时+OCR 兜底写法，改为无损实截国服 `create_insufficient-acceleration-ticket-notice`（`src/images/CN/create/insufficient-acceleration-ticket-notice.png`，`196×30`，`(534, 255, 730, 285)`）并经 `co_detect()` 直接识别关闭、仅本轮停用加速券，已本地提交 `85e06b418`（国服 MuMu 实机零消耗验证 7 券/需 9 券、`1.071s` 返回 `(['unfinished']*3, False)`；其余服待实截）。同日为商店配置迁移补充按 profile 持久化的目录快照字段（`TacticalChallengeShopCatalog` / `CommonShopCatalog`，同步 `generated_user_config.py`），并将 `DEFAULT_CONFIG` 商店默认长度对齐国服（16/24）；在 `ConfigInitializer.check_and_update_user_config()` 中实现：新建/全 0 静默补齐、等长非 0 回填基线、不等长无快照或快照变化时完整保留原快照与原勾选（`pytest tests/core` 64/64 通过）。已本地提交 `a1ad115e9`（未入库 `tests/core/test_shop_config_snapshot.py`）；此前 2026-12-16 的 `module/shop/*` 尾部补 0 改法已回退，待下一步补充安全跳过购买并联动 `baas-tauri` 差异迁移弹窗（交互原型已完成）。

- **已完成（国际服启动公告全 DPI 适配）**：`master` 提交 `2180fe8a9`（`fix(global,news): add multiscale home icon matching across Android DPIs`，`Ref #631` / `Ref #649`）通过实机（180 dpi）与 PR #649（~213 dpi）、`baas-tauri#185`（240 dpi）四方对照，定位国际服公告为随 Android DPI 缩放的 WebView；修正 `Global_zh-tw/x_y_range/main_page.py` 错位坐标至 `(38, 85, 70, 114)`，新增 `core.image.search_in_area_multiscale()` 复用三语现有 `home` 模板覆盖 150–330 dpi，统一 `core.picture.deal_with_pop_ups()` 走 `match_img_feature()` 并将关闭点击点同步至 `(1222, 42)`（`pytest tests/core` 44 passed、`tests/self_tests` 60 OK，三套真实 DPI 截图得分 0.955–1.000 全通过）；Steam 居中弹窗样式留待后续单独采集无损模板扩展。
- **已完成（PR #641 初始化失败上报吸收）**：在 [[py-baas-cpp-path-ocr-decouple]] 全路径去 `service/injection.py` 重构中已同步实现 OCR 初始化失败状态广播与 Android Overlay 双向兼容防护（`1961b17d2`，`tests/self_tests/test_startup_status.py` 3/3 通过），推送后可关闭 `#641`。
- **已完成（制造滑动识别崩溃、制造次数持久化与跨零点误重置修复）**：`master` 提交 `9f5d1a4c4`（`fix(create,core): stabilize material list swipe, persist craft counts, and fix midnight daily reset`），排查国服制造 Phase 3 日志与 MuMu (`nemu`) 实机定位三处根因：(1) `core/device/control/nemu.py` 启用 `duration` 计时后 `duration=0.05` 在 Windows 15.6ms 时钟粒度下被压进 47ms/3 tick 导致 `dy=0`，且 `module/create.py` `swipe_item_list_get_y_diff()` 搜索下界硬编码 `482 < y2 (503)` 且未校验 `position is False` 引发 `TypeError: 'bool' object is not subscriptable`，已为 `NemuControl.swipe` 加 `0.1s` 下限保护、将制造列表滑动调为 `duration=0.5`、扩展检索下界并补齐 `position is False` 与空行兜底；(2) `module/create.py` 修改深拷贝 `self.config.alreadyCreateTime` / `create_item_holding_quantity` 后仅调 `self.config_set.save()` 导致从未写盘，改为通过 `self.config_set.set(...)` 持久化；(3) `core/config/daily_refresh.py` `daily_config_refresh()` 跨午夜（`00:36 < 04:00`）误判换日清零 `alreadyCreateTime`，改为按 `timedelta(hours=daily_reset)` 偏移判日并补充 `tests/core/test_daily_refresh.py`（CN 实机 Phase 3 滑动识别与写盘通过、`pytest tests/core` 50/50、`tests/self_tests` 63/63、`ocr_catalog` 0 parse errors）。
- **待合入分支**：`pr/642`（`3fed1e2d6`, `wx40217`, 修复国服每日免费体力售罄后未结束问题，改 `module/collect_daily_free_power.py` 与 `service/plugins/hoard_sources.py`）。
- **仓库卫生**：过期 worktree `/Users/pur1fy/Desktop/github/copilot-worktrees/blue_archive_auto_script/pur1fying-literate-engine`（`f9cd9cc28`, ahead=0, 已是 `master` 祖先）可清理；`master` 工作区存留 2 个预存未提交删除（`develop_tools/test/test_secret_redaction.py` 与 `docs/assets/report/find_config.png`）待确认处置；另有历史 `pr/318..pr/548` 与 `test_android_ocr` 可归档清理。

## 子任务清单

- [x] 复核 #678 的 macOS SHM 唤醒与 scrcpy 截图等待，修复解码器初始化失败时的阻塞。
- [x] 修复 Android 国际服语言检测与超时恢复，验证配置档语言选择（Kiramei/baas-tauri#241）
- [ ] 复核并合入 `pr/642`（CN 免费体力礼包售罄防死循环 + `hoard_sources.py` 同步）
- [x] 完成国际服 Android 全 DPI `main_page_news` 多尺度 `home` 适配并提交 `master`（`2180fe8a9`，替代单一 DPI 的 `pr/631` 与 `pr/649`）
- [x] 修复制造模块滑动识别崩溃（`NemuControl.swipe` 最小步进下限 + `swipe_item_list_get_y_diff` 检索区间/兜底）及 `alreadyCreateTime` / 持仓持久化与跨零点误重置（`9f5d1a4c4`，CN 实机 + `tests/core` 50/50）
- [ ] 确认处置 `master` 上 2 个预存未提交文件删除，移除已合入的历史 worktree `pur1fying-literate-engine` 及废弃 `pr/*` 分支
- [ ] 复核并合入社区 PR #665（`sweep_normal_task` 空清单时按 `mainlinePriority` 重新生成；仅在 `solve()` 首轮尝试生成，恢复重试不重复消耗体力）
- [x] 完成商店选项长度兼容（本地回归）与国服制造缺券模板 `co_detect()` 适配（CN 实机零消耗验证通过）
- [x] 复核并合入社区 PR #675（macOS Finder 启动 `adb` 路径兜底探测、`BAAS_ocr_server` 跨 POSIX `os.chmod` 权限补齐与 31 字节 POSIX SHM 名称规范化 + `create_shared_memory` 状态码校验，`1594f41d3`，来源 `MiohalationM`）

## 关联节点

- **上游依赖**：[[py-5server-templates-audit]]
- **解锁下游**：无（终端/独立演进节点）
