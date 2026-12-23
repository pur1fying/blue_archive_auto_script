# BAAS 跨仓路线图 Obsidian Vault 使用与维护指南

本目录（`roadmap/`）是 BAAS 多仓库体系（`BAAS_Cpp`、`blue_archive_auto_script`、`baas-tauri`、`GO_BAAS`、`baas-auto-fight-webui`、`BlueArchive-YOLO-CharacterDetection-dataset`）的统一研发进度与依赖路线图 Vault，以 `tasks/` 下的原子任务卡片作为**单一事实源（Single Source of Truth）**，并派生出 Canvas 依赖图、Kanban 看板、Obsidian Bases 动态表与静态 Markdown 总表。

## 1. 在 Obsidian 中打开（macOS / Windows）

1. 启动 Obsidian，点击 **Open folder as vault（打开本地文件夹作为仓库）**。
2. 选择挂载 `blue_archive_auto_script` **`master` 分支**的 worktree 下的 `roadmap/` 目录：
   - macOS：`/Users/pur1fy/Desktop/github/blue_archive_auto_script/roadmap`
   - Windows：`D:\github\blue_archive_auto_script-total-assault\roadmap`（或主工作区切回 `master` 后的 `D:\github\blue_archive_auto_script\roadmap`）
   - 多 worktree 环境下固定只在一个挂载 `master` 的目录打开与提交 `roadmap/`，避免多分支并行修改看板冲突。
3. 打开首页 [[00-总览看板]] 开始浏览。

### 插件配置建议

- **核心插件（内置，务必启用）**：
  - **Canvas**：打开 [[01-节点推进图.canvas]] 查看 7 泳道 × 4 阶段跨仓 DAG 依赖推进图。
  - **Bases**（Obsidian 1.9+ 内置）：打开 [[03-进度总表.base]] 使用「全部节点 / ⚡ 当前可推进 / P0 关键路径 / 👤 按责任人」4 个实时动态视图。
  - **Properties / Backlinks / Outgoing Links**：查看节点属性与上下游反向链接。
- **推荐社区插件（可选）**：
  - **Kanban**（`obsidian-kanban`）：将 [[02-开发看板]] 渲染为可拖拽的 6 列看板；未安装该插件时，该文件依然是完全可读的原生 Markdown 清单。
- **GitHub / 纯文本预览**：
  - 直接查看 [[00-总览看板]] 与 [[03-进度总表]] 即可在 GitHub 网页端获得完整统计表与节点明细。

## 2. 目录结构与文件职责

| 文件 / 目录 | 角色 | 说明 |
| --- | --- | --- |
| `tasks/` | 单一事实源 | 每个研发节点一份独立 Markdown（YAML frontmatter + 上下文/卡点 + 子任务清单 + 上下游链接） |
| [[00-总览看板]] | 首页仪表盘 | 全仓汇总统计、P0/P1 聚焦清单、未合入分支风险雷达、5 服实机采集清单与未检出/归档仓说明 |
| [[01-节点推进图.canvas]] | 依赖推进图 | 严格遵循 JSON Canvas v1.0，7 条垂直泳道分组（`cpp自动战斗` / `BAAS Python 后端` / `BAAS Raid 前端` / `tauri 更新器 & 文档站` / `GO BAAS 服务端` / `日常/活动 & 附属资产` / `AI 模型与数据（YOLO / OCR）`）× 4 列阶段、零重叠网格、按状态着色的 `text` 摘要卡片（直显中文标题、元数据与核心要点，点击标题直达对应任务卡） |
| [[02-开发看板]] | 状态流转看板 | Obsidian Kanban 格式，6 列精准映射任务状态与就绪度 |
| [[03-进度总表.base]] | 动态多维表 | Obsidian Bases 配置文件，实时读取 `tasks/` frontmatter，含 4 个预设过滤/分组视图 |
| [[03-进度总表]] | 静态总表 | GitHub 友好的纯 Markdown 全量明细表与子任务计数 |
| `roadmap/.gitignore` | Vault 隔离规则 | 仅忽略本机 Obsidian 瞬态缓存与布局，确保路线图正文可随 Git 协作同步 |

## 3. Git 同步策略与仓库红线

- **严格遵守仓库根红线（`AGENTS.md` §3）**：**严禁创建或提交仓库根目录 `.gitignore`**（个人本地忽略项仅写入 `.git/info/exclude`）。
- **`roadmap/` 为 Git 追踪目录**：本地若使用 `/*` 白名单式 `.git/info/exclude`，必须追加 `!roadmap`（不要屏蔽 `roadmap/`），确保新增任务卡不会被隐藏，所有团队成员可通过正常 Git 流程同步路线图演进。
- **单一分支维护**：多 worktree 环境下先运行 `git worktree list` 定位挂载 `master` 的 worktree 统一更新 `roadmap/`，禁止在其他仓库复制 `roadmap/` 副本。
- **本机瞬态状态隔离**：通过 `roadmap/.gitignore` 隔离 `.DS_Store`、`.obsidian/workspace.json`、`.obsidian/workspace-mobile.json`、`.obsidian/cache`、`.obsidian/plugins/`、`.obsidian/community-plugins.json`、`.trash/`，避免个人窗口布局与插件二进制污染提交历史。
- **编码与换行**：`roadmap/` 下全部文本文件统一使用 **UTF-8 + LF (`\n`)**。

## 4. 节点状态与颜色规范

- **机械 `ready` 判定公式（零主观例外）**：
  `ready = (status not in {"done", "parked"}) and all(dep.status == "done" for dep in deps)`
  （当 `deps: []` 且 `status` 不为 `done`/`parked` 时，`ready` 为 `true`。）
- **单调阶段 DAG 约束**：任何依赖边必须满足无环、无自依赖且 `stage(dep) <= stage(node)`，避免右向左的逆向回指箭头。
- **Canvas 节点与边着色**：
  - 节点：`done` = 绿 (`"4"`)、`in_progress` = 青蓝 (`"5"`)、`todo` 且 `ready: true` = 黄 (`"3"`)、`todo` 且 `ready: false` = 紫 (`"6"`)、`blocked` = 红 (`"1"`)、`parked` = 无色（省略 `color` 字段）。
  - 边：上游节点为 `done` 时边色为绿 (`"4"`)，否则为黄 (`"3"`)。

## 5. AI 增量同步维护协议（强制规范）

**触发时机（主动强制）**：凡是在 BAAS 任一仓库（`blue_archive_auto_script`、`BAAS_Cpp`、`baas-tauri`、`GO_BAAS` 等）**处理问题、修复 Bug、推进已有节点或添加新功能**时，以及用户在对话中显式发出进度同步指令（例如：「我完成了 xxx」「推进了 xxx」「把 xxx 分配给 yyy」「新增了 xxx 节点，同步更新 `roadmap/`」）时，**AI Agent 必须在同一次任务收尾前定位 `blue_archive_auto_script` 挂载 `master` 的 worktree，原子完成以下全部 5 步同步**，绝不允许只改任务单页而使看板、推进图或总表出现漂移（纯只读排查或概念问答不触碰 `roadmap/`）：

1. **更新原子任务卡（`tasks/` 对应文件，如 [[py-workflows-api-events]]）**：
   - 勾选或增改 `## 子任务清单` 的 `- [x]` / `- [ ]`；
   - 同步更新 YAML frontmatter 中的 `status`、`owner`、`branch`、`updated`（以及必要时的 `priority`/`phase`/`deps`）；
   - 在 `## 当前上下文与卡点` 补充真实 commit SHA、PR 编号或验收证据；若变更了依赖关系，同时更新上下游双方的 `## 关联节点`。
2. **重算全图 `ready` 与 DAG 校验**：
   - 依据机械公式重新计算当前节点及所有受影响下游节点的 `ready` 字段；
   - 校验全图零环、零自依赖、零逆向阶段边（`stage(dep) <= stage(node)`）及全量内部链接有效。
3. **同步开发看板（[[02-开发看板]]）**：
   - 根据最新 `status` 与 `ready` 将卡片移动到精确对应的 6 列之一，保持「已完成 (Done)」列使用 `- [x]`、其余 5 列使用 `- [ ]`；
   - 同步更新卡片内的优先级、责任人标记、仓库、简述与精确子任务完成比 `(done/total)`，并按 `P0 → P1 → P2`、阶段、泳道排序。
4. **同步推进图（[[01-节点推进图.canvas]]）**：
   - 本推进图使用 `type: "text"` 摘要卡片（`id: "node-<id>"`，`width: 360, height: 220`；顶部阶段标题 `width: 360, height: 116`），以 `### ` 级双链别名（如 [[py-workflows-api-events|本地轴仓库 HTTP API]]）直连对应 `tasks/` 任务卡，避免 Obsidian 渲染 `type: "file"` 时被英文文件名与 YAML 属性块遮挡正文；
   - 同步更新对应卡片正文中的优先级、责任人、中文状态、`(done/total)` 子任务进度与 2–3 条核心工作要点，并按最新 `status` 与 `ready` 更新卡片 `color`（`parked` 省略 `color`）及以该节点为起点的所有出边 `color`（上游变为 `done` 时从 `"3"` 翻绿为 `"4"`）；
   - 若新增或跨阶段/跨泳道移动节点，必须使用零重叠网格算法重算所在泳道 `group` 高度及下方各泳道纵向坐标，确保任意非分组节点零重叠、任意 `group` 零重叠、卡片距所属 `group` 四边及同格卡片间距均 `>= 40px`（推荐列步距 `500px`、同格纵距 `>= 48px`、分组边距 `>= 56px`、顶边距与泳道间距 `>= 72px`）。
5. **同步总览与静态总表（[[00-总览看板]] 与 [[03-进度总表]]）**：
   - 重算并更新按泳道、按状态、按责任人的三张统计表与全仓子任务完成度；
   - 更新 [[03-进度总表]] 中的 `分支`、`责任人`、`状态`、`就绪`、`子任务` 与 `更新日期` 列；
   - 刷新 [[00-总览看板]] 的「当前可立即推进（P0 / P1 聚焦清单）」与「未合入分支与跨仓风险雷达」（[[03-进度总表.base]] 会自动从 `tasks/` 动态拉取最新字段，除非新增 schema 字段否则无需手动修改）。
