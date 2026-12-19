# 画师收集器 · Windows 启动器（`画师收集器.exe`）

`画师收集器.exe` 是真正的原生 Windows GUI 启动器（WinExe，不是脚本、不是自解压包、不是 `.bat` 改名）：由 C# 源码用 Windows 自带的 .NET Framework 4.x `csc.exe` 编译，双击无黑窗。它只做一件事：以项目根为工作目录，隐藏启动 `app\desktop.py`（优先 `pythonw.exe`），然后立即退出；后端的单实例/复用、**Qt 原生桌面窗口**的创建与复用均由 `desktop.py` 负责。

日常使用：**双击根目录 `画师收集器.exe`，或桌面 / 开始菜单的「画师收集器」快捷方式**。不再需要运行任何脚本；旧的 `画师收集器.vbs`、`start.ps1` 仅为兼容保留，已不是默认入口。`app\desktop.py` 现在打开的是 **Qt 原生窗口**（`qt_app`），不使用 WebView2/浏览器页面，也**不提供网页 devtools**。

> 本文件只负责启动器；项目整体说明见根 `README.md`。下文测试矩阵/历史日志中的 WebView 页面、桌面 PID、27/155 等数字是旧网页版当时的记录，仅作时间线；当前产物与用法以本节及 `--check` 实测为准。 **11:52–12:00 最终核对**：当前 exe 仍为 54,272 bytes、mtime 08:39:55、SHA256 `bb2023c6…`；11:42:06 新 exe 以 `reuse backend pid=3036` 启动 Qt（当时 pythonw PID 14348），该窗口已于 11:46:05 由用户正常关闭（历史事件）；真实后端 11:38:46 最终重启为 PID 3036。本文历史章节的 PID 26864/30144/46340、227/461 位、旧 SHA `62ca3129…` 均非当前运行值。

## 1. 当前产物（2026-12-19 08:39:55 写盘 / 08:40 构建记录，最终 Qt 构建）

| 项目 | 值 |
| --- | --- |
| 路径 | `G:\画师收集器\画师收集器.exe`（项目根，与 `app` 同级） |
| 大小 | **54,272 bytes（53.0 KiB）** |
| SHA256 | `bb2023c6db2ca53655bec0311da58046af6ff3e797dc0e20266391abdb01e228` |
| 文件 mtime | `2026-12-19 08:39:55`（Asia/Shanghai；docs-qa 09:24 只读 `stat`/`sha256sum` 实测与上表一致；构建日志轮转至 08:40，故原“08:40”为构建记录时刻） |
| 文件类型 | PE32 可执行（MZ + PE 签名 @ 0x80，I386 / AnyCPU IL，.NET CLI 头存在） |
| 子系统 | **2 = WINDOWS_GUI**（无控制台黑窗；不是 `.bat/.cmd/.vbs/.py`） |
| 节 | `.text`、`.rsrc`、`.reloc`（COFF Characteristics=0x0102） |
| 嵌入资源 | `RT_ICON=6`（256/128/64/48/32/16）、`RT_GROUP_ICON=1`、`RT_VERSION=1`、`RT_MANIFEST=1` |
| 版本信息 | FileDescription/ProductName=`画师收集器`，FileVersion/ProductVersion=`1.0.0.0`，Company=`画师收集器` |
| 图标 | 复用项目 `app\assets\artist.ico`（27,314 bytes，6 个尺寸），经 `/win32icon:` 嵌入 |
| 签名 | 无代码签名（本地构建；若经网络分发可能触发 SmartScreen「未知发布者」提示） |

**Hash 提示**：`csc.exe` 的输出不是逐字节可复现的，同一源码两次重建大小同为 54,272 bytes 但 SHA256 不同（历史值 `11af65dd…`、`62ca3129…`、当前 `bb2023c6…`；不同输出路径/图标也会有差异）。上表记录的是 **2026-12-19 08:40 构建（exe mtime 08:39:55）的当前产物**；以后重建请以 `python tools/build_launcher.py` 末尾打印的 `SHA256` 为准，功能不变。

**当前用法校准**：

- 无参数：隐藏启动 `app\desktop.py`，确保后端后打开 **Qt 原生桌面窗口**，不再打开网页/WebView。
- `--debug`：仍作为兼容参数透传给 `desktop.py`，但 Qt 窗口**不提供网页 devtools**（不会弹出开发者工具）。
- `--check`：2026-12-19 08:40 重建后实测通过，输出 `backend HEALTHY`，当时后端 PID 46340、461 位；`--check` 不启动/重启任何进程。
- 下文测试记录里出现的旧桌面 PID、WebView/网页页面、Python 自启动样例等，都是改 Qt 之前的历史证据，不代表当前行为。

## 2. 文件与角色

| 文件 | 角色 |
| --- | --- |
| `画师收集器.exe` | 最终产物，根目录单文件 WinExe；仅依赖系统自带 .NET Framework 4.x 程序集，不附带额外运行库 |
| `launcher/Launcher.cs` | 启动器全部 C# 源码（约 41 KB，单个文件；版本 `1.0.0`） |
| `launcher/app.manifest` | 编译进 exe 的应用程序清单（DPI 感知等） |
| `tools/build_launcher.py` | 可重复构建/校验脚本（Python 标准库；仅回退生成图标时才用 Pillow） |
| `launcher/README.md` | 本文件 |
| `app/assets/artist.ico` | 项目已有图标（启动器直接复用，不修改） |
| `launcher/generated.ico` | 仅当项目没有任何可用 `.ico` 时由构建脚本用 Pillow 生成的蓝灰画板回退图标（256/128/64/48/32/16）；当前真实构建**不产生**此文件 |
| `install_autostart.ps1` | 已改为注册登录任务（`画师收集器.exe --backend-only`）并把桌面/开始菜单快捷方式指向 exe |
| `start.ps1` | 已改为兼容 shim：旧参数原样转给 `画师收集器.exe` |
| `stop.ps1` | 原样保留：停止后台服务 |
| `画师收集器.vbs` | 原样保留，仅兼容旧的 WScript → `pythonw app/desktop.py` 启动方式；快捷方式/自启已不引用 |
| `README.md` | 项目总文档（由文档负责人维护） |

## 3. 命令行用法

```powershell
# 在项目根目录；普通终端中可直接看到 --check 输出
.\画师收集器.exe --check
.\画师收集器.exe --port 8799 --check
.\画师收集器.exe --backend-only
.\画师收集器.exe --debug
.\画师收集器.exe --help
```

| 参数 | 作用 |
| --- | --- |
| 无参数 | 正常启动：发现 Python 与 `app\desktop.py` 后，以根为 cwd 隐藏启动 `desktop.py --port 8788`，**立即返回 0**；不等待窗口/后端，不自己探测、重启或结束任何后端 |
| `--check` | **不启动任何进程**（不启动 Python、不写桌面/后端状态）；检查自身路径、`app\desktop.py`、可用 pythonw/python，并请求 `http://127.0.0.1:<port>/api/health`（超时 1.5s，不走代理、不跟随重定向；要求 HTTP 200 且 `"ok": true` 且 `service` 为预期服务）。结果打印到已附加的控制台并总是写入日志；缺控制台（如资源管理器双击）时只写日志。**绝不弹窗** |
| `--backend-only` | 透传给 `desktop.py`：只确保后台服务在运行，不打开桌面窗口（供登录任务/脚本使用） |
| `--debug` | 透传给 `desktop.py`：兼容参数；当前 Qt 窗口不提供网页 devtools，不会打开开发者工具 |
| `--port <N>`（也支持 `--port=N`、`-p N`） | 后端端口，默认 8788；同时透传给 `desktop.py` 并用于 `--check` 健康检查；N 必须为 1–65535 的整数 |
| `--help`、`-h`、`/?`、`-?` | 打印用法/退出码/环境变量说明后退出 0 |
| 其他未知参数 | 参数错误：写日志/控制台，退出 2；不弹窗、不启动任何进程 |

参数可组合，例如 `--check --port 8799`、`--backend-only --debug`。参数 `--check` 优先于启动：只要出现 `--check`，任何情况下都不会启动进程或弹窗。

### 退出码

| 码 | 含义 |
| --- | --- |
| `0` | `--check` 全部就绪且后端健康；或正常启动时成功创建 `desktop.py` 进程（启动器随即退出，不代表窗口已显示）；`--help` |
| `1` | 正常启动失败或意外错误（例如 `Process.Start` 失败；同时弹出错误对话框） |
| `2` | 环境不满足（找不到 `desktop.py` / Python）或参数错误；`--check` 时不弹窗 |
| `3` | 仅 `--check`：环境 OK，但目标端口后端不健康（连接被拒、超时、非 200、响应不符） |

`--check` 的 `FAIL (exit 2/3)` 是环境/后端状态报告，不是启动器崩溃；`--check` 不创建后端。

### `--check` 输出样例（2026-12-19 04:16 最终产物、真实后端）

```text
画师收集器启动器 v1.0.0 · --check
launcher : G:\画师收集器\画师收集器.exe
root     : G:\画师收集器
desktop  : G:\画师收集器\app\desktop.py [FOUND]
pythonw  : C:\Users\mimsd\AppData\Local\Programs\Python\Python310\pythonw.exe [FOUND] (source=LOCALAPPDATA)
python   : C:\Users\mimsd\AppData\Local\Programs\Python\Python310\python.exe [FOUND] (source=registry:HKCU\PythonCore\3.10\InstallPath, hidden fallback)
mode     : pythonw (no console window)
backend  : HEALTHY pid=26864 artists=227 url=http://127.0.0.1:8788/api/health
log      : G:\画师收集器\data\logs\launcher-exe.log
result   : OK (exit 0)
```

当时真实后端为 `python.exe -u app/server.py --port 8788`（PID 26864，监听 8788），桌面窗口为 `pythonw.exe app\desktop.py --port 8788`（PID 30144）。`pid`/`artists` 是实时值，会随运行状态变化。

后端不在时样例行：`backend  : UNHEALTHY (timeout after 1500ms) ...`、`result   : FAIL (exit 3) - backend is not healthy on port 8799`。从资源管理器双击参数无法带 `--check`；想双击检查可建一个目标为 `"画师收集器.exe" --check` 的快捷方式，然后看日志。

### 日志

- 启动器日志：`<根>\data\logs\launcher-exe.log`（UTF-8 追加写）。记录每次检查/启动/错误；写日志失败不会阻止启动或改变 `--check` 退出码。
- 正常启动会记录：发现的 Python 引擎与来源、`windowed=true/false`、cwd、完整参数、`started desktop.py pid=… | launcher exits immediately (does not wait for window)` 或错误详情。
- `desktop.py` 自身日志由它写在自己的日志文件（实测有 `data\logs\desktop.log`，如 `reuse backend pid=… port=8788`、`backend ready …`）；**启动器自身不探测/等待后端就绪**，正常启动后若要确认就绪请用 `--check`。

## 4. 启动行为细节

1. **定位自身目录**：由正在执行的 exe 位置取 `Path.GetFullPath(...)` 的父目录作为根；不依赖当前工作目录或命令行里的相对路径写法（从 `C:\Windows`、`.\画师收集器.exe`、`G:\...\画师收集器.exe` 调用，`root` 都是 exe 所在目录）。
2. **Python 发现顺序**（`DiscoverPython`）：
   - 环境变量 `ARTIST_COLLECTOR_PYTHON`：显式覆盖。文件存在则只用它（按文件名判断 `pythonw.exe` 还是 `python.exe`）；**指向不存在的文件时不回退自动探测**（便于隔离测试“找不到 Python”），`--check` 会给出 `note` 并以 exit 2 结束。可写 `%VAR%` 形式，自动展开。
   - `%LOCALAPPDATA%\Programs\Python\Python310\pythonw.exe`（本机真实安装位置，实测命中，source=`LOCALAPPDATA`）。
   - `%LOCALAPPDATA%\Programs\Python\Python*\pythonw.exe`（其他版本，目录名倒序）。
   - 已知用户路径 `C:\Users\mimsd\AppData\Local\Programs\Python\Python310\pythonw.exe`（source=`known-profile`；其他用户靠 LOCALAPPDATA/注册表/PATH）。
   - 注册表 PEP 514（HKCU/HKLM 的 64 位与 32 位视图）登记的 `pythonw.exe` / `python.exe`。
   - `PATH` 中的 `pythonw.exe` / `python.exe`（等价 `where`，不额外拉起子进程）。
   - 同时为每个 pythonw 候选补齐同目录的 `python.exe` 作为回退。
   - 选择规则：**优先第一个存在的 pythonw**；没有 pythonw 才选 python.exe，并以 `CreateNoWindow=true`、`WindowStyle=Hidden` 隐藏运行；都没有时正常启动弹错误框（提示安装 Python 3.10、勾选 Add to PATH、`pip install -r requirements.txt`、python.org 下载、可用 `ARTIST_COLLECTOR_PYTHON` 指定），`--check` 则只报告并 exit 2。
3. **拉起进程**：`ProcessStartInfo.UseShellExecute=false`、`CreateNoWindow=true`、`WindowStyle=Hidden`，`FileName` 为选中的 Python，`Arguments` 为经过 Windows 规则引号的 `"<根>\app\desktop.py" --port <N> [--backend-only] [--debug]`，`WorkingDirectory=<根>`。不等子进程退出，`Process.Start` 成功后立刻释放 `Process` 句柄并返回 0（等价 VBS 的 `shell.Run(..., 0, False)`）。启动器不是单实例程序；并发双击由 `desktop.py` 自行处理复用/单实例。
4. **向子进程注入的环境变量**（仅当原本未设置）：`PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`；并设 `ARTIST_COLLECTOR_LAUNCHER=exe`（标记由 exe 拉起，桌面端可据此区分，不改变后端逻辑）。
5. **失败反馈**：仅**正常启动**时用 `MessageBoxW`（置顶错误图标）提示，例如缺少 `app\desktop.py`（请把 exe 留在项目根，不要单独移动）、缺少可用 Python、`Process.Start` 异常；同时写日志并返回 1/2。`--check`、`--help`、参数错误**永不弹窗**。
6. **不做什么**：不打开浏览器、不改注册表、不修改 `data\`（只追加启动器日志）、不结束任何已有进程、不直接发请求给后端（除 `--check`）。

## 5. 入口迁移（本轮已实际执行）

### 快捷方式与登录任务（`install_autostart.ps1` 已重写并运行成功）

- 计划任务 **`ArtistArchive-AutoStart`**：State=`Ready`，登录触发（`MSFT_TaskLogonTrigger`，AtLogOn，用户 `mimsd`，Interactive），Action 为 `G:\画师收集器\画师收集器.exe`，参数 `--backend-only`，工作目录 `G:\画师收集器`。登录时由 exe 隐藏确保后端在跑，供定时刷新使用；不会打开桌面窗口。注册失败时回退 `schtasks.exe /Create /SC ONLOGON`；脚本可重复执行（`-Force`）。
- **桌面快捷方式** `C:\Users\mimsd\Desktop\画师收集器.lnk` 与 **开始菜单** `C:\Users\mimsd\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\画师收集器.lnk`，重跑后回读：
  - `TargetPath=G:\画师收集器\画师收集器.exe`，`Arguments=[]`（无参数）
  - `WorkingDirectory=G:\画师收集器`，`IconLocation=G:\画师收集器\app\assets\artist.ico,0`，`Description=画师收集器 · 独立桌面版`
  - 不再使用 `wscript.exe` + `.vbs`。
- 重跑方式（仅在需要重建快捷方式/任务时；日常不用跑）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install_autostart.ps1
```

- **移动/重命名项目目录后**，请在新位置重跑一次该脚本：桌面/开始菜单快捷方式和计划任务登记的是绝对路径。脚本自身按所在目录定位根。任务栏固定项、其他自建快捷方式不在脚本范围内，需要手动重新指向。
- 登录触发本身未做真实注销/登录演练；已验证任务注册状态、动作字段，以及该动作 `画师收集器.exe --backend-only` 的手动真实运行。脚本需要当前用户权限（普通用户可注册自己的登录任务/改自己的快捷方式；若系统策略禁止，按报错处理）。

### `start.ps1` 兼容 shim（保留旧参数）

| 旧调用 | 现在行为 |
| --- | --- |
| `.\start.ps1` 或 `-OpenApp` | 以 `Start-Process` 启动 `画师收集器.exe`（无参数，工作目录=根），**立即返回**并提示已请求打开桌面窗口 |
| `.\start.ps1 -BackendOnly` 或 `-NoBrowser` | 以 `Start-Process` 启动 `画师收集器.exe --backend-only`，**立即返回**并提示已请求确保后台服务 |
| exe 缺失 | 提示未找到启动器并建议 `python tools\build_launcher.py`，exit 1 |

- 脚本带 UTF-8 BOM、兼容 Windows PowerShell 5.1 与 PowerShell 7；仅转发，不自己探测/等待/重启后端；旧行为“-BackendOnly 等到健康”已由 exe 立即返回取代，随后可用 `画师收集器.exe --check` 查就绪（desktop.py 会在后台等待就绪）。
- 该文件已用隔离 stub 根（含中文和空格的移动目录、从 `C:\Windows` 调用）实际运行三组参数，全部通过：返回 0 且 0.47–0.50s 内结束，stub 实际收到对应参数/根 cwd/隐藏 `pythonw.exe`。**未在真实根上直接运行 `start.ps1`**（避免在用户当前桌面上多开窗口）；真实根已直接验证 exe 的 `--check` 与 `--backend-only`。

### `stop.ps1` 与 `画师收集器.vbs`

- `stop.ps1` 未改动，用法不变（停止后台服务，见根 README）。
- `画师收集器.vbs` 原样保留，仅作旧脚本启动方式的兼容；默认入口已不再经过它。**建议保留不删**以避免外部旧快捷方式失效；没有发现仍需以 `.vbs` 作为默认入口的理由。

## 6. 构建

环境要求：Windows 10/11（自带 .NET Framework 4.x 与 `csc.exe`）；运行构建脚本只需系统 Python 3（标准库）。不需要管理员权限，不联网，不改真实 `data\`。

```powershell
cd G:\画师收集器
python tools\build_launcher.py                  # 编译 + PE/资源/版本校验 + --check 冒烟 + 原子替换根 exe
python tools\build_launcher.py --verify-only    # 不编译，只校验现有 exe 并跑 --check（除非 --skip-smoke）
python tools\build_launcher.py --skip-smoke     # 编译但不做 --check 冒烟
python tools\build_launcher.py --csc <csc.exe>  # 显式指定 csc（也支持环境变量 CSC_EXE）
```

- **编译器查找**：`%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe`（本机实测 `C:\WINDOWS\Microsoft.NET\Framework64\v4.0.30319\csc.exe`），再找 32 位 `%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe`，再 `CSC_EXE`/`--csc`；找不到会给出启用 .NET Framework 4.x 的提示并以 1 结束。
- **编译命令**（脚本内 `compile_launcher` 的实际参数）：`csc.exe /nologo /noconfig /target:winexe /platform:anycpu /optimize+ /debug- /utf8output /codepage:65001 /r:System.dll /r:System.Core.dll /win32icon:<icon> /win32manifest:<app.manifest> /out:<launcher/_build/画师收集器.exe> <launcher/Launcher.cs>`。`/target:winexe` 决定子系统为 GUI（无黑窗）；只引用系统程序集 `System.dll`、`System.Core.dll`（另有默认 mscorlib）；版本资源来自 `Launcher.cs` 内的 `[assembly: AssemblyVersion/AssemblyFileVersion/AssemblyTitle/AssemblyDescription/AssemblyCompany/AssemblyProduct]` 属性，由 csc 生成 `RT_VERSION`；`app.manifest` 经 `/win32manifest` 嵌入为 `RT_MANIFEST`。`csc` 自行去掉 `--flag:"..."` 的外层引号（手工再加引号会 CS2021），脚本已正确处理含空格/中文路径。
- **图标选择**：依次尝试 `app/assets/artist.ico`、`extension/icons/icon.ico`，校验 ICO 头/目录/尺寸；都缺失或损坏时才用 Pillow 生成 `launcher/generated.ico`（简洁蓝灰画板/图片图标，256/128/64/48/32/16 六尺寸；需要 Pillow，缺 Pillow 会构建失败并提示）。当前真实构建走第一项 `app\assets\artist.ico`。
- **4 个步骤**：1/4 csc 编译到 `launcher/_build/` 临时文件（源码/图标/清单/编译器缺失或 csc 非零退出均报错并 exit 1）；2/4 独立解析 PE 校验 MZ/PE、Machine/子系统=2、CLI 头、资源目录（必须含 RT_ICON/RT_GROUP_ICON/RT_VERSION/RT_MANIFEST）、版本串；3/4 `os.replace` 原子替换根 `画师收集器.exe`（被占用/杀软锁定时报错并 exit 1）；4/4 对最终产物复核并 `--check` 冒烟，结束时清理临时产物。脚本日志只打印到 stdout，不写文件。
- **冒烟语义**：`--check` 返回 0 → OK；返回 3（后端未运行/不健康）→ 记录“启动器正常工作，但后端未运行/不健康（exit 3；编译产物不受影响）”，不视为构建失败；其他退出码 → 失败。`--verify-only` 最终打印“校验通过。” exit 0；构建最终打印“构建完成 ✔”。
- 实测：真实根完整构建 exit 0，产物 54,272 bytes；`--verify-only`、`--verify-only --skip-smoke` exit 0；`--skip-smoke` 在完整编译路径上未单独重跑（只是跳过冒烟步骤，与已验证的构建共用编译/校验/替换逻辑）。**每次重建 SHA256 可能变化**。

## 7. 验证记录与可复现检查

### 7.1 最终产物静态/冒烟检查

```powershell
Get-FileHash .\画师收集器.exe -Algorithm SHA256   # 当前 bb2023c6…（见上）
(Get-Item .\画师收集器.exe).Length                # 54272
python tools\build_launcher.py --verify-only      # PE/资源/版本校验 + --check；当前 exit 0
.\画师收集器.exe --check                          # 当前 exit 0，输出见 §3
```

`--verify-only` 期望摘要：MZ [ok]、PE 签名 @ 0x80 [ok]、PE32、Machine 0x014c I386（AnyCPU-IL）、Subsystem 2 WINDOWS_GUI、CLI DataDirectory[14] 存在、资源 `RT_ICON=6, RT_GROUP_ICON=1, RT_VERSION=1, RT_MANIFEST=1`、版本 `1.0.0.0`、FileDescription/ProductName=`画师收集器`、`--check` 退出码 0。PE 由构建脚本按 PE/COFF 结构独立解析（非仅看扩展名或 MZ 头）。**旧构建复核（2026-12-19 04:20，旧哈希 `62ca3129…`；非当前产物）：`--verify-only` exit 0、打印“校验通过。”、SHA256 保持 `62ca3129…`；`--verify-only --skip-smoke` 也 exit 0。**

实测命令与结果（**历史记录：2026-12-19 04:16–04:20 的旧构建，SHA256 `62ca3129…` 为旧值**；最新 08:39–08:40 构建的当前哈希与 `--check` 见 §1 和 §3）：

| 检查 | 结果 |
| --- | --- |
| `.\画师收集器.exe --check`（真实根、真实后端） | exit 0；backend `HEALTHY pid=26864 artists=227` |
| `.\画师收集器.exe --check --port 8799`（孤立端口无监听） | exit 3；`UNHEALTHY (timeout after 1500ms)`；不弹窗、不启进程 |
| `ARTIST_COLLECTOR_PYTHON=C:\no\such\dir\pythonw.exe .\画师收集器.exe --check`（bash 写法；PowerShell 用 `$env:ARTIST_COLLECTOR_PYTHON='C:\no\such\dir\pythonw.exe'` 再运行） | exit 2；pythonw/python `[NOT FOUND]`；带覆盖文件不存在 note；不弹窗 |
| 覆盖为真实 `python.exe` 后 `--check` / `--backend-only` | exit 0；报告/使用 console python 的 hidden fallback |
| `.\画师收集器.exe --check --bogus` | exit 2；`参数错误`；不弹窗不启动 |
| `.\画师收集器.exe --port 0 --check` / `--port abc` | exit 2；`--port 端口无效` |
| `.\画师收集器.exe --help` | exit 0；打印完整用法/退出码 |
| `python tools\build_launcher.py`（历史 04:16 构建；旧 SHA 为历史值） | exit 0；产物 54,272 bytes，SHA256 `62ca3129…`；`--check` 冒烟 0 |
| `python tools\build_launcher.py --verify-only`（及 `--skip-smoke`） | exit 0、`校验通过。`；SHA256 仍为旧值 `62ca3129…`（非当前产物；当前见 §1） |
| 真实 `.\画师收集器.exe --backend-only` | exit 0、0.110s 返回；见 7.3 |
| 隔离移动目录 + 空格 + 中文的 `--check`/启动 | 全部通过；见 7.2 |
| 临时构建目录回退图标 / 复用项目图标 / `--verify-only` | 全部通过；见 7.4 |
| 入口脚本：快捷方式/任务回读、`start.ps1` 隔离 stub | 通过；见 §5 |

> 仓库**没有**独立的 `tools/test_launcher.py` 或已提交的自动化测试套件；上面这些命令与临时隔离 harness 即可复现。临时测试目录 `launcher/_test`、`launcher/_test_build`、`launcher/_build_run.log` 在验证后已全部清理（交付的 `launcher/` 仅 `Launcher.cs`、`app.manifest`、`README.md`）。

### 7.2 目录移动 / 中文 / 空格 / 工作目录无关（隔离 stub 测试）

做法：把 exe 复制到 `launcher\_test\移动 测试 目录\`，并在其 `app\desktop.py` 放临时 stub（记录 argv、cwd、可执行文件；睡 `STUB_SLEEP` 秒后退出）；从 `C:\Windows` 作为当前目录调用，不触碰真实后端/桌面窗口；测试后整个 `_test` 已删除。

- 移动目录 `--check` → exit 0，`root/launcher/desktop` 全指向移动后的中文+空格目录，仍检测到真实后端 `HEALTHY pid=26864`。
- 移动目录 `--port 8799 --backend-only --debug`（真实 pythonw，`STUB_SLEEP=2.5`，Popen 以 DEVNULL 接收输出）→ 启动器 **exit 0、约 0.11s 返回**（stub 约 2.58s 才 done）；stub 看到可执行文件 `…\Python310\pythonw.exe`、cwd=`G:\画师收集器\launcher\_test\移动 测试 目录`、argv=`[<移动根>\app\desktop.py, --port, 8799, --backend-only, --debug]`；注入 `ARTIST_COLLECTOR_LAUNCHER=exe`、`PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`。
- 无参数默认启动（移动 stub 根）→ exit 0、约 0.11s 返回；stub argv=`[<移动根>\app\desktop.py, --port, 8788]`、cwd/可执行文件同上；stub 正常跑完。
- `ARTIST_COLLECTOR_PYTHON=…\python.exe` + `--backend-only` → exit 0、隐藏 `python.exe` 被启动，argv 为 `[desktop.py, --port, 8788, --backend-only]`。
- 移动根缺 `desktop.py` → `--check` exit 2（desktop `[NOT FOUND]`）；缺 Python → `--check` exit 2（pythonw/python `[NOT FOUND]`）。均无弹窗。
- 说明：PowerShell `Start-Process`/Python `subprocess` 的输出管道会被 pythonw 子进程继承，用 `capture_output` 测“启动器立即返回”会误等子进程；测试应以 DEVNULL 或重定向到文件。这是测试方法注意事项，不是启动器阻塞。

### 7.3 真实启动：`--backend-only` 不重复启动后端（最终代码）（**历史记录：04:xx 旧构建、当时 PID 26864/30144；2026-12-19 08:40 最新产物 `--check` 为 PID 46340、461 位，见 §1**）

启动前真实进程：`python.exe -u app/server.py --port 8788`（PID **26864**，监听 8788）；`pythonw.exe G:\画师收集器\app\desktop.py --port 8788`（PID **30144**，桌面窗口已存在）；Eagle、用户 Chrome 等未触碰。

在真实根以 `Popen(DEVNULL)` 运行 `画师收集器.exe --port 8788 --backend-only`：启动器 **exit 0、0.110s 返回**。`launcher-exe.log` 新增 `launch desktop.py | engine=…\pythonw.exe (pythonw) | windowed=true | cwd=G:\画师收集器 | args=G:\画师收集器\app\desktop.py --port 8788 --backend-only`、`started desktop.py pid=43984 | launcher exits immediately (does not wait for window)`。`desktop.log` 新增 `reuse backend pid=26864 port=8788`、`backend ready pid=26864 artists=227`：desktop 的 `--backend-only` 临时 helper（43984）发现 8788 已由 26864 服务后复用并自行退出。

启动后快照：python/pythonw 进程仍只有 26864 与 30144（PID、命令行一致）；8788 监听 owner 仍为 26864；无 8799/8798 监听；30144 窗口仍在（MainWindowHandle 非零，标题「画师收集器」）；**没有新增或重复的后端 server**，没有动/关当时用户窗口。结论：exe → pythonw → desktop.py 真实链路正常，且 `--backend-only` 复用既有后端。

**未做的验证（如实声明）**：没有在用户当前真实桌面执行“无参数默认启动/真实双击”。因为当时 30144 的窗口已在运行，默认启动由 `desktop.py` 打开新 WebView 窗口，会在用户桌面新增窗口，且需要关闭自己新开的窗口才能不留痕迹，故按最小影响原则未做；无参数 → pythonw → `--port 8788` 启动链路已由 §7.2 的隔离 stub 覆盖，`--check` 与 `--backend-only` 已用真实 exe、真实 Python、真实后端验证。若要最终确认“双击后窗口出现/复用”，请在一个方便的时间由用户或 Lead 双击一次，并可把结果补充到验收记录。

### 7.4 构建脚本的分支覆盖（临时构建目录测试）

在 `launcher\_test_build\构建 测试 目录` 复制脚本/源码/清单/stub（从 `C:\Windows` 运行，已清理）：

- 无任何 `.ico`：Pillow 生成 `launcher/generated.ico`（16,991 bytes；尺寸 256/128/64/48/32/16；RT_ICON=6）→ 构建 exit 0，临时 exe 44,032 bytes，Subsystem=2，资源 RT_ICON=6/RT_GROUP_ICON=1/RT_VERSION=1/RT_MANIFEST=1，`--check` exit 0。
- 放回项目 `app/assets/artist.ico`：日志 `复用项目已有图标 app\assets\artist.ico（27314 bytes；尺寸 256,128,64,48,32,16）`，构建 exit 0，临时 exe 54,272 bytes；Subsystem=2；资源同最终产物；`--check` exit 0。
- `--verify-only`（在临时根）：exit 0、`校验通过。`。
- 说明：回退图标路径和已有图标路径都实际编译验证过；测试在临时目录进行，不覆盖真实产物/不污染真实 `launcher/`；临时目录随后已删除。

## 8. 已知限制与注意事项

1. **只适用于 Windows**，依赖系统 .NET Framework 4.x（Windows 10/11 自带；精简/受损系统若缺少 CLR/csc 会无法运行或需要启用 .NET Framework 4.x；编译需要能访问 `Framework64` 或 `Framework` 下的 `v4.0.30319\csc.exe`）。未在无 .NET 的干净机器上验证运行。
2. **exe 不是完全独立便携程序**：它依赖同目录树下完整的 `app\`、Python 3.10 及项目依赖。单独把 exe 复制走会弹出“未找到程序入口文件”错误；**请整体移动项目文件夹**。移动/重命名后需重跑 `install_autostart.ps1` 更新快捷方式/任务登记的绝对路径。本次验证过含中文+空格的新路径与从其他 cwd 启动；未验证跨盘/UNC/网络共享路径。
3. **未代码签名**：若通过下载/拷贝/邮件分发，SmartScreen 或安全软件可能提示“未知发布者”；本地构建的来源标记可能不同。未做杀软兼容性测试；个别杀软可能误报自编译 WinExe。
4. **SHA256 随重建变化**：见 §1；不要把本文件的 hash 当作跨次构建恒定的校验值；`--verify-only` 做结构与资源校验并打印当前 hash。
5. **Python 发现的实机覆盖有限**：真实环境只验证了 `%LOCALAPPDATA%\Programs\Python\Python310\pythonw.exe` 与 `ARTIST_COLLECTOR_PYTHON` 覆盖为 `python.exe`；注册表/PATH/其他版本目录/硬编码已知用户路径等是代码中的后备候选，未在每台机器/每种安装布局上逐一实测。`ARTIST_COLLECTOR_PYTHON` 指向不存在路径时**故意不自动回退**。非 `mimsd` 用户不会命中硬编码已知路径，但可通过 LOCALAPPDATA/注册表/PATH 命中。
6. **启动器不等后端就绪**：正常启动 exit 0 只代表已经成功创建 `desktop.py` 进程；窗口/后端是否最终就绪看 desktop.py 自身日志与 `--check`。正常启动不做健康探测（避免与 desktop.py 的启动流程竞争）。
7. **健康检查判定**：仅看目标端口 `/api/health` 的 HTTP 200 + JSON 字段正则匹配（`"ok": true` 与预期 `service`），超时 1.5s 固定、不可用参数调整；非 HTTPS、不支持 IPv6 `::1`；移动了后端端口时用 `--port` 同步指定。
8. **真实无参默认启动（窗口复用/新开行为）未在活桌面做**：见 §7.3；`desktop.py` 既有的健康复用逻辑未由本轮修改或重新验收窗口级行为；当时用户桌面 PID 30144 与后端 26864 全程保留未动。真实默认双击由用户/Lead 最终目视确认最稳妥。
9. **登录自启**未通过真实注销/重新登录触发验收；任务注册状态与动作已回读，动作命令已真实运行。若系统策略/优化工具禁用计划任务，自启不会生效，可在登录后双击 exe 或手动重跑安装脚本。
10. **`start.ps1` / `install_autostart.ps1`** 在 Windows PowerShell 5.1 环境实测（AST/实际运行/隔离 stub），未在 PowerShell 7 或禁用脚本执行策略的机器上实测；脚本带 BOM。若组织策略禁止脚本，直接双击 exe 不受影响（执行策略只约束 `.ps1`）。
11. **旧入口**：`画师收集器.vbs` 未改，仍依赖 `pythonw` 与脚本方式；`stop.ps1` 未改且未纳入本轮回归；根 `README.md` 的入口/文件树/自启说明由文档负责人更新，若仍显示旧流程以本文件和当前快捷方式为准。
12. **无独立自动测试脚本**：验证用的一次性 harness 已随 `_test*` 清理，复现按 §7 的命令/方法。桌面/开始菜单快捷方式仅这两个位置已迁移；任务栏固定项或用户自建快捷方式需自行重指。
