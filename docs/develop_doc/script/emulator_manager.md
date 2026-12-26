# 模拟器进程级 API（emulator_manager）

对应文件路径：`core/device/emulator_manager/`

::: info
本模块负责 Windows 桌面模拟器的**进程级**能力：运行中实例的 ADB 地址发现、各模拟器 ADB 地址计算、实例启动/关闭，以及通用的 exe / `.lnk` 进程辅助。模拟器截图、控制与游戏连接逻辑不在本模块内（例如 `core/device/connection.py`、`core/device/nemu_client.py`）。
:::

## 简介

`emulator_manager` 按模拟器拆分到 `core/device/emulator_manager/windows/` 下的独立包中，各包自行负责安装探测、ADB 地址、运行实例扫描与生命周期操作；顶层只保留少量稳定入口。

```python
from core.device import emulator_manager

addresses = emulator_manager.autosearch()  # 例如 ["127.0.0.1:16384"]
emulator_manager.start_simulator_classic("mumu", 0)
emulator_manager.stop_simulator_classic("mumu", 0)
```

顶层只导出以下四个名字：

- `autosearch`
- `start_simulator_classic`
- `stop_simulator_classic`
- `process_api`（模块，不是单个函数）

具体模拟器包通过 `core.device.emulator_manager.windows` 导入：

```python
from core.device.emulator_manager.windows import bluestacks, ldplayer, mumu, nox, wsa, xiaoyao
# 或按需导入单个包
from core.device.emulator_manager.windows import mumu
```

### 平台分发

`api.py` 在导入时按 `platform.system()` 选择后端：`Windows` → `.windows`，`Linux` → `.linux`，`Darwin` → `.darwin`，其他平台回退到 `.linux`，并把后端的 `autosearch`、`start_simulator_classic`、`stop_simulator_classic`、`process_api` 绑定到顶层。目前只有 `windows` 是完整实现。

| 平台（`platform.system()`） | 后端包 | `autosearch` / `start_simulator_classic` / `stop_simulator_classic` | `process_api` |
| --- | --- | --- | --- |
| `Windows` | `windows` | 完整实现 | 完整实现（`start` / `is_running` / `terminate`） |
| `Linux` | `linux` | 占位，均返回 `None` | 基于 `psutil` 的 `start` / `is_running` / `terminate` |
| `Darwin` | `darwin` | 占位，均返回 `None` | 仅 `start`（空操作）与 `terminate`（返回 `False`） |
| 其他 | 回退 `linux` | 同上 | 同上 |

- 非 Windows 的 `autosearch()` 占位实现返回 `None`；Windows 后端返回 `[]` 或地址列表。调用方不要在非 Windows 上假定一定是列表。
- 当前所有模拟器包都在 `windows/` 下，Linux / Darwin 仅保留占位以便后续扩展。

### 调用方

- `core/device/emulator_lifecycle.py`：多开模式下调用 `emulator_manager.start_simulator_classic(name, num)` / `stop_simulator_classic(name, num)`；非多开模式使用 `process_api.start(file_path)` / `process_api.terminate(file_path)` 操作 `program_address` 指向的 exe / `.lnk`。
- `service/runtime.py` 的 `ServiceRuntime.detect_adb()`：桌面模式下通过 `run_blocking(emulator_manager.autosearch)` 获取候选 ADB 地址列表并返回。
- `core/device/connection.py`：MuMu12 设备序列号校验失败时调用 `autosearch()` 补充候选地址，并按端口邻近关系尝试切换。
- `core/device/nemu_client.py`：`get_possible_mumu_folder()` / `get_possible_mumu_exe()` 使用 `MuMuInstance.find_home("mumu")` 获取 MuMu 目录锚点。

## 顶层公共接口

### `autosearch() -> List[str]`

返回当前正在运行、且受支持模拟器实例的 ADB 地址列表（Windows 后端）。没有结果时返回 `[]`，不再返回 `None`。

聚合来源与规则：

- 聚合顺序：MuMu（`mumu` 与 `mumu_global` 两个 family）→ BlueStacks（国际版与中国版）→ LDPlayer（`SUPPORTED_VERSIONS` 中的每个版本，当前为 `"14"`、`"9"`）→ 逍遥（`xiaoyao`）→ WSA。
- 每个提供方独立调用自己的 `scan_running()`；结果整体去重（保留首次出现的顺序）。`autosearch()` 在开头强制刷新一次进程名快照（仅一次 `psutil.process_iter(["pid", "name"])` 枚举，缓存 TTL 为 `PROCESS_SNAPSHOT_TTL = 1.0` 秒），先用快照中的小写进程名做预筛：仅当出现该提供方的进程名常量时才调用其 `scan_running()`（MuMu 看 `mumu.scanning.PROCESS_NAMES`，BlueStacks 看 `bluestacks.scanning.PROCESS_NAME`，LDPlayer 看 `ldplayer.scanning.PROCESS_NAME`，逍遥看 `xiaoyao.scanning.PROCESS_NAME`，比较不区分大小写），没有匹配进程名时跳过该提供方，不触发其注册表/安装探测；并把同一快照传给所有被调用的基于进程的提供方扫描；预筛后把快照中实际命中的提供方进程名（`mumuplayer.exe` / `mumunxdevice.exe` / `hd-player.exe` / `dnplayer.exe` / `memu.exe` 中实际出现者）连同候选 PID 交给 `prefetch_process_details()`，仅当存在匹配进程名时执行一次按进程名过滤的 PowerShell WMI 查询（过滤条件形如 `Name = 'hd-player.exe' OR Name = 'mumuplayer.exe'`，只含转义后的进程名、不含 PID），并按返回记录的 `ProcessId` 填充每 PID 详情缓存，随后各提供方扫描直接命中缓存、不再为每个候选 PID 启动 PowerShell；因此单次 `autosearch()` 即使中途超过 TTL 也只做一次进程名扫描。快照刷新失败、返回 `None` 或没有有效进程名条目时不调用任何基于进程的提供方，WSA 仍照常探测。直接调用提供方 `scan_running()` 时复用缓存快照，未命中详情缓存的候选 PID 仍按需惰性执行单 PID PowerShell 查询；启动/关闭/launch/quit 等控制命令发出后会立即失效快照与每 PID 详情缓存。
- 单个提供方扫描抛异常时只跳过该提供方，不影响其他提供方；单个实例的 `adb_address` 读取失败时只跳过该实例。LDPlayer 逐版本扫描，某版本抛出 `LDPlayerVersionError` 或其他异常只跳过该版本。
- **不包含 Nox**：`nox` 包没有可用的运行实例扫描（`nox.scan_running()` 仅返回 `[]`）。
- **WSA 只做存活探测（先过安装门禁）**：`wsa.scan_running()` 先调用 `detect_installation(include_powershell=False)` 执行只读安装检测；返回 `not_installed`（`installed is False`）时直接返回 `[]`，不发起 TCP connect。返回 `installed`、`unknown` 或安装检测抛异常（无法证明未安装）时，才对固定默认地址 `127.0.0.1:58526` 发起一次超时为 0.5 秒的 TCP connect；只有该端点正在接受连接时才返回 `127.0.0.1:58526`，连接超时、被拒绝或任何其他错误都返回空。探测只连接并立即关闭，不发送数据、不调用 `adb` / shell。因此 WSA 的“正在运行”仅表示未被判定为未安装且 `127.0.0.1:58526` 正在接受连接。
- 返回值只包含地址字符串，不包含模拟器类型、实例编号或 PID；需要实例元数据时请直接调用各包的 `scan_running()`。

### `start_simulator_classic(simulator_type, multi_instance=None, return_status=False)`

给定模拟器类型启动一个实例。成功时返回该实例的 **ADB 地址字符串**（`host:port`），不是单独的端口号。

| `simulator_type` | `multi_instance` 含义与默认值 | 实际调用 | 默认返回值 | `return_status=True` |
| --- | --- | --- | --- | --- |
| `bluestacks_nxt` | 显示名；`None` / `""` → 国际版默认名 `BlueStacks App Player` | `bluestacks.start_instance(display_name, "")` | ADB 地址或 `None` | `[bluestacks.get_launch_status(display_name, ""), address]` |
| `bluestacks_nxt_cn` | 显示名；`None` / `""` → 中国版默认名 `BlueStacks` | `bluestacks.start_instance(display_name, "cn")` | ADB 地址或 `None` | `[bluestacks.get_launch_status(display_name, "cn"), address]` |
| `mumu` / `mumu_global` | 实例编号；`None` → `0` | `mumu.MuMuInstance(simulator_type, multi_instance).start()` | `start()` 的返回值（ADB 地址或 `None`） | `[instance.status(), address]` |
| `leidian` | 实例索引；`None` → `0` | `ldplayer.start(multi_instance)`（`version=None`） | ADB 地址或 `None` | `[ldplayer.get_launch_status(multi_instance), ldplayer.adb_address(multi_instance)]` |
| 其他 | — | 不处理 | `None` | `None` |

- `return_status=True` 返回 `[status, address]`，但状态是**启动调用后立即查询**的快照，不会等待模拟器启动完成，也不代表启动一定成功；刚启动时可能是 `not_launched` / `starting_rom`。需要可靠状态时请自行轮询各包的 `status` / `get_launch_status`。
- BlueStacks 的显示名称**大小写敏感**，需与 `BlueStacks.conf` 中的 `display_name` 完全一致（默认为区域默认名）。
- `leidian` 调用 LDPlayer 的无版本参数接口：若同时注册了 LDPlayer 14 和 LDPlayer 9，会抛出 `ldplayer.LDPlayerVersionError`，不会静默选择。经典入口不支持显式版本，需要版本时请直接使用 `ldplayer.start(index, version="14")`（或 `"9"`）。
- 仅上表五种 `simulator_type` 有效；未知类型（如 `xiaoyao`、`nox`、`wsa`，这些模拟器只在包级提供能力）返回 `None`。

### `stop_simulator_classic(simulator_type, multi_instance=None)`

给定模拟器类型关闭一个实例。

- 支持的 `simulator_type` 与 `start_simulator_classic` 相同：`bluestacks_nxt`、`bluestacks_nxt_cn`、`mumu`、`mumu_global`、`leidian`。
- BlueStacks 调用 `bluestacks.stop_instance(display_name, region)`；MuMu 调用 `mumu.MuMuInstance(simulator_type, multi_instance).stop()`；LDPlayer 调用 `ldplayer.stop(multi_instance)`。
- `multi_instance` 默认值规则与启动一致：BlueStacks 为区域默认显示名；MuMu / LDPlayer 为 `0`。
- 各包的返回值（例如 `stop` 是否被接受）会被丢弃；正常路径下本函数**始终返回 `None`**。
- 未知类型直接忽略并返回 `None`；`leidian` 在 LDPlayer 同时注册 14 与 9 时同样可能抛出 `LDPlayerVersionError`，参数非法时也可能抛出 `ValueError`。

### `process_api`

`process_api` 是按平台分发的**模块**，Windows 下提供通用的 exe / `.lnk` 进程辅助：

- `start(emulator_path)`：路径是文件时启动进程；`.lnk` 会先解析目标与参数；无返回值。
- `is_running(emulator_path) -> Optional[psutil.Process]`：按规范化后的可执行文件路径与命令行参数匹配进程，返回第一个匹配的 `psutil.Process`，否则 `None`。
- `terminate(emulator_path) -> bool`：找到匹配进程并成功发出终止请求时返回 `True`，否则 `False`。
- 另提供 `extract_args(emulator_path)`（解析 `.lnk` 目标与参数）与 `match_lists(target_args, process_cmdline)`（命令行参数匹配）辅助函数。

`.lnk` 解析依赖 `pythoncom` / `win32com.client`；依赖不可用时按原 `.lnk` 路径处理，不解析快捷方式目标。

::: warning
`process_api` 按路径直接启动或终止本机进程，非常不建议在业务代码中随意使用；传入错误路径可能关闭非模拟器进程。
:::

## 包结构

| 路径 | 职责 |
| --- | --- |
| `emulator_manager/__init__.py` | 导出顶层 API |
| `emulator_manager/api.py` | 按平台分发 |
| `emulator_manager/__main__.py` | 直接运行诊断（见下文「直接运行诊断」） |
| `windows/__init__.py` | 汇总 Windows 后端：`autosearch`、`start_simulator_classic`、`stop_simulator_classic`、`process_api` |
| `windows/autosearch.py` | 聚合各包的运行实例 ADB 地址 |
| `windows/start_simulator.py` / `windows/stop_simulator.py` | 经典启停入口 |
| `windows/process_api.py` | 通用 exe / `.lnk` 进程辅助 |
| `windows/common/` | 通用进程工具、实例编号校验、结构协议 |
| `windows/mumu/` | MuMu 包：`v4` / `v5` / `v6` 版本隔离实现、`registry`、`scanning` |
| `windows/bluestacks/` | BlueStacks 包：`regions`、`registry`、`config`、`ports`、`scanning`、`lifecycle` |
| `windows/ldplayer/` | LDPlayer 包：`registry`、`ports`、`scanning`、`manager` |
| `windows/nox/` | Nox 包：端口公式与空扫描占位 |
| `windows/xiaoyao/` | 逍遥（MEmu）包：端口公式与进程扫描 |
| `windows/wsa/` | WSA 包：端口、安装检测、存活扫描 |
| `linux/`、`darwin/` | 跨平台占位后端 |

## 各模拟器包 API

### `common`

`windows/common/` 只放各提供方共用的通用工具，不包含模拟器特定命令或路径：

- 进程辅助：`run_process(arguments, timeout)`（不经 shell，UTF-8 捕获输出，非零退出码原样返回；无法启动或超时返回 `None`）、`get_process_snapshot(refresh=False)`、`invalidate_process_snapshot()`、`prefetch_process_details(process_names, candidate_pids=None)`、`get_exe_path_by_pid()`、`get_command_line_arguments_by_pid()`、`get_command_line_by_pid()`、`iter_processes()`、`normalize_command_line()`、`find_pids_by_cmdline()`、`terminate_pid()`。
- 进程快照与 WMI 详情：`get_process_snapshot(refresh=False)` 用一次轻量的 `psutil.process_iter(["pid", "name"])` 枚举返回 `{"pid": int, "name": str}` 列表，线程安全缓存 `PROCESS_SNAPSHOT_TTL = 1.0` 秒；`refresh=True` 强制重新枚举，并在每次刷新或 `invalidate_process_snapshot()` 时清空每 PID 详情缓存。`prefetch_process_details(process_names, candidate_pids=None)` 只对传入的进程名集合（规范化为去重的小写非空字符串；空集合不调用 PowerShell）执行一次按进程名过滤的 PowerShell WMI 查询：`powershell.exe -NoLogo -NoProfile -NonInteractive -Command` 执行 `[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-WmiObject Win32_Process -Filter "Name = '<name1>' OR Name = '<name2>'" | Select-Object ProcessId,Name,ExecutablePath,CommandLine | ConvertTo-Json -Compress`（进程名中的单引号按 WQL 规则双写；过滤条件不含 PID；10 秒超时，兼容单对象/数组、空输出、BOM 与 UTF-8/UTF-16 解码）；返回记录按 `ProcessId` 写入当前世代的每 PID 详情缓存且不覆盖已缓存 PID，传入 `candidate_pids` 且全部已缓存时跳过查询，查询成功但未返回的候选 PID 记为 `None`（回退 psutil 且不再发单 PID PowerShell）；查询/解析失败时保持缓存不变。`get_exe_path_by_pid` / `get_command_line_arguments_by_pid` / `get_command_line_by_pid` 优先读取详情缓存，未命中时对单个 PID 惰性执行一次按 PID 过滤的同类查询（`-Filter 'ProcessId = <pid>'`），结果按 PID 缓存供三个函数复用；仅当 PowerShell 失败或未返回对应字段时回退 psutil。`iter_processes()` 仅为兼容保留的完整 psutil 枚举助手，提供方扫描不再使用。
- 输入校验：`coerce_instance_number(value, label="MuMu instance number")`——`None` → `0`，接受非负整数和十进制整数字符串，拒绝 `bool`、负数与非法字符串（抛 `ValueError`）。
- 结构协议：`AdbAddressProvider`（要求实现 `adb_address() -> Optional[str]`）。

### `mumu`

导出：`MuMuInstance`、`find_home(simulator_type="mumu")`、`scan_running(simulator_type=None)`。

`MuMuInstance(simulator_type="mumu", multi_instance_number=0)` 是单个 MuMu 实例的公共外观：

- `simulator_type` 只接受 `"mumu"` 与 `"mumu_global"`，否则构造时抛 `ValueError`。
- `multi_instance_number` 经 `coerce_instance_number` 校验：`None` → `0`，接受非负整数/十进制整数字符串，拒绝 `bool`、负数与非法字符串（抛 `ValueError`）。
- **构造时只探测一次注册表**，不会运行 `MuMuManager.exe`，也不会枚举进程。找不到安装、版本无法解析或版本不受支持时仍会构造对象，但 `available` 为 `False`；此时多数方法安全返回 `None` / `False` / `"not_launched"`。
- 按解析出的主版本分发到版本隔离的实现：主版本 `4` → `v4`，`5` → `v5`，`>= 6` → `v6`（主版本大于 6 也使用 `v6`）；其他版本或无法解析 → 不可用状态。
- 注册表键位于 `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall` 下：`mumu` 依次尝试 `MuMuPlayer-12.0`、`MuMuPlayer`；`mumu_global` 依次尝试 `MuMuPlayerGlobal-12.0`、`MuMuPlayerGlobal`。读取 `DisplayVersion`、`InstallLocation`、`DisplayIcon`；`DisplayVersion` 的主版本取第一个点之前的数字，没有点则视为无法解析。

实例属性：`simulator_type`、`family`、`multi_instance_number`、`system`、`registry_key`、`registry_fallback`、`version`、`major_version`、`install_path`、`install_dir`、`home_dir`、`nx_main_path`、`manager_path`、`available`、`is_available`。

实例方法：

| 方法 | 说明 |
| --- | --- |
| `info(refresh=False)` | 返回 MuMuManager 的 `info` 缓存字典；`refresh=True` 刷新缓存。不可用或读取失败返回 `None`。 |
| `status(refresh=False)` | 返回状态字符串；不可用或不可读时返回 `"not_launched"`。v4/v5 取 Manager 报告的 `player_state`；v6+ 结合 `player_state` 与 `is_android_started` / `is_process_started` 推导（`player_state` 缺失时也能判断），结果可为 `"start_finished"`、`"starting_rom"`、`"launch_failed"`、`"not_launched"` 或原始 `player_state`。`refresh=True` 仅 v6+ 后端支持。 |
| `adb_address()` | 返回实例 ADB 地址；实例编号大于 1536 时抛 `ValueError("INVALID_INPUT")`。优先使用 Manager 返回的 `adb_host` / `adb_host_ip` 与 `adb_port`，查询失败时回退 `127.0.0.1:{n*32+16384}`。 |
| `android_version()` | 返回 Manager info 中的 Android 版本字符串，或 `None`。 |
| `device_dir()` | v4 返回安装目录本身；v5/v6 需要 Manager info 的 `android_version`，返回 `<install>\nx_device\<android_version>\shell`，取不到版本时返回 `None`。 |
| `nemu_client_path()` | 返回 `external_renderer_ipc.dll` 路径：v4 使用安装目录的 `sdk` 下路径；v5/v6 优先 `<install>\nx_device\<android_version>\shell\sdk\...`；v6+ 还会按目录名升序尝试 `nx_device` 下其他一级子目录，最后回退 `nx_main\sdk\...`。 |
| `start(timeout=None)` | 请求启动；仅当 Manager 接受启动请求时返回 ADB 地址，否则 `None`。`timeout`（秒）仅 v6+ 后端支持，v4/v5 会忽略。启动与关闭控制命令发出后会失效进程名快照与每 PID 详情缓存。 |
| `stop(timeout=None)` | 请求关闭；返回 `True` 只表示 Manager 接受了关闭请求，**不表示实例已退出**。`timeout` 仅 v6+ 支持。 |
| `set_keep_alive(enabled)` | 设置 `app_keptlive` 保活开关，返回是否被接受。 |

静态/类方法与模块函数：

- `MuMuInstance.find_home(simulator_type="mumu") -> Optional[str]`：返回版本布局锚点目录（v4 为安装目录，v5/v6 为 `nx_main`）。每次调用都重新探测注册表，不缓存，也不构造运行时实例。模块级 `find_home` 等价。
- `MuMuInstance.scan_running(simulator_type=None, *, snapshot=None) -> List[MuMuInstance]`：扫描运行中的 `mumuplayer.exe` / `mumunxdevice.exe` 进程，从命令行解析 `-v` / `--vmindex`（缺省为实例 `0`），按可执行文件路径归属到对应 family 的版本扫描根；不运行 Manager 命令，重复的 `(family, 实例号)` 保留第一个。`simulator_type` 为 `None` 时扫描两个 family，指定时只返回该 family；传入非法 family 会在校验阶段抛 `ValueError`。模块级 `scan_running` 等价，并同样接受可选关键字参数 `snapshot`。扫描复用共享进程名快照，仅对名称匹配的候选 PID 通过 PowerShell WMI 详情助手解析可执行文件路径与命令行。
- 版本差异小结：v4/v5 保持旧版 Manager 行为（状态取 `player_state`，不支持按次 `timeout` / `status(refresh=True)`）；v5 起使用 `nx_main` 布局，并按 Manager 报告的 Android 版本解析 `nx_device` 路径；v6+ 支持按次 `timeout`、`status(refresh=True)`，以及无 `player_state` 时的状态推导。

### `bluestacks`

BlueStacks 国际版与中国版共用一套实现，通过 `region` 参数区分：`""`（也接受 `"intl"`、`"bluestacks_nxt"`）表示国际版，`"cn"`（也接受 `"bluestacks_nxt_cn"`）表示中国版。`get_region(region="")` 返回 `BlueStacksRegion` 描述符（含 `region_code`、`config_id`、`default_display_name`、`registry_key` 等）；非法 region 抛 `ValueError`。

- **注册表/配置**：`read_install_dir(region="")`、`read_conf_dir(region="")`（`UserDefinedDir`，补尾部反斜杠）、`read_player_exe(region="")`（`InstallDir` 拼接 `HD-Player.exe`）；`conf_path(region="")` 定位 `BlueStacks.conf`；`find_instance_key(display_name, region="")` 按 `display_name` 精确匹配实例 key（如 `Nougat64`，直接传 `None` 会抛 `ValueError("MULTI_INSTANCE_IS_NONE")`）；`read_adb_port_by_instance_id(instance_id, region="")` 读取 `status.adb_port`。
- **端口/地址**：`get_adb_port(display_name=None, region="")`、`get_adb_port_by_instance_id(instance_id, region="")` 以及对应的地址查询函数（按显示名或 `instance_id` 拼出 `127.0.0.1:<port>`）。`display_name` 为 `None` / `""` 时使用区域默认名（国际版 `BlueStacks App Player`，中国版 `BlueStacks`）；显示名**大小写敏感**。
- **运行扫描**：`scan_running(*, snapshot=None) -> List[RunningBlueStacks]` 同时扫描两个区域：按进程可执行文件路径匹配对应区域的 `HD-Player.exe`（必须恰好匹配一个区域，否则跳过），从命令行解析 `--instance <key>` 并读取配置中的 ADB 端口；无端口或地址重复的条目跳过。`RunningBlueStacks` 含 `pid`、`config_id`、`instance_id`、`adb_address` 以及 `region` 属性（`""` 国际版 / `"cn"` 中国版）。`detect_region_for_exe(exe_path)` / `detect_region_for_pid(pid)` 返回 `bluestacks_nxt` / `bluestacks_nxt_cn` 或 `None`。扫描复用共享进程名快照（`snapshot` 可选），仅对名称匹配的 `HD-Player.exe` 候选 PID 通过 PowerShell WMI 详情助手解析可执行文件路径与命令行。
- **生命周期**：`start_instance(multi_instance=None, region="") -> Optional[str]` 以分离进程方式启动 `HD-Player.exe --instance <key>`，成功时返回配置的 ADB 地址；`stop_instance(multi_instance=None, region="", *, snapshot=None) -> bool` 终止同时匹配区域 `HD-Player.exe` 与精确 `--instance <key>` 的进程，至少终止一个时返回 `True`；`get_launch_status(multi_instance=None, region="") -> str` 在扫描结果中找到 `config_id` 与地址都匹配的实例时返回 `"start_finished"`，否则 `"not_launched"`。`start` / `stop` 分别是 `start_instance` / `stop_instance` 的别名。`start_instance` / `stop_instance` 发出控制操作后会失效进程名快照与每 PID 详情缓存；`stop_instance` 复用共享进程名快照，仅对名称匹配的候选 PID 通过 PowerShell WMI 详情助手解析路径与命令行。

### `ldplayer`

LDPlayer 14 与 LDPlayer 9 的版本感知实现：

- `SUPPORTED_VERSIONS = ("14", "9")`（新版本在前）。安装信息**只**从注册表 `SOFTWARE\leidian\LDPlayer14` / `SOFTWARE\leidian\LDPlayer9` 的 `InstallDir` 字符串值读取（每个版本先 `HKCU` 后 `HKLM`，同版本 `HKCU` 优先；也会尝试小写键名）；不读取图标，不猜测可执行路径。
- `detect_installations() -> List[LDPlayerInstallation]` 返回已注册安装（每个版本最多一个，新版本在前）。`LDPlayerInstallation` 含 `version`、`install_path`、`manager_path`（`ldconsole.exe`）、`player_path`（`dnplayer.exe`）、`registry_root`、`registry_key`、`registry_value`。
- **显式版本规则**：所有依赖安装位置的入口都接受 `version`（`"14"` / `"9"`，也接受整数 `14` / `9`）。省略 `version` 时：只注册一个版本才自动选中；未注册任何版本返回空结果；**同时注册 14 和 9 时抛出 `LDPlayerVersionError`**，绝不静默选择。显式传入未注册的版本不会报错，各入口返回空结果（`None` / `[]` / `False` / `"not_launched"`，视入口而定）；传入非法版本抛 `LDPlayerVersionError`。`LDPlayerVersionError` 继承 `ValueError`，`detected_versions` 属性列出已注册版本。
- 版本相关入口：`select_installation(version=None)`、`find_installation(version=None)`、`find_install_path(version=None)`、`get_manager_path(version=None)`、`get_path(version=None)`（仅当 `dnplayer.exe` 存在时返回路径）、`normalize_version(version)`。
- **ADB 端口公式**：`adb_address(multi_instance_number=0)` 在 `None` 或 `0` 时返回 `127.0.0.1:5555`，否则返回 `127.0.0.1:{index*2+5555}`；公式对 14 和 9 相同，版本归属由调用方/安装选择决定。`ports.resolve_index` 负责索引转换，非法输入抛 `ValueError("INVALID_INPUT")`。
- **运行扫描**：`scan_running(version=None, *, snapshot=None) -> List[RunningLDPlayer]` 只匹配所选安装目录下的 `dnplayer.exe`（可执行文件路径等于该安装的 `dnplayer.exe` 或位于该安装目录的直接子级），从命令行解析 `dnplayer.exe index=<n>`（缺失按 `0`），按地址去重；不会把 14 和 9 的实例按索引混在一起。`RunningLDPlayer` 含 `pid`、`index`、`adb_address`、`version`、`exe_path`，以及 `multi_instance_number` 属性。扫描复用共享进程名快照（`snapshot` 可选），仅对名称匹配的 `dnplayer.exe` 候选 PID 通过 PowerShell WMI 详情助手解析可执行文件路径与命令行。
- **控制**：`start(multi_instance_number=0, version=None, timeout=None) -> Optional[str]` 执行 `ldconsole.exe launch --index <n>`，退出码为 0 才返回 ADB 地址；`stop(multi_instance_number=0, version=None, timeout=None) -> bool` 执行 `ldconsole.exe quit --index <n>`，**`True` 只表示 ldconsole 接受了退出请求，不表示实例已退出**；`get_launch_status(multi_instance_number=0, version=None) -> str` 在所选安装的运行扫描中匹配到目标地址时返回 `"start_finished"`，否则 `"not_launched"`。`timeout` 默认 `CONTROL_TIMEOUT = 30.0` 秒，仅接受正有限数，否则抛 `ValueError("INVALID_INPUT")`。`start` / `stop`（包括经 `control_api_backend` 的 `"start"` / `"stop"`）发出控制命令后会失效进程名快照与每 PID 详情缓存。
- 兼容入口：`control_api_backend(multi_instance_number=0, operation="start", version=None, timeout=None)` 支持 `"start"`、`"stop"`、`"get_path"`、`"get_manager_path"`、`"get_launch_status"`，未知操作抛 `ValueError("NOT_SUPPORTED_OPERATION")`；`ldplayer_control_api_backend` 为别名。
- 顶层经典入口 `start_simulator_classic("leidian", n, ...)` / `stop_simulator_classic` 调用无 `version` 的包接口，因此多版本注册时会抛 `LDPlayerVersionError`。

### `nox`

`nox` 包只保留旧版 ADB 端口公式，不做运行实例扫描和生命周期操作：

- `adb_address(multi_instance=None)`：`None` 或空白字符串按实例 `1` 处理，端口 `62001`；其他值经 `int()` 转换，端口 `62023 + n`；端口超出 `0..65535` 或输入非数字时抛 `ValueError("INVALID_INPUT")`。
- `scan_running()` 是显式占位，始终返回 `[]`；`autosearch()` 不调用也不包含 Nox；顶层经典启停同样不支持 Nox。

### `xiaoyao`

逍遥模拟器（MEmu）包：

- `adb_address(multi_instance=None)`：`None` 返回 `127.0.0.1:21503`；否则要求 `0 <= index <= 4404`，端口为 `index * 10 + 21503`；越界或非数字抛 `ValueError("INVALID_INPUT")`。
- `scan_running(*, snapshot=None) -> List[RunningXiaoyao]`：扫描 `MEmu.exe` 进程，从 `MEmu.exe MEmu_<n>` 解析实例号（没有实例参数时使用默认端口 `21503`）；非法编号或越界实例跳过，按地址去重。`RunningXiaoyao` 含 `pid`、`index`（可为 `None`）、`adb_address`。扫描复用共享进程名快照（`snapshot` 可选），仅对名称匹配的 `MEmu.exe` 候选 PID 通过 PowerShell WMI 详情助手解析命令行。
- 该包不提供启动/关闭生命周期；顶层经典启停不支持逍遥。

### `wsa`

Windows Subsystem for Android（WSA，已弃用）包，只提供只读探测：

- `adb_address(multi_instance=None)`：`None` 或 `""` 返回 `127.0.0.1:58526`；其他值原样作为主机前缀拼成 `"<multi_instance>:58526"`（例如 `multi_instance=0` 得到 `"0:58526"`）。
- `scan_running() -> List[RunningWSA]`：先调用 `detect_installation(include_powershell=False)` 做安装门禁：返回 `not_installed`（`installed is False`）时直接返回 `[]`，不发起 TCP connect；返回 `installed` 或 `unknown`，或安装检测抛异常（无法证明未安装）时，对固定默认地址 `127.0.0.1:58526` 做一次 TCP connect 存活探测，超时 `PROBE_TIMEOUT = 0.5` 秒。连接成功返回一个 `RunningWSA(adb_address="127.0.0.1:58526", host="127.0.0.1", port=58526)`，否则返回 `[]`。探测只连接并立即关闭，不发送数据、不调用 `adb` / shell；任何异常都按未运行处理，函数不抛异常。该端点固定为回环默认 ADB 端口，自定义主机的 WSA 不会被 `autosearch()` 发现。
- 安装检测：`detect_installation(include_powershell=False) -> WsaInstallation` 返回三态结果，`status` 为 `"installed"` / `"not_installed"` / `"unknown"`（对应常量 `STATUS_INSTALLED`、`STATUS_NOT_INSTALLED`、`STATUS_UNKNOWN`），`WsaInstallation.installed` 属性为 `True` / `False` / `None`；另含 `source`、`scope`、`install_location`、`package_full_name`、`package_family_name`、`version`、`architecture`、`warnings` 等证据字段。检测只读，按顺序探测注册表 `WsaService.ImagePath`、`WsaClient.exe` 的 App Paths、AppModel Repository 中的 WSA 包注册，并把候选目录的 `AppxManifest.xml` 中 `Identity.Name` 与 `MicrosoftCorporationII.WindowsSubsystemForAndroid` 校验；`include_powershell=True` 时在注册表探测均为否定后再尝试 PowerShell 5.1 `Get-AppxPackage -AllUsers`。真正的权限/读取/解析错误使结果为 `unknown`，不会误判为 `not_installed`；非 Windows 返回 `unknown`。`is_installed(include_powershell=False) -> Optional[bool]` 为便捷封装。
- 该包不提供启动/关闭生命周期和进程扫描；顶层经典启停不支持 WSA。

## 参数参考

### `simulator_type` 与 `multi_instance`

| 模拟器 | 顶层经典启停的 `simulator_type` | 包级入口 | `multi_instance` 含义 | 备注 |
| --- | --- | --- | --- | --- |
| MuMu 国内版 | `mumu` | `windows.mumu` | 实例编号（整数，`0` 起；`None` → `0`） | 构造 `MuMuInstance("mumu", n)` |
| MuMu 国际版 | `mumu_global` | `windows.mumu` | 实例编号（同上） | 构造 `MuMuInstance("mumu_global", n)` |
| BlueStacks 国际版 | `bluestacks_nxt` | `windows.bluestacks` | 显示名称（`None` / `""` → `BlueStacks App Player`）；**大小写敏感** | 区域 `""` |
| BlueStacks 中国版 | `bluestacks_nxt_cn` | `windows.bluestacks` | 显示名称（`None` / `""` → `BlueStacks`）；**大小写敏感** | 区域 `"cn"` |
| LDPlayer 14/9 | `leidian` | `windows.ldplayer` | 实例索引（整数，`0` 起；`None` → `0`） | 端口 `index*2+5555`；多版本需显式 `version` |
| 逍遥（MEmu） | 不支持 | `windows.xiaoyao` | 实例索引（`0..4404`；`None` → 默认端口） | 仅包级 API |
| 夜神（Nox） | 不支持 | `windows.nox` | 实例编号（`None` / 空白 → `1`） | 仅端口公式；`scan_running()` 返回 `[]` |
| WSA | 不支持 | `windows.wsa` | 主机名（`None` / `""` → `127.0.0.1`）；端口固定 `58526` | 仅包级只读探测 |

补充说明：

- MuMu / BlueStacks 的多开实例请按上表传入；BlueStacks 的 `multi_instance` 是**显示名称**而不是索引，请从 BlueStacks 多开管理器复制准确名称，大小写不一致会找不到实例。
- LDPlayer 版本选择：`version` 接受 `"14"` / `"9"`（或整数 `14` / `9`）。省略时只有在恰好注册一个版本时才自动选择；同时注册 14 和 9 时抛 `LDPlayerVersionError`；非法版本抛 `LDPlayerVersionError`；显式版本未注册时返回空结果。`autosearch()` 会逐版本扫描并跳过失败版本。
- Nox 不参与 `autosearch()`，也不在顶层经典启停支持范围内；只能通过 `nox` 包计算端口。
- WSA 的 `autosearch()` 只探测固定默认回环地址 `127.0.0.1:58526`，且先经过安装检测门禁（`not_installed` 时不发起 TCP connect）；`wsa.adb_address(host)` 可以生成自定义主机地址，但该地址不会被 `autosearch()` 扫描。
- `multi_instance` 为非法类型或非法值时，相关包入口可能抛出 `ValueError`（如 MuMu 的 `coerce_instance_number`、LDPlayer 的 `resolve_index`）；`start_simulator_classic` / `stop_simulator_classic` 的未知 `simulator_type` 则返回 `None` / 被忽略。

## 直接运行诊断

`__main__.py` 提供面向真实 Windows 环境的诊断脚本：默认只读，可显式开启生命周期测试。

```powershell
# 在仓库根目录运行
python -m core.device.emulator_manager

# 只测某个目标的生命周期（--lifecycle 可重复传入）
python -m core.device.emulator_manager --lifecycle mumu --instance 0 --log mumu_run.log
python -m core.device.emulator_manager --lifecycle ldplayer --instance 0 --ldplayer-version 14 --timeout 180
```

把 `core/device/emulator_manager/` 整包复制为顶层 `emulator_manager/` 包（保留 `windows/` 子包与相对导入结构）后，也可以在该包的父目录下运行：

```powershell
python -m emulator_manager
```

> `argparse` 的 `prog` 固定为 `python -m core.device.emulator_manager`，单独运行时帮助信息仍显示该名称；报告默认写到当前工作目录的 `direct_run.log`。

### 命令行参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--log PATH` | `direct_run.log` | 报告输出路径，同时写入 stdout 与 UTF-8 日志文件。 |
| `--lifecycle TARGET` | 无 | 在只读检查后对指定目标执行生命周期测试；可重复传入多个目标。可选：`mumu`、`mumu_global`、`bluestacks`、`bluestacks_nxt_cn`、`ldplayer`。 |
| `--instance VALUE` | 无 | 生命周期目标实例：MuMu / LDPlayer 为整数索引（省略为 `0`）；BlueStacks 为显示名称（省略为区域默认名）。 |
| `--ldplayer-version {14,9}` | 无 | 仅用于 `--lifecycle ldplayer`。同时注册 14 与 9 时必须显式指定；省略且多版本注册时报告 FAIL 并跳过 LDPlayer 生命周期。 |
| `--timeout SECONDS` | `120.0` | 生命周期等待的总时间预算（MuMu / LDPlayer 的启动、就绪、停止、重启重试共用；BlueStacks 的状态轮询也使用该值）。 |
| `--ldplayer-startup-settle SECONDS` | `90.0` | LDPlayer 无法探测 `sys.boot_completed` 时的回退等待：需连续观察到实例运行满该秒数，才认为启动就绪并执行首次关闭。 |
| `--mumu-startup-settle SECONDS` | `90.0` | MuMu 的 Manager info 没有可用启动状态字段（`is_android_started` / `is_process_started` / `player_state`）时的回退等待：连续运行满该秒数才认为启动就绪。 |

### 行为说明

- **默认只读**：不传 `--lifecycle` 时，脚本只做安装探测、运行状态查询与地址查询，不执行启动或关闭。只读阶段依次检查 `mumu`、`bluestacks`、`ldplayer`、`nox`、`xiaoyao`、`wsa`，并调用顶层 `autosearch()`。
- **`--lifecycle`**：在只读检查之后，对每个目标执行生命周期测试。流程设计为结束后实例状态与开始时一致：开始时已运行则先停后启并保持运行；开始时未运行则先启后停并保持停止；中途某步失败或未满足前置条件时会记录对应级别并提前结束该目标。MuMu / LDPlayer 启动后会等待 guest 就绪（MuMu 读取刷新后的 Manager info：`is_android_started` 或 `player_state == "start_finished"`；LDPlayer 通过 `ldconsole adb --index <n> --command "shell getprop sys.boot_completed"` 探测），就绪不可用时回退到对应的 startup-settle 秒数；BlueStacks 通过 `get_launch_status` 在 `start_finished` / `not_launched` 之间轮询。MuMu / LDPlayer 的关闭会重试并确认实例退出（MuMu 还要求一段稳定的离线窗口），其各项等待共用 `--timeout` 总预算；BlueStacks 每次状态轮询以 `--timeout` 为超时。
- **`autosearch()` 调用时机**：只读阶段调用一次并记录结果（空列表也会记录）；生命周期阶段在实例已启动并确认就绪后再次调用，并传入期望地址做包含断言（期望地址不可用时只记录 WARN 与结果，不做断言）。
- **LDPlayer 只读诊断**：同时注册 14 与 9 时，无版本的包级入口抛出的 `LDPlayerVersionError` 作为预期歧义记为 WARN 而非 FAIL；随后按版本分别探测。
- **报告与退出码**：报告记录 `OK`、`WARN`、`SKIP`、`FAIL` 计数；存在 `FAIL` 时进程退出码为 `1`，否则为 `0`。每条记录以带时间戳的标题行开头，详情行缩进；日志为 UTF-8 编码、LF 换行。
- 非 Windows 平台只记录 SKIP，跳过全部 Windows 包检查、`autosearch()` 与生命周期阶段，然后输出汇总。

::: warning
`--lifecycle` 会真实停止和启动模拟器实例，请勿在有人正在使用模拟器时运行。
:::

## 从旧接口迁移

以下旧文档或上一版顶层接口中出现的名字在当前实现中**已不存在**（仅本迁移说明保留其名称）：

| 旧接口 | 现状与替代 |
| --- | --- |
| `get_adb_address(simulator_type, multi_instance)` | 顶层已移除。使用各包的 `adb_address`：`mumu.MuMuInstance(...).adb_address()`、`bluestacks.get_adb_address(display_name, region)`、`ldplayer.adb_address(index)`、`xiaoyao.adb_address(index)`、`nox.adb_address(n)`、`wsa.adb_address(host)`；部分包同时保留 `get_adb_address` 作为**包内**别名。运行中实例请用 `autosearch()`。 |
| `get_simulator_commandline_uuid(uuid)` | 已移除。无直接替代；MuMu 的运行实例扫描在包内部读取进程命令行并解析实例号。 |
| `convert_display_name(simulator_type, multi_instance)` | 已移除。BlueStacks 相关函数直接接收显示名称（大小写敏感）；默认名由 `region` 决定。 |
| `get_display_name_uuid(uuid)` | 已移除。无直接替代；如只需识别 BlueStacks 区域，可用 `bluestacks.detect_region_for_pid(pid)`。 |
| `auto_scan()` | 已移除。使用各包的 `scan_running()`；`autosearch()` 返回运行实例的 ADB 地址列表；`nox.scan_running()` 仅为返回 `[]` 的占位。 |
| `mumu12_api_backend(simulator_type, multi_instance, operation)` | 已移除（上一版顶层的 `mumu_api_backend` 也已移除）。使用 `mumu.MuMuInstance` 的 `start` / `stop` / `adb_address` / `device_dir` / `nemu_client_path` / `set_keep_alive` / `status` / `info`。 |
| `simulator_cmd()` | 已移除。无直接替代；启动命令由各包内部构造（BlueStacks `HD-Player.exe --instance <key>`、LDPlayer `ldconsole.exe launch --index N`、MuMu Manager `control -v N launch`）。 |
| `process_native_api(input_type, process_input)` | 已移除。顶层改用 `emulator_manager.process_api` 模块的 `start` / `is_running` / `terminate`；包内部使用 `windows.common.process` 的辅助函数（含共享进程名快照、按匹配进程名前置批量预取的 PowerShell WMI 详情查询与按候选 PID 的惰性回退查询）。 |
| `return_bluestacks_type(pid)` | 已移除。使用 `bluestacks.detect_region_for_pid(pid)` 或 `bluestacks.detect_region_for_exe(exe_path)`，返回 `bluestacks_nxt` / `bluestacks_nxt_cn` / `None`。 |
| `config_write(...)` | 已移除。当前实现不提供写配置文件接口，也没有对应的自动配置写入功能。 |

旧 `mumu12_api_backend` 的常见 operation 对应关系：`start` / `stop` → `MuMuInstance.start()` / `stop()`；`get_path` → `home_dir`（或 `install_path`）；`get_manager_path` → `manager_path`；`get_device_path` → `device_dir()`；`get_nemu_client_path` → `nemu_client_path()`；`disable_app_keptlive` / `enable_app_keptlive` → `set_keep_alive(False)` / `set_keep_alive(True)`；`get_launch_status` → `status()`。

### 行为变化

- `autosearch()` 在 Windows 上无结果时返回 `[]`，不再返回 `None`；结果去重，按提供方隔离异常，且不包含 Nox。WSA 通过固定回环端口的 TCP 存活探测参与聚合（探测前先做安装检测门禁，确认未安装时跳过 TCP connect）。运行实例扫描改为共享进程名快照（每次 `autosearch()` 仅一次 `(pid, name)` 枚举）加按匹配进程名前置批量预取的 PowerShell WMI 详情查询，不再对全部进程读取 `exe` / `cmdline`；调用提供方扫描前先按共享快照中的进程名预筛，只扫描快照中实际存在对应进程名的提供方（避免无谓的注册表/安装探测），随后仅用命中的进程名常量执行一次 WMI 查询并填充每 PID 详情缓存，提供方扫描直接命中缓存；直接调用提供方 `scan_running()` 时未缓存 PID 才惰性执行单 PID PowerShell 查询；控制命令发出后会失效快照与详情缓存。
- `start_simulator_classic` 成功时返回完整 ADB 地址（`host:port`），而不是单独的端口号；`return_status=True` 返回 `[status, address]`，其中状态是启动调用后的即时快照，不是启动完成状态。
- `start_simulator_classic` / `stop_simulator_classic` 仅支持 `bluestacks_nxt`、`bluestacks_nxt_cn`、`mumu`、`mumu_global`、`leidian`；其他类型返回 `None` 或被忽略。旧文档中的 `yeshen`、`xiaoyao_nat` 以及 `mumu_classic` 不再被顶层经典入口接受（Nox 请用 `nox` 包，逍遥请用 `xiaoyao` 包）。`stop_simulator_classic` 正常路径下始终返回 `None`。
- LDPlayer 版本选择改为显式规则：同时注册 14 和 9 时，无版本的包级入口和经典入口抛 `LDPlayerVersionError`，不再静默选择；`autosearch()` 逐版本扫描并跳过失败版本。
- BlueStacks 启动、停止与状态改由 `bluestacks` 包实现（`start_instance` / `stop_instance` / `get_launch_status`），显示名默认值随区域；顶层经典入口只是薄封装。
- MuMu 改由 `MuMuInstance` 外观提供，注册表只在构造时探测一次；`v4` / `v5` / `v6` 版本隔离，主版本大于 6 使用 `v6`；v6+ 支持 `start(timeout=...)` / `stop(timeout=...)` 与 `status(refresh=True)`。
- WSA 新增包级支持（固定端口地址、TCP 存活探测、三态安装检测），但不提供生命周期，且 `autosearch()` 只探测默认回环地址；TCP 存活探测先经过安装检测门禁（`not_installed` 时直接返回 `[]`，不发起 TCP connect）。
- 跨平台占位后端仍返回 `None`（`autosearch` / `start_simulator_classic` / `stop_simulator_classic`）；不要在非 Windows 上假定 `autosearch()` 返回列表。

## 支持的操作

| 能力 | MuMu (`mumu` / `mumu_global`) | BlueStacks (intl / cn) | LDPlayer 14/9 | 逍遥 | 夜神 | WSA |
| --- | --- | --- | --- | --- | --- | --- |
| 安装探测 | 注册表（`DisplayVersion` / `InstallLocation` / `DisplayIcon`） | 注册表 + `BlueStacks.conf` | 注册表 `InstallDir` | — | — | 只读注册表 + 清单校验（三态） |
| 运行实例扫描 | `MuMuInstance.scan_running` | `bluestacks.scan_running` | `ldplayer.scan_running(version)` | `xiaoyao.scan_running` | 占位 `[]` | 安装检测门禁 + 固定端点 TCP 存活探测 |
| `autosearch()` 聚合 | 支持 | 支持 | 支持（逐版本） | 支持 | 不支持 | 支持（仅固定回环地址） |
| ADB 地址 | 支持（`adb_address()`） | 支持（端口/地址查询） | 支持（端口公式） | 支持（端口公式） | 支持（端口公式） | 支持（固定端口/自定义主机） |
| 启动/关闭 | 支持（`start` / `stop`；另有 `set_keep_alive`） | 支持（`start_instance` / `stop_instance`） | 支持（`start` / `stop`） | 不支持 | 不支持 | 不支持 |
| 运行状态查询 | `status()` / `info()` | `get_launch_status()` | `get_launch_status()` | 不支持 | 不支持 | 不支持 |
| 顶层经典启停 | 支持 | 支持 | 支持 | 不支持 | 不支持 | 不支持 |

其他通用能力：

- `process_api`：启动、查询、终止 exe / `.lnk` 进程（谨慎使用）。
- 直接运行诊断：`python -m core.device.emulator_manager`（或整包复制为顶层 `emulator_manager` 后 `python -m emulator_manager`）支持只读诊断与可选生命周期测试。
