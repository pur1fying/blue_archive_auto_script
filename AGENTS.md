# BAAS (`blue_archive_auto_script`) Agent 开发指南

本文件是 `pur1fying/blue_archive_auto_script` 的工程红线、架构索引与跨仓协作规范；涉及自动战斗（Auto Fight / 轴文件）时同时遵守第 9 节与 `../BAAS_Cpp/AGENTS.md`。

---

## 1. 多仓库职责边界与统一口径

后续协作与需求沟通统一按以下称呼对齐归属（改动前先明确目标归属）：

| 统一称呼 | 对应仓库 / 模块 | 核心职责 |
| --- | --- | --- |
| **BAAS Python 后端** | `blue_archive_auto_script`（本仓：`core/`、`module/`、`src/`、`main.service.py`、`service/`、`service/plugins/`） | Python 日常与总力战自动化、无头 FastAPI 四通道后端、Plugin API v1 及本地轴库管理 |
| **cpp自动战斗** | `BAAS_Cpp`（`../BAAS_Cpp`） | 自动战斗 C++ 后端：轴解析/校验、WASM/`--mcp` 契约与 `BAAS_APP` CLI 执行器（桌面包仅发单一 `BAAS_APP`，不再构建 `BAAS_ocr_server`） |
| **BAAS Raid** | `baas-tauri`（`../baas-tauri`，`pur1fy_dev` 开发线：`WorkspaceSwitcher` + `src/features/auto-fight/`） | 自动战斗前端工作区：轴浏览、编辑、WASM 校验、运行监控与未来轴分发仓库界面 |
| **GO BAAS** | `GO_BAAS`（`../GO_BAAS`） | 轴分发服务端：账号、发布/版本、轴市场与分发 API（须遵循 `BAAS_Cpp` 语义；后续通过 CGO 静态链接 C++ 校验核心实现零 IPC 单二进制） |
| **tauri 更新器（BAAS 安装器）** | `baas-tauri`（`crates/baas-updater/`、`baasx/`、安装更新流） | 主力客户端及安装更新器，负责 Python 后端与 `cpp自动战斗`（独立目录 `environment/baas_cpp`）的安装与更新，并维护权威文档站（`docs/` → `https://baas.wiki`） |

- **PyQt5 冻结**：`gui/`（入口 `window.py`）已**冻结**，仅留迁移提示与快照；**严禁在 `core/` 或 `module/` 新增任何 `gui.*` 导入**，保障无头 `[service]` 模式（Tauri / WebUI / Android）。
- **OCR 与 `cpp自动战斗` 目录解耦**：历史 `BAAS_ocr_server` 保留在 `core/ocr/baas_ocr_client/bin`（Android 走 `bin-android/`）不动，与 `environment/baas_cpp` 彻底分离，避免更新 `BAAS_Cpp` 时破坏日常 OCR。
- **独立 WebUI 仓**：`baas-auto-fight-webui`（`../baas-auto-fight-webui`）仅留已有实现供迁移参考，后续前端功能统一在 `baas-tauri` 的 `pur1fy_dev` 开发。

### BAAS_APP 与 CLI 组织

`BAAS_Cpp` 的桌面包提供单一无头可执行文件 `BAAS_APP`，语法为 `BAAS_APP <command> [subcommand] [options] [arguments]`。

| 命令 | 职责 |
| --- | --- |
| `version`、`info` | 查询构建身份、协议能力和资源 |
| `check`、`fight` | 分别用于离线校验轴和连接设备执行单次战斗 |
| `ocr run`、`ocr test`、`ocr serve` | 单图识别、模型自检、常驻 OCR 服务 |
| `mcp` | 显式工作区内的轴编写服务，不启动战斗 |

宿主接入见 `baas-tauri` 的 `docs/content/docs/zh/reference/baas-app-cli.mdx`。新调用使用显式子命令，先以 `info --json` 核对能力与实际资源。分别读取 stdout 结果和 stderr 诊断，按命令解释退出码。`check` 退出 `2` 仍须读取 JSON 报告，`fight --event-stream stdout` 结合终态事件、取消记录与退出码判断结果。旧 `--mcp` 不能作为认证失败后的回退。

---

## 2. 权威开发文档指引

优先读本地 `../baas-tauri/docs/content/docs/zh/reference/`（或 `https://baas.wiki/docs/zh/reference/`；正文在 `reference/*.mdx`）；旧 `docs/` 仅作历史参考，冲突以可执行代码及 `baas-tauri/docs` 为准。

| 文档（`reference/*.mdx`） | 核心内容 |
| --- | --- |
| `backend-development.mdx` | 后端规范（venv、`ServiceContext`、`ConfigSession`、`Scheduler`、`Baas_thread`、`co_detect`、无主动 `sleep`、英文注释、dataclass 生成、pytest） |
| `backend-repo-conventions.mdx` | 禁止提交根 `.gitignore`，本地忽略写 `.git/info/exclude` |
| `cli-service.mdx` / `backend-service.mdx` | `main.service.py`、`service.app:app`、CLI 参数与 HTTP/WS/Pipe/SHM 4 逻辑通道 |
| `baas-app-cli.mdx` | BAAS_APP 命令树、参数与帮助、标准流、退出码、受管进程与兼容性验收 |
| `auto-fight-dev.mdx` | 截图方式、模板匹配、OCR 服务、新增图标/头像 UI 标定 Debug 报告规范与自动战斗开发 |
| `cpp-architecture.mdx` | `BAAS_Cpp` 四层架构、Execution Context 模式、无状态算子、RAII/并发与 Workflow Core 规范 |
| `plugin-api.mdx` / `plugin-v1-spec.mdx` | Plugin API v1 清单（`plugin.json`）、存储（`plugins.json`）、5 内置插件与配额 |
| `updater-internals.mdx` / `commit-history-manifest.mdx` | 更新器、`stable`/`dev` 频道隔离、Android 14 文件 `service/` overlay 与历史清单 |
| `development.mdx` | `baas-tauri` 文档站维护、构建与中英文同步 |
| 本仓 `roadmap/README.md` | 跨仓 Obsidian 研发路线图（`roadmap/`，基准 `5158a79ad`）目录结构、DAG/`ready` 公式与 5 步原子同步协议 |

---

## 3. 仓库红线与前后端联动

1. **禁止提交根目录 `.gitignore`**：本地忽略一律写入 `.git/info/exclude`。
2. **禁止在 `core/`、`module/` 新增 `gui.*` 导入**：无头/Android 路径已原生迁入 `core/` 与 `main.py`；`service/injection.py` 仅作旧 Android APK 过渡壳。
3. **配置同步链**：修改 `core/config/default_config.py` 后**必须运行 `develop_tools/generate_dataclass_code.py`** 同步 `generated_user_config.py` / `generated_static_config.py`，并保持与 `baas-tauri` `sync` JSON-Pointer 兼容；前端控件或文档同步记录到 `Kiramei/baas-tauri` Issue/PR。
4. **`service/` 接口与四通道红线（必读 `backend-service.mdx`）**：新增或修改 `service/` 接口、认证、通道或传输协议前须先读 `backend-service.mdx`。HTTP 路由仅用于 `/health`、`/auth/*`、本机回环诊断等辅助接口；一切业务能力（含本地轴库 CRUD、任务触发、运行事件推送）必须走 `service/channels/` 共用处理器（`Trigger` / `Provider` / `Sync` / `Remote`），复用加密 WS/Pipe/SHM 与认证边界——**严禁另起绕开认证会话或仅校验 Remember Cookie / 回环豁免的业务 REST 路由**。阻塞 I/O 须经 `service/runtime.py` 的 `run_blocking()` 落到线程池，修改协议须同步核对两端。
5. **Android `service/` Overlay**：`baas-tauri` Android `bootstrap.py` 通过 `BAAS_SERVICE_OVERLAY_ROOT` 在 `sys.path` 前部覆写 14 个 `service/` 传输/配置/更新文件（含 `service/app.py`、`service/conf/manager.py`、`service/update/setup_schema.py`）；修改前须核对协议兼容，排障核对 APK 版本与模块 `__file__`。
6. **编码、换行与英文注释**：统一 UTF-8，编辑既有文件**严格保留 LF/CRLF**；新增/修改的 Python 代码**注释与文档字符串统一使用英文**（仅游戏内真实 OCR 关键词字面量保留原语种），保持实现精简、不留死代码。
7. **跨仓路线图（`roadmap/`）强制同步**：本仓 `master` 的 `roadmap/` 是唯一跨仓路线图 Vault（禁复制到其他仓）。**每次修 Bug、推进节点或新增功能后，须在同次任务按 `roadmap/README.md` §4–§5 原子完成 5 步同步**：`tasks/<id>.md` → 重算 `ready`/DAG → `02-开发看板.md` → `01-节点推进图.canvas` → `00-总览看板.md` 与 `03-进度总表.md`（UTF-8+LF）。多 worktree 先用 `git worktree list` 定位挂载 `master` 的单一 worktree 写入；`.git/info/exclude` 放行 `!roadmap`（`roadmap/.gitignore` 为子目录特例，禁提交根 `.gitignore`）；纯只读问答不触碰。

---

## 4. 核心架构与任务模块规范

- **核心层职责边界**：`core/Baas_thread.py` 仅承担 `func_dict`、初始化编排、任务调度/恢复与 `module/` 薄门面；禁将无关实现堆回 `Baas_thread`（主页表 `core/main_page.py`、顶栏资产 `core/game_assets.py`、模拟器启停与 `then` `core/device/emulator_lifecycle.py`、分辨率/ATX `core/device/resolution.py`、OCR 语言 `core/ocr/language.py`、配置与每日刷新 `core/config/daily_refresh.py`）。其余：`core/{picture,image,color,position,scheduler}.py`、`src/{images,rgb_feature,explore_task_data}/`、无头入口 `main.service.py` → `service.app:app`。
- **初始化日志对齐**：启动/初始化标题与键值统一用 `Logger.section(title)`（48 字符居中横线）和 `Logger.kv(key, value)`（20 字符键宽 + 8 字符级别列），禁止不等宽横线、零散裸输出或重复打印（业务 OCR 单行保留 `Ocr ` 前缀兼容 `tests/runner/evidence.py`）。
- **任务契约（`module/`）**：固定签名 `implement(self: Baas_thread) -> bool` 并注册到 `func_dict`；正常完成或安全跳过返回 `True`（推进 `next_tick`），返回 `False` 将**中止整个调度器**；自定义下次延时设 `self.next_time`（秒，默认 `0`）；循环持续检查 `self.flag_run`；运行期读 `self.config`，持久化调用 `self.config_set.set(key, val)`；优先复用 `to_main_page()`、`co_detect()`、`swipe_search_target_str()`、`set_acc`/`set_auto`。
- **严禁主动添加 `time.sleep()`**：`update_screenshot_array()` / `get_screenshot_array()` 已由 `Screenshot.ensure_interval()` 强制节流（下限 `0.3s`），禁止在截图刷新前或 OCR/图像重试循环中再额外 `sleep`；页面等待依托 `co_detect()` / `wait_loading()`，输入缓冲依托 `click(..., duration=...)` / `swipe(..., post_sleep_time=...)`。
- **最小化显式 `click` / `screenshot` 调用，全流程特征驱动**：页面跳转、多级弹窗（按「最深弹窗 → 外层页面」顺序声明）与弹窗关闭一律交由 `co_detect()` 闭环确认；`co_detect` 返回后 `latest_img_array` 已是最新帧，下游 `skip_first_screenshot=True` 辅助函数（如 `set_acc_and_auto()`）前禁止再手动刷新截图；列表优先利用游戏原生筛选/排序固定首格；滑动触底检测（`image.swipe_and_check_changed`）与 `float32` 像素差（`color.calcTotalRGBMeanABSDiff`）等通用原语一律下沉 `core/`。

---

## 5. 图像采集规范

1. **无损 `1280×720`**：仅用 `nemu` / `adb` / `uiautomator2` 无损源（**禁用有损 `scrcpy`**）；Android 关 `pointer_location=0`，PC 关 HDR。
2. **正常亮度静态元素**：避开暗遮罩、过渡动画与闪烁光效（`compare_image` 默认 `rgb_diff=20` 预筛）。
3. **紧贴裁切 + 完整词组**：四周仅留 `1–2px` 边距；文字模板须含完整词组与结尾标识（如 `总力战 ?` / `総力戦 ?`）防前缀误匹配。
4. **命名与尺寸对齐**：3 通道 BGR PNG；模板名**禁用 `_`**（改用 `-`，`position.get_area` 用 `rsplit("_", 1)`）；宽高须与 `x_y_range/*.py` 的 `(x2 - x1, y2 - y1)` 完全一致。
5. **严禁跨服直接复制模板（必须真机实截）**：除非用户明确许可，所有 `src/images/<identifier>/` 模板及 `x_y_range/*.py` 坐标**必须在对应服务器与语言的真实模拟器/客户端上无损截取并校验**，严禁跨服复制（尤其是含文字或叠加在半透明本地化背景上的图标）；目标服暂不可用时仅提交已实截服，其余服依赖缺失安全降级并在汇报中如实注明。
6. **五服目录与整洁**：完整交付按真机实截覆盖 `CN`、`JP`、`Global_en-us`、`Global_zh-tw`、`Global_ko-kr`（国际服三语同步）；**严禁在 `src/images/` 留临时/备份 PNG**。
7. **脚本化采集与到位校验**：多模态可**辅助分析画面**，但多步页面切换与数据采集须写脚本并复用 BAAS 现有导航原语（`to_main_page()`、`co_detect()`、既有任务跳转与无损截图），**禁止由 AI 多模态逐帧看图手动发点击指令完成导航与采集**；落盘前须以 `co_detect()` / 模板或 RGB 特征确认稳定到达目标界面（无遮罩/过渡动画）。

---

## 6. 图像识别、RGB 与 OCR 规范

- **选型**：静态界面/弹窗优先 `compare_image` + `co_detect` 或 `match_rgb_feature`；滚动列表优先 `swipe_search_target_str()`；仅动态文字/数字用 `Baas_ocr`（`get_region_res` / `recognize_int`）。
- **坐标与色彩**：基准 `1280×720`（自动按 `ratio` 缩放）；`latest_img_array` 为 OpenCV **BGR**（`rgb_in_range` 按 R/G/B 传入）。
- **OCR 鲁棒性**：明确 `language`、`candidates` 与 `filter_score`；关键数值做多帧采样众数或范围校验（票券兼容补偿送票 `cur > total`；时区按 `CN=UTC+8`、`JP=UTC+9`、`Global=本地时区` 折算）。
- **OCR 二进制边界**：`BAAS_ocr_server` 与服务端协议归 `BAAS_Cpp`，本仓仅消费预编译包，不硬改协议。
- **新增图标 / 头像 UI 标定 Debug 报告规范**（细则见 `auto-fight-dev.mdx`）：母库/自动标定接入新 UI 时，须在临时目录生成**严禁入库**的 `debug_report_<ui_name>.md`（红旗体检/参数/对照图/盲测表/结论）及 `01_grid_overlay.png`、`02_calib_templates_mask.png`、`03_blind_and_hard_cases.png`、`04_scroll_debug.png`（可滚 UI）与 `05_item_hsv_tier.png`（物品/装备类）。

---

## 7. 测试与实机安全底线

```powershell
pytest tests/core
pytest tests/service tests/core/test_task_retry.py tests/core/ocr   # 含对应套件分支
python -m unittest discover -s tests/self_tests -v
python -m tests.tasks.ocr_catalog
python -m py_compile <changed_files.py>
```

- 只读核查用 `python -m tests --plan <plan.json> --check`；实机联调涉及游戏资源（总力战券、体力、青辉石、商店等）时默认模拟战/零消耗开关（如 `BAAS_TA_PRACTICE_ONLY=1`），**未经明确许可绝不消耗不可逆资源**。
- **`tests/` 提交准入与防堆积红线**（详见 `tests/README.md`）：**允许入库**基础设施/测试框架自测（`tests/self_tests/`）、数据安全与更新器回滚完整性（如 `tests/core/ocr/test_resource_update_integrity.py`）、`service/` 协议契约、配置/调度器不变量与无状态通用算法；**严禁入库（仅本地测）**图像模板阈值对比、硬编码 UI 坐标/弹窗顺序、单活动逻辑与一次性 PR mock 单测（本地内联或临时目录测完即删，得分/阈值写入回复或 PR 说明）。
- 保持工作区整洁（不留临时图或调试脚本）；未获明确要求禁止 `git push` 或提远程 PR。

---

## 8. Git、Issue 与 PR 规范

- **分支**：`blue_archive_auto_script` 的 PR **默认合入 `master`**；`BAAS_Cpp`、`baas-auto-fight-webui`、`GO_BAAS` 的 PR **默认合入 `main`**；**`Kiramei/baas-tauri` 以该仓自身规则及后续 `AGENTS.md` 为准**。
- **Commit**：Conventional Commits（`feat`/`fix`/`refactor`/`docs`/`chore`）。
- **PR 关联 Issue**：相关 Issue 须显式关联——**默认 `Ref #编号`**（跨仓全称 `Ref owner/repo#编号`），仅确认完整解决且合并即关闭时用 `Fixes`/`Closes #编号`；涉及前端/更新器/文档同步时注明跨仓 Issue/PR 链接。
- **Issue 分流**：Python 逻辑/模板/服务 Bug → `pur1fying/blue_archive_auto_script`；Tauri UI/自动战斗工作台/更新器/CLI/文档 → `Kiramei/baas-tauri`；自动战斗核心/OCR 服务端 → `pur1fying/BAAS_Cpp`。

---

## 9. 自动战斗（Auto Fight / 轴文件）跨仓库规则

适用范围：`../BAAS_Cpp`、`.`（`blue_archive_auto_script`）、`../GO_BAAS`、`../baas-tauri` 及迁移参考仓 `../baas-auto-fight-webui`。计划或修改任何 C++ 源码、头文件或 CMake 构建前，**必须先阅读 `../BAAS_Cpp/AGENTS.md` 与 `../baas-tauri/docs/content/docs/zh/reference/cpp-architecture.mdx`**（涵盖 C++20 命名/保护宏、Execution Context 模式、四层 CMake DAG、纯净 Workflow Core 依赖边界、2026-09-05 单模型重构决策及「先完成全部代码再首次构建测试」纪律，其最新决策优先于 `2026-08-30` 历史设计稿）。

### 仓库职责与语义权威

1. **`../BAAS_Cpp`**：自动战斗工作流解析器、校验器、WASM/`--mcp` 契约与运行时行为的**唯一权威**。
2. **本仓 `docs/` 与 `../baas-tauri/docs`（`https://baas.wiki`）**：用户向轴格式文档（API 与部署文档归 `../GO_BAAS`，彼此交叉链接而非维护冲突副本），必须严格遵循 C++ 实现；文档修订改变行为描述时须注明对应 C++ 解析/运行时源码位置。
3. **`../GO_BAAS`**：服务端产品 API（须先在版本化 OpenAPI 文档中定义）、账号权限、工作流生命周期、导出任务与实例编排的权威；不拥有轴编写 MCP、Schema 或校验器（当前早期 MySQL 表、邮件代码与 `/readiness` 草稿非既定架构约束）。服务端在导入、草稿保存、发版与导出全链路必须**无损保留原始轴 JSON**，严禁静默丢弃 `BAAS_Cpp` 可识别字段。
4. **`../baas-tauri`**：承接 `baas-auto-fight-webui` 的自动战斗前端工作台与可视化，后续功能在 `pur1fy_dev` 开发线推进；独立 WebUI 仓保留已有实现供迁移参考。消费 `GO_BAAS` 生成/版本化 API 类型及精确锁定的 `BAAS_Cpp` WASM/`--mcp` 契约，严禁在本地自造服务端字段、权限生命周期或独立工作流校验规则。

当文档、后端或前端与当前 C++ 解析器/运行时冲突时，以可执行 C++ 代码为准（修文档/后端/前端，不为迁就过期假设改 C++）。修改字段、解析、校验、Schema 或示例前须同时核对 C++ 解析点与运行时消费点，严禁仅凭示例推断更严限制；避免跨仓手抄语义常量（不可避免时补兼容性夹具/测试）。产品层级、REST/OpenAPI、异步进度与导入导出参考 CVAT Community，可变草稿与不可变发布版本历史/对比/恢复交互参考 Activepieces 与 Windmill（核查许可证，仅作设计参考；首期个人命名空间并预留组织/团队扩展点，严格区分草稿编辑、不可变发布版本、导出产物与运行执行，不得混为单一状态或端点）。

### MCP / WASM 轴编写边界

- 历史架构见 `../BAAS_Cpp/docs/superpowers/specs/2026-08-30-auto-fight-workflow-mcp-design.md`（冲突处以 `../BAAS_Cpp/AGENTS.md` 为准）。MCP 及其可移植 Native/WASM 核心归属 `BAAS_Cpp`（`GO_BAAS` 仅可作客户端或启动器）；`BAAS` 可执行文件提供排他 `--mcp` 模式（不初始化设备或战斗，`stdio` 与仅回环 `Streamable HTTP` 共享同一服务与结果模型），职责仅限显式配置根目录内的轴文件读写/创建/重命名/导出（拦截路径穿越，覆盖/删除须显式指定目标）。
- 调用方 AI 负责理解图文/视频/日志并决定战术策略、技能目标、超时、状态拆解、转移优先级与终态行为；MCP 严禁内嵌/调用模型、推断策略、提供修复建议/`fix_id`/补丁或自动版本迁移（版本迁移仅做只读兼容性分析，由 AI 通过常规类型化操作显式变更）。
- 各动作/条件/状态自有解析校验与结构化诊断（稳定错误码、严重度、位置、规则 ID、证据、关联元素与契约身份），工作流层仅管跨元素与图规则；同源生成的上下文 JSON Schema 仅作引导，绝不替代元素与整图语义校验；Native 与未来 WASM 在同源同嵌入资源下模型与诊断须完全一致（Schema 查询、编辑 Diff 与导出归外层模块，不污染解析器）；校验器严禁含设备等待、重试循环或网络访问；一切编辑须为原子批次类型化域操作（引用安全重命名确定性更新引用，校验失败保持草稿修订不变，禁用文本替换、JSON Patch/Pointer、任意路径篡改或隐式级联删除）；契约身份绑定 `BAAS_Cpp` 提交 SHA（脏构建附源码摘要）。

### GUI 视觉参考与状态图契约

- **ComfyUI 视觉参考边界**：自动战斗 GUI 节点外观、端口/手柄、连线、选中/悬停态、画布导航、执行高亮、进度与错误展示以本地 `../ComfyUI`（检视其 `requirements.txt` 锁定的前端包对应源码，而非无关截图或线上其他版本）为主要视觉与交互参考；工作流字段、解析规则与运行语义仍由 `BAAS_Cpp` 决定。
- **状态图与实时运行态契约**：首期里程碑为只读状态图。一状态一节点，节点内含动作引用（隐藏动作实现细节，点击引用可展示或跳转动作列表）及三类独立端口与连线样式的转移机制（有序 `transitions`、`default_transition`、`action_fail_transition`）；唯一入口由顶层 `start_state` 决定（仅允许一个起始标记），允许多个终态，区分确定终态（三类转移均无）与带失败逃逸的成功终态（无条件/默认转移但有 `action_fail_transition`）；解析工作流数据保持不可变，实时运行状态存为独立临时覆盖层；`BAAS_Cpp` 与 `GO_BAAS`/前端通过显式版本化运行时协议通信（携带稳定 `workflow`/`version`/`run` 标识），支持高亮当前活跃状态并在目标状态激活前精确动画展示所选中的条件/默认/失败转移连线。
