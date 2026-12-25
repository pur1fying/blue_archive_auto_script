# 在 macOS / Linux 操作系统安装 BAAS
::: warning
1. 请先检查你的操作系统架构 / 版本，确认是否适配[预编译的 BAAS_ocr_server](/develop_doc/script/ocr#预编译版本-prebuild-version)（macOS 目前仅提供 Apple Silicon `arm64` 预编译 OCR）。
2. 如果你希望使用开箱即用的桌面端（自动准备 Python、依赖与 OCR），推荐优先使用 [BAAS Tauri](https://github.com/Kiramei/baas-tauri/releases) 的 macOS `aarch64.dmg`；以下为源码手动安装方式。
3. 源码安装默认你会使用基本的命令行指令。
:::


## 源码安装步骤

1. 安装 `uv` 或 `miniconda` / `conda`，创建 Python 3.9 虚拟环境（以 `conda` 为例）：
    ```bash
    conda create -n baas_env python=3.9
    conda activate baas_env
    ```
2. 克隆仓库：
    ```bash
    git clone https://github.com/pur1fying/blue_archive_auto_script.git
    ```
3. **进入安装目录**：
    ```bash
    cd blue_archive_auto_script
    ```
4. 安装依赖：
    ```bash
    pip install -r requirements-linux.txt
    ```
    国内用户可使用清华源加速：
    ```bash
    pip install -r requirements-linux.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    ```
5. 启动：
    ```bash
    python window.py
    ```

## macOS 用户须知

1. **ADB 配置**：推荐通过 Homebrew 安装 `android-platform-tools`（`brew install --cask android-platform-tools`），或使用 Android Studio / MuMuPlayer Pro 自带的 `adb`。如果使用非标准路径，也可以将 `adb` 放入 `PATH` 环境变量或 `adbutils` 目录中。
2. **模拟器**：Apple Silicon macOS 推荐使用 MuMuPlayer Pro（`/Applications/MuMuPlayer.app`），在设置中选择 ADB / `scrcpy` 截图与控制方式，默认实例端口通常为 `127.0.0.1:16384`（可在 MuMuPlayer 开发者设置中查看）。
3. **OCR 首次启动**：如源码运行下遇到 `BAAS_ocr_server` 无法连接，可检查 `core/ocr/baas_ocr_client/bin/config/global_setting.json` 中的 `"/ocr/server/host"` 是否为 `"localhost"`，并确认 `BAAS_ocr_server` 具备可执行权限（`chmod +x`）。
