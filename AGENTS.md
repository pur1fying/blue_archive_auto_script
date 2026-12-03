# BAAS (`blue_archive_auto_script`) Agent 开发指南

本文件是 `pur1fying/blue_archive_auto_script` 仓库的工程红线、架构索引与跨仓库协作规范。执行任何修改前请先核对对应章节；涉及自动战斗（Auto Fight / 轴文件）时同时遵守第 9 节与 `../BAAS_Cpp/AGENTS.md`。

---

## 1. 项目定位与多仓库职责边界

- **`blue_archive_auto_script`**（`pur1fying/blue_archive_auto_script`，本仓）：Python 自动化核心（`core/`、`module/`、`src/`）、无头 FastAPI 后端服务（`main.service.py`、`service/`）及 Plugin API v1 运行时（`service/plugins/`）。
- **PyQt5 冻结声明**：`gui/`（PyQt5 旧版桌面端，入口 `window.py`）已**冻结**，不再接收功能更新，仅保留迁移提示与配置快照逻辑（`gui/components/legacy_ui_notice.py`、`gui/util/legacy_migration.py`）。**严禁在 `core/` 或 `module/` 新增任何 `gui.*` 导入**，否则会破坏无头 `[service]` 模式（Tauri / WebUI / Android）。
- **`baas-tauri`**（`Kiramei/baas-tauri`，同级 `../baas-tauri`）：主力桌面 / Android / WebUI 前端（`src/`、`src-tauri/`）、Rust 更新器（`crates/baas-updater/`）、CLI（`baasx/`），以及**权威用户与开发者文档站**（`docs/` → `https://baas.wiki`）。
- **`BAAS_Cpp`**（`pur1fying/BAAS_Cpp`，同级 `../BAAS_Cpp`）：自动战斗（Auto Fight / 轴文件）解析器与运行时的唯一权威实现，同时维护 C++ OCR 服务端可执行程序（`BAAS_ocr_server` / Android `libBAAS_ocr_server.so`；CI 预编译包发布至 `pur1fying/BAAS_Cpp_prebuild`，由本仓 `core/ocr/baas_ocr_client/` 消费）。
- **`GO_BAAS`**（同级 `../GO_BAAS`）与 **`baas-auto-fight-webui`**（同级 `../baas-auto-fight-webui`）：自动战斗工作流平台的服务端 API / 持久化层与 React Flow 前端（均须遵循 `BAAS_Cpp` 语义，不独立定义工作流规则）。

---

## 2. 权威开发文档读取指引

**读取顺序**：优先读取本地同级 `../baas-tauri/docs/content/docs/zh/reference/`（或 `en/reference/`；注意侧边栏 `developer/` 目录仅含 `meta.json`，实际正文均在 `reference/*.mdx`）；若本地未检出 `baas-tauri`，则查阅在线 `https://baas.wiki/docs/zh/reference/` 或 GitHub `Kiramei/baas-tauri`。

| 文档（`reference/*.mdx`） | 核心内容 |
| --- | --- |
| `backend-development.mdx` | 后端开发总规范（venv、`ServiceContext`、`ConfigSession`、`Scheduler`、`Baas_thread`、`co_detect`、配置 dataclass 生成、pytest） |
| `backend-repo-conventions.mdx` | 仓库约定（禁止提交根 `.gitignore`、使用 `.git/info/exclude`） |
| `cli-service.mdx` | `main.service.py` 入口、CLI 参数（`--host`/`--port`/`--pipe-name`/`--shm-name`/`--no-ocr-update-check`）与 `[service]` 安装 |
| `backend-service.mdx` | `service.app:app`、HTTP / WS / Pipe / SHM 协议与 4 逻辑通道（`provider`/`sync`/`trigger`/`remote`） |
| `auto-fight-dev.mdx` | 截图方式特性、模板匹配、OCR 服务与自动战斗开发 |
| `plugin-api.mdx` / `plugin-v1-spec.mdx` | Plugin API v1 清单（`plugin.json`）、存储（`plugins.json`）、5 个内置插件与配额边界 |
| `updater-internals.mdx` | 更新器、`stable`/`dev` 频道隔离与 Android 14 文件 `service/` overlay 机制 |
| `commit-history-manifest.mdx` | 提交历史清单（`stable`=`pur1fying/blue_archive_auto_script`、`dev`=`Kiramei/baas-dev`）与离线回退 |
| `development.mdx` | `baas-tauri` 文档站维护、构建与中英文同步规则 |

**本仓旧 `docs/` 定位**：本仓旧版 VitePress `docs/`（`gh-pages` 已退役）**仅作为尚未迁移至 `baas-tauri/docs` 主题的历史回退参考**；若内容冲突，以当前可执行代码及 `baas-tauri/docs`（`https://baas.wiki`）为准。

---

## 3. 仓库硬性红线与前后端联动

1. **禁止提交根目录 `.gitignore`**：本仓不设根目录 `.gitignore`，本地忽略规则一律写入 `.git/info/exclude`（参见 `backend-repo-conventions.mdx`）。
2. **禁止在 `core/` 与 `module/` 新增 `gui.*` 依赖**：`service/injection.py`（`_install_gui_stubs`）仅对历史遗留引用做了无头桩替换；新增 `gui.*` 导入会破坏 `pyproject.toml` `[service]` 无头模式（Tauri / WebUI / Android）。
3. **配置同步链**：修改 `core/config/default_config.py` 后，**必须运行 `develop_tools/generate_dataclass_code.py`** 同步 `core/config/generated_user_config.py` 与 `core/config/generated_static_config.py`，并保持与 `baas-tauri` `sync` JSON-Pointer 协议兼容；需要新版 UI 控件或用户文档同步时，记录到 `Kiramei/baas-tauri` Issue/PR。
4. **Android `service/` Overlay 警告**：`baas-tauri` Android 端 `bootstrap.py`（`SERVICE_TRANSPORT_OVERLAY_FILES`）会通过 `BAAS_SERVICE_OVERLAY_ROOT` 在 `sys.path` 前部覆写 14 个 `service/` 传输/配置/更新文件（含 `service/app.py`、`service/conf/manager.py`、`service/update/setup_schema.py` 及通道/传输实现）；修改前必须核对与 `baas-tauri` 的协议兼容性，排障时须核对 APK 版本与模块 `__file__`。
5. **换行符与编码**：统一 UTF-8；编辑已有文件时**严格保留其既有 LF/CRLF 换行符**，避免整文件换行抖动。

---

## 4. 核心架构与任务模块开发规范

### 核心层与资源布局（`core/`、`src/`、`service/`）

- `core/Baas_thread.py`：执行主控 `Baas_thread`、`func_dict` 任务注册表、`solve()`（超时/包异常重试）、`to_main_page()` 与 `daily_config_refresh()`；常用运行期字段包括 `self.server`（`CN`/`JP`/`Global`）、`self.identifier`、`self.ocr_language`、`self.ratio`、`self.flag_run`、`self.next_time`、`self.latest_img_array`。
- `core/picture.py`：界面状态机 `co_detect()`（截图 → 超时/包检查 → `color.wait_loading` → `rgb_ends`/`img_ends` → `rgb_reactions`/`img_reactions` → 弹窗处理 → 可选试探点击）。
- `core/image.py` / `core/color.py` / `core/position.py`：模板匹配（`compare_image`、`swipe_search_target_str`）、RGB 特征判定（`rgb_in_range`、`match_rgb_feature`）与 `src/images/<identifier>/x_y_range/` 模板懒加载。
- `core/ocr/` / `core/config/` / `core/device/` / `core/scheduler.py`：OCR 客户端、配置与 dataclass 模型、Android/PC 截图与控制适配、基于 `event.json` 的任务调度器（`priority`、`disabled_time_range`、`pre_task`/`post_task`）。
- `src/` 与 `service/`：`src/images/<identifier>/`、`src/rgb_feature/<identifier>.json`、`src/explore_task_data/` 存放脚本资源；`main.service.py` → `service.app:app` 为无头服务入口（`service/runtime.py`、`service/conf/`、`service/plugins/`、`service/transport/`）。

### 任务模块契约（`module/`）

- 入口签名固定为 `implement(self: Baas_thread) -> bool`，并在 `core/Baas_thread.py:func_dict` 注册。
- 返回值语义：正常完成或安全跳过返回 `True`（推进 `next_tick`）；返回 `False` 将**中止整个调度器**。
- 自定义下次执行延时：设置 `self.next_time`（整数秒，任务执行前自动归零，`0` 表示沿用 `event.json` 默认间隔/每日重置）。
- 协作式停止与配置读写：循环内持续检查 `self.flag_run`；运行期读 `self.config`，持久化写回调用 `self.config_set.set(key, val)`。
- 优先复用公共能力：`self.to_main_page()`、`picture.co_detect()`、`image.swipe_search_target_str()`、`module.main_story.set_acc` / `set_auto`，避免重复实现基础流转逻辑。

---

## 5. 图像采集规范

1. **无损 `1280×720` 源图**：必须基于 `1280×720` 无损截图源（`nemu` / `adb` / `uiautomator2`，**禁止有损 `scrcpy` 帧**）；Android 采集前关闭顶栏 `pointer_location=0` 防止顶栏文字上沿裁切；PC 端关闭 HDR 避免偏色。
2. **仅采正常亮度静态元素**：避开弹窗暗遮罩、过渡动画、闪烁光效与半透明背景（`image.compare_image` 默认含 `rgb_diff=20` 均值预筛，亮度偏移会导致误拒）。
3. **紧贴边缘裁切**：紧贴文字/图标边缘裁切，四周仅留 `1–2px` 干净边距，避免大块空白稀释模板特征。
4. **完整词组与结尾标识**：文字模板须包含完整词组与结尾标识（如 `总力战 ?` / `総力戦 ?` 带 `?`），防止前缀子串误匹配 `总力战编队` / `总力战奖励` 等相近标题。
5. **命名与尺寸严格对齐**：统一 3 通道 BGR PNG；模板名**禁用 `_`**（改用 `-`，因为 `core/position.py:get_area` 使用 `rsplit("_", 1)`）；图片像素宽高必须与 `src/images/<identifier>/x_y_range/*.py` 的 `(x2 - x1, y2 - y1)` 完全一致。
6. **多区服同步与目录整洁**：维护 5 套 identifier（`CN`、`JP`、`Global_en-us`、`Global_zh-tw`、`Global_ko-kr`），国际服变更须三语同步；**严禁把临时/备份 PNG 留在 `src/images/` 下**。

---

## 6. 图像识别、RGB 特征与 OCR 规范

- **选型优先级**：静态界面/弹窗优先模板匹配（`image.compare_image` + `picture.co_detect`）或 `src/rgb_feature/<identifier>.json`（`color.match_rgb_feature`）；滚动列表检索优先复用 `image.swipe_search_target_str()`；仅动态数字/文字才使用 `Baas_ocr`（`get_region_res` / `recognize_int`）。
- **坐标与色彩约定**：所有坐标基于 `1280×720` 基准（运行时自动按 `self.ratio` 缩放）；`self.latest_img_array` 为 OpenCV **BGR** 顺序（`color.rgb_in_range` 按 R/G/B 传入，`image` 与 `cv2` 切片务必注意通道顺序；截图节流下限为 `0.3s`，优先依托 `co_detect` 与 `wait_loading`）。
- **OCR 鲁棒性**：明确指定 `language`、`candidates` 字符白名单与合理 `filter_score`；对关键数值（票券、排名、日期时间）采用多帧采样众数或范围校验（例如票券须兼容维护补偿送票 `cur > total`；时区按 `CN=UTC+8`、`JP=UTC+9`、`Global=本地时区` 折算）。
- **OCR 二进制边界**：`BAAS_ocr_server` 可执行程序与服务端协议归 `BAAS_Cpp`，本仓仅通过 `core/ocr/baas_ocr_client/` 消费预编译包（`pur1fying/BAAS_Cpp_prebuild`），不在本仓硬改服务端二进制协议。

---

## 7. 测试、校验与实机安全底线

- **离线测试与校验**（改动后优先执行无设备依赖校验）：

```powershell
pytest tests/core
# 在包含 service / 重试 / OCR 测试套件的分支上同时运行：
pytest tests/service tests/core/test_task_retry.py tests/core/ocr
python -m unittest discover -s tests/self_tests -v
python -m tests.tasks.ocr_catalog
python -m py_compile <changed_files.py>
```

- **实机联调与安全红线**：通过 `python -m tests --plan <plan.json> --check` 可做只读环境核查；在模拟器/真机联调涉及游戏资源的功能（总力战挑战券、体力、青辉石、商店购买等）时，默认使用模拟战、只读或零消耗开关（如 `BAAS_TA_PRACTICE_ONLY=1`），**未经用户明确许可绝不消耗正式票券或任何不可逆资源**。
- **工作区与远端底线**：变更后务必保持工作区整洁（不留临时截图或调试脚本）；未获用户明确要求禁止擅自 `git push` 或提远程 PR。

---

## 8. Git、Issue 与 PR 提交规范

- **分支策略**：`blue_archive_auto_script`（以及 `BAAS_Cpp`、`baas-auto-fight-webui`）PR **默认合入 `master`**（除非任务明确指定其他目标分支）。**`Kiramei/baas-tauri` 的分支与 PR 流程以该仓库自身规则及其维护者后续 `AGENTS.md` 为准，本文件不代作规定。**
- **Commit 规范**：采用 Conventional Commits（`feat(scope): ...`、`fix(scope): ...`、`refactor(scope): ...`、`docs(scope): ...`、`chore(scope): ...`）。
- **PR 关联 Issue（必须遵循）**：
  - 只要 PR 与现有 Issue 相关，必须在 PR 正文中显式关联：**默认使用 `Ref #编号`**（跨仓写全称：`Ref pur1fying/blue_archive_auto_script#编号`、`Ref Kiramei/baas-tauri#编号`、`Ref pur1fying/BAAS_Cpp#编号`）。
  - 仅当明确确认本 PR 完整解决且合并后可直接关闭该 Issue 时，才使用 `Fixes #编号` 或 `Closes #编号`。
  - 若本仓改动涉及前端配置界面、更新器或文档同步，必须在 PR 描述中注明是否已在 `Kiramei/baas-tauri`（或 `pur1fying/BAAS_Cpp`）提交对应 Issue/PR 并附上链接。
- **Issue 分流**：
  - Python 脚本逻辑 / 识别模板 / 后台服务 Bug → `pur1fying/blue_archive_auto_script`
  - Tauri UI / 更新器 / CLI / 文档 → `Kiramei/baas-tauri`
  - 自动战斗轴核心 / OCR 服务端程序 → `pur1fying/BAAS_Cpp`

---

## 9. 自动战斗（Auto Fight / 轴文件）跨仓库规则

These rules apply to all automatic-fight workflow ("axis file" / 轴文件) work in this repository and in the related local repositories below:

- `../BAAS_Cpp`
- `.` (`blue_archive_auto_script`)
- `../GO_BAAS`
- `../baas-auto-fight-webui`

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

For automatic-fight GUI visual design and component display behavior, use the local ComfyUI checkout at `../ComfyUI` as the primary reference. Inspect its local implementation and its locally pinned frontend version before designing node appearance, sockets/handles, links, selection and hover states, canvas navigation, execution highlighting, progress, and error display.

ComfyUI is a visual and interaction reference only. It does not define BAAS workflow fields, parser rules, transition semantics, or runtime behavior. Those remain governed by `BAAS_Cpp`.

The ComfyUI core checkout pins its frontend package in `requirements.txt`. If detailed frontend component source is not present in the core checkout, inspect the source matching that pinned local package version rather than relying on unrelated screenshots or a different online version.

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
