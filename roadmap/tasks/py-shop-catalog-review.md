---
id: py-shop-catalog-review
title: 商店目录快照与购买清单确认
lane: BAAS Python 后端
repo: blue_archive_auto_script
branch: codex/shop-catalog-review / dev
owner: Kiramei
phase: STAGE 2 · 模块实现与端侧适配
status: done
priority: P1
ready: false
deps:
  - "[[py-headless-service-transport]]"
  - "[[tauri-client-core-v013]]"
updated: 2026-12-18
tags:
  - baas-roadmap
  - p1
---

# 商店目录快照与购买清单确认

## 当前上下文与卡点

- 上游 [#638](https://github.com/pur1fying/blue_archive_auto_script/issues/638) 记录了旧清单 14 格和新价格表 16 格导致任务中止的问题。后端 [#669](https://github.com/pur1fying/blue_archive_auto_script/issues/669) 与客户端 [#216](https://github.com/Kiramei/baas-tauri/issues/216) 同步跟踪等长调序、改价和跨服变更。
- 客户端 [PR #217](https://github.com/Kiramei/baas-tauri/pull/217) 已合入 `dev`（`b5d60534`）。后端 [PR #670](https://github.com/pur1fying/blue_archive_auto_script/pull/670) 已转为正式 PR，购买保护代码（`aa9ba13d`）待 pur1fying 审核，尚未合入 `master`。
- 普通商店与战术对抗赛商店分别保存商品目录。无勾选时直接更新。有勾选的旧档若缺少快照，等长时建立基线，长度不符时由用户重选。确认前保留原清单并跳过该商店。
- `tests/core/test_shop_config_snapshot.py` 通过 18 项检查，覆盖 Sync 保存、服务重启和运行中下次执行商店任务时读取已确认清单。界面复用配置页分组、开关与商店网格，用隔离配置验证国际服 30AP、60AP 从第 7、8 格移到第 1、2 格，第 3 格新增商品默认不买。未执行游戏内购买。

## 子任务清单

- [x] 统一服务初始化与购买前的目录检查，保留每个配置档上次确认的商品与勾选。
- [x] 对照名称、价格、货币和重复项顺序，展示增删与位置变化。原勾选涉及改价或替换时要求确认。
- [x] 在三端共用商店界面支持稍后处理、重新打开和完整网格，使用同一次 Sync 补丁保存定长清单与目录。

## 关联节点

- **上游依赖** [[py-headless-service-transport]]、[[tauri-client-core-v013]]
- **解锁下游** 无
