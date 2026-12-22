# 定时改设置 (`baas.scheduled-settings`)

内置插件。按日期 / 时间自动改写当前配置档的 `config.json` 与 `event.json`，改完即生效（新版后端热加载配置与调度事件，无需重启）。

## 功能

- **月卡时间段**：填「月卡到期日」，到期日次日 04:00（本机时间）起自动切到无月卡状态，之前保持有月卡状态。
  - 有月卡：`悬赏通缉 5,5,5` + `悬赏任务` 启用；`学院交流会 5,5,5` + `交流会` 启用
  - 无月卡：`悬赏通缉 2,2,2` + `悬赏任务` 启用；`学院交流会 2,2,2` + `交流会` 关闭
- **体力方案**：预存一组体力相关字段（咖啡厅每小时奖励、竞技场商店买 30/60 AP、商店刷新次数、普通/困难关清体力优先级、活动扫荡关卡数、每日特别委托次数）与 5 个任务开关（查收邮箱 / 普通关清体力 / 困难关清体力 / 活动扫荡 / 每日特别委托），可立即应用，也可排定到某个时间点套用一次。
  - 方案之间同名覆盖、异名新建；排定时记录方案快照，之后改方案不影响已排定的条目
  - 优先级字段会同步重算扫荡队列（`unfinished_normal_tasks` / `unfinished_hard_tasks`）
- **计划任务**：Windows 计划任务 `BAAS_ScheduledSettings` 每 5 分钟调一次 `scheduled_settings.py --due`（`StartWhenAvailable`，错过后补跑）；由插件动作「写入/更新计划任务」创建或更新。

## 文件

- `plugin.json` / `main.py` / `scheduled_settings.py`：插件本体，仅用标准库（计划任务可直接用任意 Python 3.8+ 运行）
- 运行数据（不随仓库提交）：
  - `config/<id>/plugins.json`：插件设置（月卡到期日 / 自动切换开关）
  - `scheduled_settings/<id>.json`：排定队列、执行记录、月卡已应用状态、已装任务信息
  - `scheduled_settings/plans.json`：体力方案与各配置最近应用的方案
  - `scheduled_settings/apply.log`：每次到点检查/应用的日志
- 每次写 `config.json` / `event.json` 之前都会留一份 `.bak_<时间戳>`，保留最近 50 份

## 宿主侧接口

`service/api/power_plans.py` 提供面板数据与操作，`service/api/commands.py` 分发以下命令（前端 `baas-tauri` 的「体力方案」面板调用）：

`power_plans_state` / `power_plan_save` / `power_plan_delete` / `power_plan_apply` / `monthly_apply` / `power_plan_schedule` / `power_plan_schedule_cancel` / `power_plan_schedule_run`

## 手动验证

```bash
python service/plugins/bundled/baas.scheduled-settings/scheduled_settings.py --due --dry-run
```
