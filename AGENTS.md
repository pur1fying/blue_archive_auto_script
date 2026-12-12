# BAAS (`blue_archive_auto_script`) Agent 开发指南

本文件是 `pur1fying/blue_archive_auto_script` 的工程红线、架构索引与跨仓协作规范；涉及自动战斗（Auto Fight / 轴文件）时同时遵守第 9 节与 `../BAAS_Cpp/AGENTS.md`。

---

## 1. 多仓库职责边界

- **`blue_archive_auto_script`**（本仓）：Python 自动化核心（`core/`、`module/`、`src/`）、无头 FastAPI 后端（`main.service.py`、`service/`）及 Plugin API v1 运行时（`service/plugins/`）。
- **PyQt5 冻结**：`gui/`（入口 `window.py`）已**冻结**，仅留迁移提示与快照；**严禁在 `core/`、`module/` 新增 `gui.*` 导入**，保障无头 `[service]` 模式。
- **`baas-tauri`**（`Kiramei/baas-tauri`，`../baas-tauri`）：主力桌面 / Android / WebUI 前端（`src/`、`src-tauri/`）、Rust 更新器（`crates/baas-updater/`）、CLI（`baasx/`）及**权威用户与开发者文档站**（`docs/` → `https://baas.wiki`）。
- **`BAAS_Cpp`**（`pur1fying/BAAS_Cpp`，`../BAAS_Cpp`）：自动战斗解析器与运行时的唯一权威实现，并维护 C++ OCR 服务端（`BAAS_ocr_server` / Android `libBAAS_ocr_server.so`；预编译包发布至 `pur1fying/BAAS_Cpp_prebuild`，由本仓 `core/ocr/baas_ocr_client/` 消费）。
- **`GO_BAAS`**（`../GO_BAAS`）与 **`baas-auto-fight-webui`**（`../baas-auto-fight-webui`）：自动战斗工作流平台服务端与前端（须遵循 `BAAS_Cpp` 语义）。

---

## 2. 权威开发文档指引

优先读 `../baas-tauri/docs/content/docs/zh/reference/`（或 `https://baas.wiki/docs/zh/reference/`；正文在 `reference/*.mdx`）；旧 `docs/` 仅作历史参考，冲突以代码及 `baas-tauri/docs` 为准。

| 文档（`reference/*.mdx`） | 核心内容 |
| --- | --- |
| `backend-development.mdx` | 后端规范（venv、`ServiceContext`、`ConfigSession`、`Scheduler`、`Baas_thread`、`co_detect`、无主动 `sleep`、英文注释、dataclass 生成、pytest） |
| `backend-repo-conventions.mdx` | 禁止提交根 `.gitignore`，本地忽略写 `.git/info/exclude` |
| `cli-service.mdx` / `backend-service.mdx` | `main.service.py`、`service.app:app`、CLI 参数与 HTTP/WS/Pipe/SHM 4 逻辑通道 |
| `auto-fight-dev.mdx` | 截图方式、模板匹配、OCR 服务、新增图标/头像 UI 标定 Debug 报告规范与自动战斗开发 |
| `plugin-api.mdx` / `plugin-v1-spec.mdx` | Plugin API v1 清单（`plugin.json`）、存储（`plugins.json`）、5 内置插件与配额 |
| `updater-internals.mdx` / `commit-history-manifest.mdx` | 更新器、`stable`/`dev` 频道隔离、Android 14 文件 `service/` overlay 与历史清单 |
| `development.mdx` | `baas-tauri` 文档站维护、构建与中英文同步 |
| 本仓 `roadmap/README.md` | 跨仓 Obsidian 研发路线图（`roadmap/`，基准 `5158a79ad`）目录结构、DAG/`ready` 公式与 5 步原子同步协议 |

---

## 3. 仓库红线与前后端联动

1. **禁止提交根目录 `.gitignore`**：本地忽略一律写入 `.git/info/exclude`。
2. **禁止在 `core/`、`module/` 新增 `gui.*` 导入**：无头/Android 路径已原生迁入 `core/` 与 `main.py`；`service/injection.py` 仅作旧 Android APK 过渡壳。
3. **配置同步链**：修改 `core/config/default_config.py` 后**必须运行 `develop_tools/generate_dataclass_code.py`** 同步 `generated_user_config.py` / `generated_static_config.py`，并保持与 `baas-tauri` `sync` JSON-Pointer 兼容；前端控件或文档同步记录到 `Kiramei/baas-tauri` Issue/PR。
4. **Android `service/` Overlay**：`baas-tauri` Android `bootstrap.py` 通过 `BAAS_SERVICE_OVERLAY_ROOT` 在 `sys.path` 前部覆写 14 个 `service/` 传输/配置/更新文件（含 `service/app.py`、`service/conf/manager.py`、`service/update/setup_schema.py`）；修改前须核对协议兼容，排障核对 APK 版本与模块 `__file__`。
5. **编码、换行与英文注释**：统一 UTF-8，编辑既有文件**严格保留 LF/CRLF**；新增/修改的 Python 代码**注释与文档字符串统一使用英文**（仅游戏内真实 OCR 关键词字面量保留原语种），保持实现精简、不留死代码。
6. **跨仓路线图（`roadmap/`）强制同步**：本仓 `master` 的 `roadmap/` 是唯一跨仓路线图 Vault（禁止复制）。**修 Bug、推进节点或新增功能后，须在同次任务按 `roadmap/README.md` §4–§5 原子完成 5 步同步**：`tasks/<id>.md` → 重算 `ready`/DAG → `02-开发看板.md` → `01-节点推进图.canvas` → `00-总览看板.md` 与 `03-进度总表.md`（UTF-8+LF）。多 worktree 用 `git worktree list` 定位 `master` 唯一写入；`.git/info/exclude` 放行 `!roadmap`（禁提交根 `.gitignore`）；纯只读问答不触碰。

---

## 4. 核心架构与任务模块规范

- **核心层职责边界**：`core/Baas_thread.py` 仅承担 `func_dict`、初始化编排、任务调度/恢复与 `module/` 薄门面；禁将无关实现堆回 `Baas_thread`（主页表 `core/main_page.py`、顶栏资产 `core/game_assets.py`、模拟器启停与 `then` `core/device/emulator_lifecycle.py`、分辨率/ATX `core/device/resolution.py`、OCR 语言 `core/ocr/language.py`、配置与每日刷新 `core/config/daily_refresh.py`）。其余：`core/{picture,image,color,position,scheduler}.py`、`src/{images,rgb_feature,explore_task_data}/`、入口 `main.service.py` → `service.app:app`。
- **初始化日志对齐**：启动/初始化标题与键值统一用 `Logger.section(title)`（48 字符居中横线）和 `Logger.kv(key, value)`（20 字符键宽 + 8 字符级别列），禁止不等宽横线、零散裸输出或重复打印（业务 OCR 单行保留 `Ocr ` 前缀兼容 `tests/runner/evidence.py`）。
- **任务契约（`module/`）**：固定签名 `implement(self: Baas_thread) -> bool` 并注册到 `func_dict`；正常完成或安全跳过返回 `True`（推进 `next_tick`），返回 `False` 将**中止整个调度器**；自定义下次延时设 `self.next_time`（秒，默认 `0`）；循环持续检查 `self.flag_run`；运行期读 `self.config`，持久化调用 `self.config_set.set(key, val)`；优先复用 `to_main_page()`、`co_detect()`、`swipe_search_target_str()`、`set_acc`/`set_auto`。
- **严禁主动添加 `time.sleep()`**：`update_screenshot_array()` / `get_screenshot_array()` 已由 `Screenshot.ensure_interval()` 强制节流（下限 `0.3s`），禁止在截图刷新前或 OCR/图像重试循环中再额外 `sleep`；页面等待依托 `co_detect()` / `wait_loading()`，输入缓冲依托 `click(..., duration=...)` / `swipe(..., post_sleep_time=...)`。

---

## 5. 图像采集规范

1. **无损 `1280×720`**：仅用 `nemu` / `adb` / `uiautomator2` 无损源（**禁用有损 `scrcpy`**）；Android 关 `pointer_location=0`，PC 关 HDR。
2. **正常亮度静态元素**：避开暗遮罩、过渡动画与闪烁光效（`compare_image` 默认 `rgb_diff=20` 预筛）。
3. **紧贴裁切 + 完整词组**：四周仅留 `1–2px` 边距；文字模板须含完整词组与结尾标识（如 `总力战 ?` / `総力戦 ?`）防前缀误匹配。
4. **命名与尺寸对齐**：3 通道 BGR PNG；模板名**禁用 `_`**（改用 `-`，`position.get_area` 用 `rsplit("_", 1)`）；宽高须与 `x_y_range/*.py` 的 `(x2 - x1, y2 - y1)` 完全一致。
5. **五服同步与整洁**：维护 `CN`、`JP`、`Global_en-us`、`Global_zh-tw`、`Global_ko-kr`（国际服三语同步）；**严禁在 `src/images/` 留临时/备份 PNG**。
6. **脚本化采集与到位校验**：多模态可用于**辅助分析画面**，但多步页面切换与数据采集须写脚本并复用 BAAS 现有导航原语（`to_main_page()`、`co_detect()`、既有任务跳转与无损截图），**禁止由 AI 多模态逐帧看图手动发点击指令完成导航与采集**；落盘前须以 `co_detect()` / 模板或 RGB 特征确认稳定到达目标界面（无遮罩/过渡动画），防止卡死并提升效率。

---

## 6. 图像识别、RGB 与 OCR 规范

- **选型**：静态界面/弹窗优先 `compare_image` + `co_detect` 或 `match_rgb_feature`；滚动列表优先 `swipe_search_target_str()`；仅动态文字/数字用 `Baas_ocr`（`get_region_res` / `recognize_int`）。
- **坐标与色彩**：基准 `1280×720`（自动按 `ratio` 缩放）；`latest_img_array` 为 OpenCV **BGR**（`rgb_in_range` 按 R/G/B 传入）。
- **OCR 鲁棒性**：明确 `language`、`candidates` 与 `filter_score`；关键数值做多帧采样众数或范围校验（票券兼容补偿送票 `cur > total`；时区按 `CN=UTC+8`、`JP=UTC+9`、`Global=本地时区` 折算）。
- **OCR 二进制边界**：`BAAS_ocr_server` 与服务端协议归 `BAAS_Cpp`，本仓仅消费预编译包，不硬改协议。
- **新增图标 / 头像 UI 标定 Debug 报告规范**（细则见 `../baas-tauri/docs/content/docs/zh/reference/auto-fight-dev.mdx`）：母库/自动标定接入新 UI 时，须在临时目录生成**严禁入库**的 `debug_report_<ui_name>.md`（红旗体检/参数/对照图/盲测表/结论）及 `01_grid_overlay.png`、`02_calib_templates_mask.png`、`03_blind_and_hard_cases.png`、`04_scroll_debug.png`（可滚 UI）与 `05_item_hsv_tier.png`（物品/装备类）。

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
- **`tests/` 提交准入与防堆积红线**（详见 `tests/README.md`）：**允许入库**基础设施/测试框架自测（`tests/self_tests/`）、数据安全与更新器回滚完整性（如 `tests/core/ocr/test_resource_update_integrity.py`）、`service/` 协议契约、配置/调度器不变量与无状态通用算法；**严禁入库（仅本地测）**图像模板阈值对比、硬编码 UI 坐标/弹窗顺序、单活动逻辑与一次性 PR mock 单测（统一用内联命令或临时目录本地测完即删，得分/阈值结果写入回复或 PR 说明）。
- 保持工作区整洁（不留临时图或调试脚本）；未获明确要求禁止 `git push` 或提远程 PR。

---

## 8. Git、Issue 与 PR 规范

- **分支**：`blue_archive_auto_script`、`BAAS_Cpp`、`baas-auto-fight-webui` 的 PR **默认合入 `master`**；**`Kiramei/baas-tauri` 以该仓自身规则及后续 `AGENTS.md` 为准**。
- **Commit**：Conventional Commits（`feat`/`fix`/`refactor`/`docs`/`chore`）。
- **PR 关联 Issue**：相关 Issue 须显式关联——**默认 `Ref #编号`**（跨仓全称 `Ref owner/repo#编号`），仅确认完整解决且合并即关闭时用 `Fixes`/`Closes #编号`；涉及前端/更新器/文档同步时注明跨仓 Issue/PR 链接。
- **Issue 分流**：Python 逻辑/模板/服务 Bug → `pur1fying/blue_archive_auto_script`；Tauri UI/更新器/CLI/文档 → `Kiramei/baas-tauri`；自动战斗核心/OCR 服务端 → `pur1fying/BAAS_Cpp`。

---

## 9. 自动战斗（Auto Fight / 轴文件）跨仓库规则

Applies to all automatic-fight workflow ("axis file" / 轴文件) work across `../BAAS_Cpp`, `.`, `../GO_BAAS`, and `../baas-auto-fight-webui`.

### BAAS_Cpp Coding and Refactor Rules

Before planning or changing BAAS_Cpp C++ code, headers or build files, read `../BAAS_Cpp/AGENTS.md`, especially `C++ Coding Rules`, `Workflow Core Dependency Boundary` and `Current Workflow Core Refactor`. That file is the canonical source for the user-confirmed naming, header-guard, layout, pure-Core dependency and code-before-tests requirements. Do not maintain a second copy of those rules here. Its current Core decisions take precedence over conflicting historical Core/MCP/WASM requirements below or in the 2026-08-30 plans.

### Repository Responsibilities and Authority

1. `../BAAS_Cpp` runtime and parser source code is the definitive authority for automatic-fight workflow behavior.
2. `blue_archive_auto_script/docs` (and migrated user-facing pages in `../baas-tauri/docs` / `https://baas.wiki`) documents the format, but it must follow the C++ implementation.
3. `../GO_BAAS` owns the future server-side API, persistence, accounts, workflow lifecycle, export jobs, and BAAS-instance orchestration. It does not own the axis-authoring MCP, workflow schema, or validator, and it must follow the C++ implementation for all axis-file and runtime semantics.
4. `../baas-auto-fight-webui` owns the frontend product and visualization. It consumes the GO_BAAS product API and the BAAS_Cpp-generated WASM/MCP workflow contract; it must not implement independent workflow semantics.

When these sources disagree about an axis file or runtime behavior, the current C++ parser and executable runtime behavior wins. Fix or report the documentation, backend, or WebUI mismatch; do not change C++ behavior merely to match stale documentation, database shapes, API payloads, or frontend assumptions.

Before changing an automatic-fight field, parser, validator, schema, or example, find both its C++ parsing site and its runtime use sites. Derive accepted types, required/optional status, defaults, ranges, enum values, evaluation order, transition precedence, and terminal behavior from executable C++ paths. Do not infer stricter limits from examples alone.

### Cross-Repository Contracts

- GO_BAAS is the source of truth for its product network API contract, but not for the axis-authoring MCP or automatic-fight workflow contract. Define the GO_BAAS API in a versioned OpenAPI document before relying on it in the WebUI or external clients.
- The WebUI must consume generated or explicitly versioned product API types from GO_BAAS and an exact BAAS_Cpp contract/WASM identity for workflow authoring. It must not invent server-only fields, persistence behavior, authorization rules, lifecycle transitions, workflow fields, or validation rules locally.
- BAAS_Cpp and GO_BAAS must communicate through an explicit, versioned runtime protocol. Runtime events need stable workflow/version/run identifiers and enough state and transition identity for the WebUI to highlight the active node and exact selected edge.
- Keep the stored workflow document lossless across import, draft save, version creation, and export. Backend normalization or indexing must not silently discard fields understood by BAAS_Cpp.
- User-facing axis-file documentation belongs in `blue_archive_auto_script/docs` (or its canonical migrated counterpart in `../baas-tauri/docs` / `https://baas.wiki`). API and deployment documentation belongs with GO_BAAS. Cross-link rather than maintaining conflicting copies.
- GO_BAAS is currently an early sketch. Its existing MySQL tables, mail code, package layout, and readiness endpoint are not approved architecture and are not authoritative constraints for the new API or database design.

### MCP Axis-Authoring Boundary

- The historical MCP architecture is documented in `../BAAS_Cpp/docs/superpowers/specs/2026-08-30-auto-fight-workflow-mcp-design.md`. Apply the current Core refactor decisions in `../BAAS_Cpp/AGENTS.md` where they supersede that document; MCP/WASM delivery remains a later phase.
- The MCP implementation and its portable Native/WASM core belong to `BAAS_Cpp`, because their behavior and version are bound to the current C++ source. GO_BAAS may be a client or launcher but does not own this MCP.
- The BAAS executable exposes an exclusive `--mcp` mode that does not initialize devices or battle execution. stdio and loopback-only Streamable HTTP are thin adapters over the same service and result model.
- The MCP scope is axis-file authoring only; it does not own accounts, publishing, sharing, BAAS-instance control, workflow execution, monitoring, or runtime orchestration.
- The calling AI interprets natural-language, image, video, log, or other user-provided material and decides battle strategy. The MCP server must not embed or invoke a model, infer strategy, or make ambiguous semantic decisions on the AI's behalf.
- Each action, condition, and state remains the owner of its validate-and-parse logic and structured diagnostics. The workflow layer owns only cross-element and graph rules.
- MCP may generate structural and contextual JSON Schemas from the same C++ definitions and current workflow/resource context. Schema guides callers but never replaces element semantic validation or whole-workflow validation.
- The portable parser must remain suitable for Native and future WASM builds. With identical code and embedded resources, parsed models and diagnostics must agree. Schema queries, edit diffs and document exports belong to their outer modules, not to the parser's responsibilities.
- MCP may read, create, update, rename, and export axis files only within explicitly configured workflow roots. It must reject path traversal and out-of-root targets; overwrite, delete, or other destructive behavior requires an explicit operation and target.
- Every edit must be a typed action/condition/state/transition domain operation. Do not expose text replacement, JSON Patch, JSON Pointer, arbitrary JSON-path mutation, implicit cascade deletion, or silent data loss.
- Successful draft creation and successful mutation must leave a valid workflow. Batches are atomic, reference-safe renames update references deterministically, and failed validation leaves the draft revision unchanged.
- Validation returns structured diagnostics with stable error codes, severity, location, rule identity, evidence, related elements, and contract identity. MCP must not offer fixes, fix IDs, suggested patches, or automatic repair.
- Format-version migration is read-only compatibility analysis. The AI chooses and applies every migration change through ordinary typed domain operations; MCP must not perform one-click or partial automatic migration.
- MCP must never silently choose skills, targets, timeouts, conditions, state decomposition, action sequences, transition precedence, or terminal behavior. Those are semantic authoring decisions owned by the AI under user direction.
- Validators must not contain device waits, retry-until-success loops, network access or live battle evaluation. Follow the current Core dependency boundary and validation scope in `../BAAS_Cpp/AGENTS.md`; do not reintroduce retired request-budget, cancellation or fixed-machine performance-gate requirements.
- Contract identity follows the BAAS_Cpp commit, with a source digest for dirty development builds. Future protocol-facing adapters carry applicable build, contract, document/revision and resource identities; these do not require generic context objects or identity fields in every parsed Config.

### Change Synchronization

- A BAAS_Cpp field, parser, default, range, transition, validator, schema definition or runtime-event change requires checking affected active consumers, behavioral fixtures, examples and documentation. Record deferred MCP/WASM/schema migration work explicitly; do not expand this native refactor to implement deferred adapters or restore retired performance gates.
- A GO_BAAS OpenAPI or persistence-lifecycle change requires checking generated clients, WebUI data access, and relevant backend/API documentation. It does not move MCP or workflow-contract authority out of BAAS_Cpp and does not require changing BAAS_Cpp unless the runtime protocol itself changes.
- A WebUI-only layout or interaction change must not alter workflow or runtime semantics. WebUI schema handling renders or consumes BAAS_Cpp-generated schemas; it does not own a parallel schema or validator.
- A documentation correction must cite the matching C++ parser/runtime locations when it changes stated behavior.
- Do not duplicate semantic constants independently across repositories when they can be generated from or checked against a versioned contract. Where duplication is unavoidable, add a compatibility test or fixture.

### Product and Architecture References

- Use CVAT Community and its official documentation as the primary reference for project-oriented product hierarchy, resource-oriented REST APIs, OpenAPI/SDK boundaries, accounts and future permissions, background operations, progress reporting, and import/export workflows.
- Use Activepieces and Windmill only as references for mutable drafts, immutable published versions, history, comparison, and restore/publish interaction. They do not define BAAS workflow semantics.
- Treat these projects as design references, not dependencies or authorities. Check the license of any code before reuse; prefer implementing the agreed BAAS-specific contract rather than copying framework-specific architecture.
- The approved product direction is a frontend/backend system: a workflow is a server resource in a personal namespace for the first release, while organization/team ownership remains an extension point.
- Keep draft editing, immutable published versions, export artifacts, and runtime executions as distinct concepts. Do not collapse publish, export, and run into one status or endpoint.

### GUI Reference Boundary

Use the local `../ComfyUI` checkout (and its frontend version pinned in `requirements.txt`) as the primary visual/interaction reference for node appearance, sockets, links, selection/hover, canvas navigation, execution highlighting, progress, and errors. ComfyUI is visual/interaction reference only; workflow fields, parser rules, transitions, and runtime behavior remain governed by `BAAS_Cpp`.

### Agreed State-Graph Contract

- The first visualization milestone is a read-only state graph.
- One state is one node. The node contains its action reference and all three possible transfer mechanisms: ordered condition transitions, `default_transition`, and `action_fail_transition`.
- Give the three transfer mechanisms distinct ports and link styling while keeping them in the same state node.
- Action implementation details stay hidden in the state graph. Clicking the action reference may reveal the action or navigate to the action list.
- The unique start node is determined by top-level `start_state`, not by a state name. Exactly one start marker is allowed.
- Multiple end states are allowed.
- A state with no condition transitions, no default transition, and no action-fail transition is a definite terminal state.
- A state with no condition/default transition but with an action-fail transition is success-terminal with a failure escape: successful action completion stops there, while action failure can still transfer.
- Keep parsed workflow data immutable during execution visualization. Store live execution state as a separate ephemeral overlay.
- Future `BAAS_Cpp` runtime events must support highlighting the active state and animating the exact selected condition/default/action-fail link before the target state becomes active.
