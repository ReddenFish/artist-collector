// 画师收集器 · Windows 桌面启动器（WinExe）
//
// 作用与旧的 画师收集器.vbs 等价但更健壮：
//   1. 以 exe 自身所在目录作为项目根（目录移动、中文路径、空格路径均可）；
//   2. 依次定位 pythonw.exe（LOCALAPPDATA → 已知用户目录 → 注册表 → PATH），
//      找不到 pythonw 时退回 python.exe 并隐藏控制台窗口；
//   3. 以项目根为工作目录、隐藏窗口启动 app\desktop.py，随后立即返回；
//      后台服务的复用/拉起与桌面窗口由 desktop.py 自己负责（不会重复起 server）。
//
// 构建：python tools/build_launcher.py   （调用系统自带 .NET Framework csc.exe）
// 运行：画师收集器.exe [--check | --backend-only | --debug | --port <N> | --help]

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32;

[assembly: AssemblyTitle("画师收集器")]
[assembly: AssemblyDescription("画师收集器桌面启动器（WinExe，无控制台窗口）")]
[assembly: AssemblyProduct("画师收集器")]
[assembly: AssemblyCompany("画师收集器")]
[assembly: AssemblyCopyright("Copyright © 2026 画师收集器")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace ArtistCollector.Launcher
{
    internal static class Program
    {
        private const string AppTitle = "画师收集器";
        private const string LauncherVersion = "1.0.0";
        private const int DefaultPort = 8788;
        private const string ExpectedService = "画师档案库";

        private const int ExitOk = 0;
        private const int ExitLaunchFailed = 1;
        private const int ExitEnvironment = 2;
        private const int ExitBackendUnhealthy = 3;

        private const int AttachParentProcess = -1;
        private const int StdOutputHandle = -11;
        private const uint FileTypeDisk = 1;
        private const uint FileTypeChar = 2;
        private const uint FileTypePipe = 3;

        private const uint MbOk = 0x00000000;
        private const uint MbIconError = 0x00000010;
        private const uint MbTopMost = 0x00040000;

        private const int HealthTimeoutMs = 1500;

        private static readonly UTF8Encoding Utf8NoBom = new UTF8Encoding(false);
        private static string _root = "";
        private static string _logPath = "";
        private static readonly object LogLock = new object();

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AttachConsole(int dwProcessId);

        [DllImport("kernel32.dll")]
        private static extern IntPtr GetStdHandle(int nStdHandle);

        [DllImport("kernel32.dll")]
        private static extern uint GetFileType(IntPtr hFile);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);

        private sealed class LauncherOptions
        {
            public bool Check;
            public bool BackendOnly;
            public bool Debug;
            public bool Help;
            public int Port = DefaultPort;
            public string Error;
        }

        private sealed class PythonInfo
        {
            public string WindowedPath;
            public string WindowedSource;
            public string ConsolePath;
            public string ConsoleSource;
            public string ChosenPath;
            public bool ChosenWindowed;
            public readonly List<string> Diagnostics = new List<string>();
        }

        private sealed class HealthResult
        {
            public bool Healthy;
            public int Pid = -1;
            public int Artists = -1;
            public string Detail = "";
        }

        [STAThread]
        private static int Main(string[] args)
        {
            _root = ResolveRoot();
            _logPath = Path.Combine(_root, Path.Combine("data", Path.Combine("logs", "launcher-exe.log")));

            bool rawCheck = false;
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--check") rawCheck = true;
            }

            LauncherOptions o = ParseArgs(args);
            bool wantsConsole = o.Help || o.Check || rawCheck;
            bool consoleReady = wantsConsole && PrepareConsole();
            string exePath = ResolveExePath();

            Log("INFO", string.Format(
                CultureInfo.InvariantCulture,
                "==== launcher v{0} start | mode={1} | root={2} | exe={3} | args=[{4}]",
                LauncherVersion,
                o.Help ? "help" : (o.Check ? "check" : "launch"),
                _root,
                exePath,
                string.Join(" ", args)));

            try
            {
                if (o.Help)
                {
                    WriteConsole(consoleReady, BuildUsage());
                    Log("INFO", "help displayed");
                    return ExitOk;
                }

                if (o.Error != null)
                {
                    Log("ERROR", "argument error: " + o.Error);
                    if (rawCheck || o.Check)
                    {
                        string report = "画师收集器启动器 v" + LauncherVersion + " · --check\r\n"
                            + "result   : FAIL (exit 2) - 参数错误: " + o.Error + "\r\n";
                        WriteConsole(consoleReady, report);
                        return ExitEnvironment;
                    }
                    ShowError("启动参数错误：" + o.Error
                        + "\r\n\r\n可用参数：--check、--backend-only、--debug、--port <N>、--help。"
                        + "\r\n详见 " + Path.Combine(_root, @"launcher\README.md"));
                    return ExitEnvironment;
                }

                string desktopPath = Path.Combine(Path.Combine(_root, "app"), "desktop.py");
                bool desktopFound = File.Exists(desktopPath);
                PythonInfo py = DiscoverPython();

                if (o.Check)
                {
                    return RunCheck(o, consoleReady, py, desktopPath, desktopFound, exePath);
                }
                return RunLaunch(o, py, desktopPath, desktopFound);
            }
            catch (Exception ex)
            {
                Log("ERROR", "unexpected exception: " + ex.ToString());
                if (rawCheck || o.Check)
                {
                    WriteConsole(consoleReady, "result   : FAIL (exit 1) - unexpected error: " + ex.Message + "\r\n");
                    return ExitLaunchFailed;
                }
                ShowError("画师收集器启动器发生意外错误：\r\n" + ex.Message + "\r\n\r\n日志：" + _logPath);
                return ExitLaunchFailed;
            }
        }

        // ------------------------------------------------------------------
        // 参数
        // ------------------------------------------------------------------

        private static bool TryParsePort(string value, out int port)
        {
            port = 0;
            int parsed;
            if (int.TryParse((value ?? "").Trim(), NumberStyles.None, CultureInfo.InvariantCulture, out parsed)
                && parsed >= 1 && parsed <= 65535)
            {
                port = parsed;
                return true;
            }
            return false;
        }

        private static LauncherOptions ParseArgs(string[] args)
        {
            LauncherOptions o = new LauncherOptions();
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i] ?? "";
                if (a == "--check") o.Check = true;
                else if (a == "--backend-only") o.BackendOnly = true;
                else if (a == "--debug") o.Debug = true;
                else if (a == "--help" || a == "-h" || a == "/?" || a == "-?") o.Help = true;
                else if (a == "--port" || a == "-p")
                {
                    if (i + 1 >= args.Length)
                    {
                        o.Error = "--port 需要一个端口号（1-65535）";
                        break;
                    }
                    i++;
                    int port;
                    if (!TryParsePort(args[i], out port))
                    {
                        o.Error = "--port 端口无效: " + args[i];
                        break;
                    }
                    o.Port = port;
                }
                else if (a.StartsWith("--port=", StringComparison.OrdinalIgnoreCase))
                {
                    int port;
                    if (!TryParsePort(a.Substring("--port=".Length), out port))
                    {
                        o.Error = "--port 端口无效: " + a.Substring("--port=".Length);
                        break;
                    }
                    o.Port = port;
                }
                else
                {
                    o.Error = "未知参数: " + a;
                    break;
                }
            }
            return o;
        }

        private static string BuildUsage()
        {
            StringBuilder sb = new StringBuilder();
            sb.AppendLine("画师收集器启动器 v" + LauncherVersion + "（Windows WinExe，无控制台窗口）");
            sb.AppendLine("用法: 画师收集器.exe [选项]");
            sb.AppendLine("  （无参数）       隐藏启动 app\\desktop.py：复用/拉起后台服务并打开 Qt 原生桌面窗口，随后立即返回");
            sb.AppendLine("  --backend-only   透传给 desktop.py：只确保后台服务在运行，不打开桌面窗口");
            sb.AppendLine("  --debug          兼容参数，透传给 desktop.py（Qt 原生窗口不提供网页 devtools）");
            sb.AppendLine("  --port <N>       后台端口（默认 8788）；同时透传给 desktop.py 并用于 --check 健康检查");
            sb.AppendLine("  --check          不启动任何进程；检查根目录、desktop.py、pythonw/python 与后端健康，");
            sb.AppendLine("                   输出到标准输出（若被重定向/附着控制台）并写日志，以退出码报告");
            sb.AppendLine("  --help, -h       显示本帮助");
            sb.AppendLine("退出码: 0 就绪/已启动; 2 环境或参数错误; 3 --check 时后端不健康; 1 拉起失败或意外错误");
            sb.AppendLine("环境变量: ARTIST_COLLECTOR_PYTHON 可强制指定 python.exe/pythonw.exe（特殊安装或测试用）");
            sb.AppendLine("日志: " + _logPath);
            sb.AppendLine("说明: 从资源管理器双击 --check 时不会有控制台输出，请查看日志文件。");
            return sb.ToString();
        }

        // ------------------------------------------------------------------
        // 控制台输出（WinExe 默认没有控制台）
        // ------------------------------------------------------------------

        private static StreamWriter _consoleOut;

        private static bool PrepareConsole()
        {
            try
            {
                IntPtr h = GetStdHandle(StdOutputHandle);
                bool valid = h != IntPtr.Zero && h != new IntPtr(-1);
                uint type = valid ? GetFileType(h) : 0;

                if (type == FileTypeDisk || type == FileTypePipe)
                {
                    // stdout 已被重定向到文件/管道：统一输出 UTF-8，便于脚本/测试读取。
                    _consoleOut = new StreamWriter(Console.OpenStandardOutput(), Utf8NoBom, 4096);
                    _consoleOut.AutoFlush = true;
                    return true;
                }

                if (type == FileTypeChar)
                {
                    // 已带有控制台句柄（部分启动方式会传递）；尝试附着父控制台但不强制。
                    AttachConsole(AttachParentProcess);
                    _consoleOut = new StreamWriter(Console.OpenStandardOutput(), Console.OutputEncoding, 4096);
                    _consoleOut.AutoFlush = true;
                    return true;
                }

                if (AttachConsole(AttachParentProcess))
                {
                    _consoleOut = new StreamWriter(Console.OpenStandardOutput(), Console.OutputEncoding, 4096);
                    _consoleOut.AutoFlush = true;
                    return true;
                }
            }
            catch
            {
                // 没有可写的控制台（例如资源管理器双击 --check）：只写日志文件。
            }
            return false;
        }

        private static void WriteConsole(bool consoleReady, string text)
        {
            if (!consoleReady || _consoleOut == null) return;
            try
            {
                _consoleOut.Write(text);
                _consoleOut.Flush();
            }
            catch
            {
                // 输出失败不影响 --check 的退出码与日志。
            }
        }

        // ------------------------------------------------------------------
        // 日志与消息框
        // ------------------------------------------------------------------

        private static void Log(string level, string message)
        {
            try
            {
                string dir = Path.GetDirectoryName(_logPath);
                if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                string line = string.Format(
                    CultureInfo.InvariantCulture,
                    "[{0}] [{1}] {2}\r\n",
                    DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture),
                    level,
                    message);
                byte[] bytes = Utf8NoBom.GetBytes(line);
                lock (LogLock)
                {
                    using (FileStream fs = new FileStream(_logPath, FileMode.Append, FileAccess.Write, FileShare.ReadWrite))
                    {
                        fs.Write(bytes, 0, bytes.Length);
                    }
                }
            }
            catch
            {
                // 日志失败不能阻止启动；--check 会把日志路径打印出来。
            }
        }

        private static void ShowError(string text)
        {
            try
            {
                MessageBoxW(IntPtr.Zero, text, AppTitle, MbOk | MbIconError | MbTopMost);
            }
            catch
            {
                // 忽略：没有交互桌面时无法弹窗，日志里已有记录。
            }
        }

        // ------------------------------------------------------------------
        // 自身定位
        // ------------------------------------------------------------------

        private static string ResolveRoot()
        {
            string root = null;
            try { root = AppDomain.CurrentDomain.BaseDirectory; } catch { }
            if (string.IsNullOrEmpty(root))
            {
                try { root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location); } catch { }
            }
            if (string.IsNullOrEmpty(root))
            {
                try { root = Path.GetDirectoryName(Environment.GetCommandLineArgs()[0]); } catch { }
            }
            if (string.IsNullOrEmpty(root)) return "";
            try
            {
                root = Path.GetFullPath(root);
                if (root.Length > 3)
                {
                    root = root.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                }
            }
            catch { }
            return root;
        }

        private static string ResolveExePath()
        {
            try
            {
                string loc = Assembly.GetExecutingAssembly().Location;
                if (!string.IsNullOrEmpty(loc))
                {
                    // 例如从 `.\画师收集器.exe` 启动时 Location 会带 `.\`，规范化为完整路径用于展示与日志。
                    try { return Path.GetFullPath(loc); } catch { return loc; }
                }
            }
            catch { }
            try
            {
                return Path.Combine(_root, "画师收集器.exe");
            }
            catch { return ""; }
        }

        // ------------------------------------------------------------------
        // Python 发现
        // ------------------------------------------------------------------

        private static void AddCandidate(
            List<KeyValuePair<string, string>> list,
            HashSet<string> seen,
            string path,
            string source)
        {
            if (string.IsNullOrEmpty(path)) return;
            string expanded;
            try { expanded = Environment.ExpandEnvironmentVariables(path.Trim().Trim('"')); }
            catch { expanded = path.Trim(); }
            if (string.IsNullOrEmpty(expanded)) return;
            string full;
            try { full = Path.GetFullPath(expanded); }
            catch { full = expanded; }
            if (string.IsNullOrEmpty(full)) return;
            if (!seen.Add(full)) return;
            list.Add(new KeyValuePair<string, string>(full, source));
        }

        private static void CollectRegistryPython(
            RegistryHive hive,
            RegistryView view,
            string label,
            List<KeyValuePair<string, string>> win,
            List<KeyValuePair<string, string>> con,
            HashSet<string> seen,
            PythonInfo info)
        {
            try
            {
                using (RegistryKey baseKey = RegistryKey.OpenBaseKey(hive, view))
                using (RegistryKey core = baseKey.OpenSubKey(@"SOFTWARE\Python\PythonCore"))
                {
                    if (core == null) return;
                    string[] tags = core.GetSubKeyNames();
                    Array.Sort(tags, StringComparer.OrdinalIgnoreCase);
                    for (int i = tags.Length - 1; i >= 0; i--)
                    {
                        string tag = tags[i];
                        using (RegistryKey key = core.OpenSubKey(tag + @"\InstallPath"))
                        {
                            if (key == null) continue;
                            string where = "registry:" + label + "\\PythonCore\\" + tag + "\\InstallPath";
                            string winExe = key.GetValue("WindowedExecutablePath") as string;
                            string exe = key.GetValue("ExecutablePath") as string;
                            string dir = key.GetValue(null) as string;

                            if (!string.IsNullOrEmpty(winExe)) AddCandidate(win, seen, winExe, where);
                            if (!string.IsNullOrEmpty(exe))
                            {
                                AddCandidate(con, seen, exe, where);
                                try
                                {
                                    string exeDir = Path.GetDirectoryName(Environment.ExpandEnvironmentVariables(exe));
                                    if (!string.IsNullOrEmpty(exeDir))
                                    {
                                        AddCandidate(win, seen, Path.Combine(exeDir, "pythonw.exe"), where + " (companion)");
                                    }
                                }
                                catch { }
                            }
                            if (!string.IsNullOrEmpty(dir))
                            {
                                string dirExpanded = Environment.ExpandEnvironmentVariables(dir);
                                AddCandidate(win, seen, Path.Combine(dirExpanded, "pythonw.exe"), where + " (InstallPath dir)");
                                AddCandidate(con, seen, Path.Combine(dirExpanded, "python.exe"), where + " (InstallPath dir)");
                            }
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                info.Diagnostics.Add("registry " + label + " read failed: " + ex.Message);
            }
        }

        private static PythonInfo DiscoverPython()
        {
            PythonInfo info = new PythonInfo();
            List<KeyValuePair<string, string>> win = new List<KeyValuePair<string, string>>();
            List<KeyValuePair<string, string>> con = new List<KeyValuePair<string, string>>();
            HashSet<string> seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            // 高级/测试覆盖：显式指定后不再自动探测，便于隔离验证“找不到 Python”的失败路径。
            string overridePath = Environment.GetEnvironmentVariable("ARTIST_COLLECTOR_PYTHON");
            if (!string.IsNullOrEmpty(overridePath))
            {
                string expanded = Environment.ExpandEnvironmentVariables(overridePath.Trim().Trim('"'));
                if (File.Exists(expanded))
                {
                    string full = Path.GetFullPath(expanded);
                    bool windowed = Path.GetFileName(full).Equals("pythonw.exe", StringComparison.OrdinalIgnoreCase);
                    if (windowed)
                    {
                        info.WindowedPath = full;
                        info.WindowedSource = "env:ARTIST_COLLECTOR_PYTHON";
                    }
                    else
                    {
                        info.ConsolePath = full;
                        info.ConsoleSource = "env:ARTIST_COLLECTOR_PYTHON";
                    }
                    info.ChosenPath = full;
                    info.ChosenWindowed = windowed;
                    info.Diagnostics.Add("ARTIST_COLLECTOR_PYTHON 覆盖生效: " + full);
                }
                else
                {
                    info.Diagnostics.Add("ARTIST_COLLECTOR_PYTHON 指向的文件不存在: " + expanded);
                }
                return info;
            }

            // 1) %LOCALAPPDATA%\Programs\Python\Python310\pythonw.exe（本项目实际使用的 Python）
            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (string.IsNullOrEmpty(localAppData)) localAppData = Environment.GetEnvironmentVariable("LOCALAPPDATA");
            if (!string.IsNullOrEmpty(localAppData))
            {
                AddCandidate(win, seen, Path.Combine(localAppData, @"Programs\Python\Python310\pythonw.exe"), "LOCALAPPDATA");
                try
                {
                    string pyRoot = Path.Combine(localAppData, @"Programs\Python");
                    if (Directory.Exists(pyRoot))
                    {
                        string[] dirs = Directory.GetDirectories(pyRoot, "Python*");
                        Array.Sort(dirs, StringComparer.OrdinalIgnoreCase);
                        for (int i = dirs.Length - 1; i >= 0; i--)
                        {
                            AddCandidate(win, seen, Path.Combine(dirs[i], "pythonw.exe"), "LOCALAPPDATA(其他版本)");
                        }
                    }
                }
                catch (Exception ex)
                {
                    info.Diagnostics.Add("scan %LOCALAPPDATA%\\Programs\\Python failed: " + ex.Message);
                }
            }

            // 2) 已知用户目录（本机实际安装位置；其他用户请靠 LOCALAPPDATA/注册表/PATH）
            AddCandidate(win, seen, @"C:\Users\mimsd\AppData\Local\Programs\Python\Python310\pythonw.exe", "known-profile");

            // 3) 注册表 PEP 514：HKCU / HKLM（64 位视图）/ HKLM（32 位视图）/ HKCU（32 位视图）
            CollectRegistryPython(RegistryHive.CurrentUser, RegistryView.Registry64, "HKCU", win, con, seen, info);
            CollectRegistryPython(RegistryHive.CurrentUser, RegistryView.Registry32, "HKCU32", win, con, seen, info);
            CollectRegistryPython(RegistryHive.LocalMachine, RegistryView.Registry64, "HKLM", win, con, seen, info);
            CollectRegistryPython(RegistryHive.LocalMachine, RegistryView.Registry32, "HKLM32", win, con, seen, info);

            // 4) PATH（等价于 where pythonw / where python，不额外拉起子进程）
            try
            {
                string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
                string[] entries = pathEnv.Split(new char[] { ';' }, StringSplitOptions.RemoveEmptyEntries);
                for (int i = 0; i < entries.Length; i++)
                {
                    string dir = entries[i].Trim().Trim('"');
                    if (string.IsNullOrEmpty(dir)) continue;
                    AddCandidate(win, seen, Path.Combine(dir, "pythonw.exe"), "PATH");
                    AddCandidate(con, seen, Path.Combine(dir, "python.exe"), "PATH");
                }
            }
            catch (Exception ex)
            {
                info.Diagnostics.Add("scan PATH failed: " + ex.Message);
            }

            // 为每个 pythonw 候选补齐同目录的 python.exe（找不到 pythonw 时的隐藏回退）。
            for (int i = 0; i < win.Count; i++)
            {
                try
                {
                    string dir = Path.GetDirectoryName(win[i].Key);
                    if (!string.IsNullOrEmpty(dir))
                    {
                        AddCandidate(con, seen, Path.Combine(dir, "python.exe"), win[i].Value + " (companion)");
                    }
                }
                catch { }
            }

            for (int i = 0; i < win.Count; i++)
            {
                if (File.Exists(win[i].Key))
                {
                    info.WindowedPath = win[i].Key;
                    info.WindowedSource = win[i].Value;
                    break;
                }
            }
            for (int i = 0; i < con.Count; i++)
            {
                if (File.Exists(con[i].Key))
                {
                    info.ConsolePath = con[i].Key;
                    info.ConsoleSource = con[i].Value;
                    break;
                }
            }

            if (info.WindowedPath != null)
            {
                info.ChosenPath = info.WindowedPath;
                info.ChosenWindowed = true;
            }
            else if (info.ConsolePath != null)
            {
                info.ChosenPath = info.ConsolePath;
                info.ChosenWindowed = false;
            }
            return info;
        }

        // ------------------------------------------------------------------
        // 后端健康检查（与 desktop.py health() 判定一致）
        // ------------------------------------------------------------------

        private static HealthResult CheckHealth(int port)
        {
            HealthResult r = new HealthResult();
            string url = string.Format(CultureInfo.InvariantCulture, "http://127.0.0.1:{0}/api/health", port);
            try
            {
                HttpWebRequest req = (HttpWebRequest)WebRequest.Create(url);
                req.Method = "GET";
                req.Timeout = HealthTimeoutMs;
                req.ReadWriteTimeout = HealthTimeoutMs;
                req.Proxy = null;
                req.KeepAlive = false;
                req.AllowAutoRedirect = false;
                req.UserAgent = "ArtistCollectorLauncher/" + LauncherVersion;
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                {
                    int status = (int)resp.StatusCode;
                    if (status != 200)
                    {
                        r.Detail = "HTTP " + status;
                        return r;
                    }
                    string body;
                    using (Stream stream = resp.GetResponseStream())
                    using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
                    {
                        body = reader.ReadToEnd();
                    }
                    bool ok = Regex.IsMatch(body, "\"ok\"\\s*:\\s*true");
                    Match serviceMatch = Regex.Match(body, "\"service\"\\s*:\\s*\"([^\"]*)\"");
                    string service = serviceMatch.Success ? serviceMatch.Groups[1].Value : "";
                    if (ok && service == ExpectedService)
                    {
                        r.Healthy = true;
                        Match pidMatch = Regex.Match(body, "\"pid\"\\s*:\\s*(\\d+)");
                        int pid;
                        if (pidMatch.Success && int.TryParse(pidMatch.Groups[1].Value, NumberStyles.None, CultureInfo.InvariantCulture, out pid))
                        {
                            r.Pid = pid;
                        }
                        Match artistsMatch = Regex.Match(body, "\"artists\"\\s*:\\s*(\\d+)");
                        int artists;
                        if (artistsMatch.Success && int.TryParse(artistsMatch.Groups[1].Value, NumberStyles.None, CultureInfo.InvariantCulture, out artists))
                        {
                            r.Artists = artists;
                        }
                        r.Detail = "pid=" + r.Pid + " artists=" + r.Artists;
                        return r;
                    }
                    r.Detail = "unexpected response (ok=" + ok + ", service=" + (service.Length == 0 ? "(none)" : service) + ")";
                    return r;
                }
            }
            catch (WebException wex)
            {
                if (wex.Status == WebExceptionStatus.Timeout
                    || (wex.InnerException != null && wex.InnerException is TimeoutException))
                {
                    r.Detail = "timeout after " + HealthTimeoutMs + "ms";
                }
                else if (wex.Status == WebExceptionStatus.ConnectFailure)
                {
                    r.Detail = "connection refused (backend not running on port " + port + ")";
                }
                else
                {
                    HttpWebResponse hr = wex.Response as HttpWebResponse;
                    if (hr != null) r.Detail = "HTTP " + (int)hr.StatusCode;
                    else r.Detail = wex.Status + ": " + wex.Message;
                }
                return r;
            }
            catch (Exception ex)
            {
                r.Detail = ex.GetType().Name + ": " + ex.Message;
                return r;
            }
        }

        // ------------------------------------------------------------------
        // --check
        // ------------------------------------------------------------------

        private static int RunCheck(
            LauncherOptions o,
            bool consoleReady,
            PythonInfo py,
            string desktopPath,
            bool desktopFound,
            string exePath)
        {
            StringBuilder sb = new StringBuilder();
            sb.AppendLine("画师收集器启动器 v" + LauncherVersion + " · --check");
            sb.AppendLine("launcher : " + exePath);
            sb.AppendLine("root     : " + _root);
            sb.AppendLine("desktop  : " + desktopPath + (desktopFound ? " [FOUND]" : " [NOT FOUND]"));

            if (py.WindowedPath != null)
            {
                sb.AppendLine("pythonw  : " + py.WindowedPath + " [FOUND] (source=" + py.WindowedSource + ")");
            }
            else
            {
                sb.AppendLine("pythonw  : [NOT FOUND]");
            }
            if (py.ConsolePath != null)
            {
                sb.AppendLine("python   : " + py.ConsolePath + " [FOUND] (source=" + py.ConsoleSource + ", hidden fallback)");
            }
            else
            {
                sb.AppendLine("python   : [NOT FOUND]");
            }

            if (py.ChosenPath != null && py.ChosenWindowed)
            {
                sb.AppendLine("mode     : pythonw (no console window)");
            }
            else if (py.ChosenPath != null)
            {
                sb.AppendLine("mode     : python.exe hidden (CreateNoWindow=true; pythonw not found)");
            }
            else
            {
                sb.AppendLine("mode     : unavailable (no Python 3 found)");
            }

            string url = string.Format(CultureInfo.InvariantCulture, "http://127.0.0.1:{0}/api/health", o.Port);
            HealthResult h = CheckHealth(o.Port);
            if (h.Healthy)
            {
                string detail = "HEALTHY";
                if (h.Pid > 0) detail += " pid=" + h.Pid.ToString(CultureInfo.InvariantCulture);
                if (h.Artists >= 0) detail += " artists=" + h.Artists.ToString(CultureInfo.InvariantCulture);
                sb.AppendLine("backend  : " + detail + " url=" + url);
            }
            else
            {
                sb.AppendLine("backend  : UNHEALTHY (" + h.Detail + ") url=" + url);
            }
            sb.AppendLine("log      : " + _logPath);
            for (int i = 0; i < py.Diagnostics.Count; i++)
            {
                sb.AppendLine("note     : " + py.Diagnostics[i]);
            }

            int code;
            string reason = "";
            if (!desktopFound || py.ChosenPath == null)
            {
                List<string> missing = new List<string>();
                if (!desktopFound) missing.Add("app\\desktop.py 不存在");
                if (py.ChosenPath == null) missing.Add("未找到可用的 pythonw.exe / python.exe");
                code = ExitEnvironment;
                reason = "FAIL (exit 2) - " + string.Join("; ", missing.ToArray());
            }
            else if (!h.Healthy)
            {
                code = ExitBackendUnhealthy;
                reason = "FAIL (exit 3) - backend is not healthy on port " + o.Port.ToString(CultureInfo.InvariantCulture);
            }
            else
            {
                code = ExitOk;
                reason = "OK (exit 0)";
            }
            sb.AppendLine("result   : " + reason);

            string report = sb.ToString();
            WriteConsole(consoleReady, report);
            Log("INFO", "check report:\r\n" + report);
            return code;
        }

        // ------------------------------------------------------------------
        // 正常启动
        // ------------------------------------------------------------------

        private static string QuoteArg(string s)
        {
            if (s == null) return "\"\"";
            if (s.Length > 0 && s.IndexOfAny(new char[] { ' ', '\t', '\n', '\v', '"' }) < 0) return s;
            StringBuilder sb = new StringBuilder();
            sb.Append('"');
            int backslashes = 0;
            for (int i = 0; i < s.Length; i++)
            {
                char c = s[i];
                if (c == '\\')
                {
                    backslashes++;
                }
                else if (c == '"')
                {
                    sb.Append('\\', backslashes * 2 + 1);
                    sb.Append('"');
                    backslashes = 0;
                }
                else
                {
                    if (backslashes > 0)
                    {
                        sb.Append('\\', backslashes);
                        backslashes = 0;
                    }
                    sb.Append(c);
                }
            }
            if (backslashes > 0) sb.Append('\\', backslashes * 2);
            sb.Append('"');
            return sb.ToString();
        }

        private static int RunLaunch(LauncherOptions o, PythonInfo py, string desktopPath, bool desktopFound)
        {
            if (!desktopFound)
            {
                string text = "未找到程序入口文件：\r\n" + desktopPath
                    + "\r\n\r\n请把「画师收集器.exe」放在画师收集器项目根目录（与 app 文件夹同级），"
                    + "不要单独移动或复制到其他位置。\r\n\r\n日志：" + _logPath;
                Log("ERROR", "desktop.py not found: " + desktopPath);
                ShowError(text);
                return ExitEnvironment;
            }
            if (py.ChosenPath == null)
            {
                string text = "未找到可用的 Python 3（pythonw.exe / python.exe），无法启动画师收集器。\r\n\r\n"
                    + "请安装 Python 3.10（安装时勾选「Add Python to PATH」），然后在项目根目录执行：\r\n"
                    + "    pip install -r requirements.txt\r\n\r\n"
                    + "下载地址：https://www.python.org/downloads/windows/\r\n\r\n"
                    + "如 Python 已安装在特殊位置，可设置环境变量 ARTIST_COLLECTOR_PYTHON 指向 pythonw.exe。\r\n\r\n"
                    + "日志：" + _logPath;
                Log("ERROR", "no usable Python 3 found (pythonw.exe / python.exe)");
                for (int i = 0; i < py.Diagnostics.Count; i++) Log("ERROR", "python discovery: " + py.Diagnostics[i]);
                ShowError(text);
                return ExitEnvironment;
            }
            return LaunchDesktop(o, py, desktopPath);
        }

        private static int LaunchDesktop(LauncherOptions o, PythonInfo py, string desktopPath)
        {
            List<string> parts = new List<string>();
            parts.Add(QuoteArg(desktopPath));
            parts.Add("--port");
            parts.Add(o.Port.ToString(CultureInfo.InvariantCulture));
            if (o.BackendOnly) parts.Add("--backend-only");
            if (o.Debug) parts.Add("--debug");
            string argumentLine = string.Join(" ", parts.ToArray());

            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = py.ChosenPath;
            psi.Arguments = argumentLine;
            psi.WorkingDirectory = _root;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.WindowStyle = ProcessWindowStyle.Hidden;
            try
            {
                if (string.IsNullOrEmpty(psi.EnvironmentVariables["PYTHONUTF8"])) psi.EnvironmentVariables["PYTHONUTF8"] = "1";
                if (string.IsNullOrEmpty(psi.EnvironmentVariables["PYTHONIOENCODING"])) psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
                psi.EnvironmentVariables["ARTIST_COLLECTOR_LAUNCHER"] = "exe";
            }
            catch (Exception ex)
            {
                Log("WARN", "set environment variables failed: " + ex.Message);
            }

            Log("INFO", string.Format(
                CultureInfo.InvariantCulture,
                "launch desktop.py | engine={0} ({1}) | windowed={2} | cwd={3} | args={4}",
                py.ChosenPath,
                py.ChosenWindowed ? "pythonw" : "python.exe-hidden",
                py.ChosenWindowed ? "true" : "false",
                _root,
                argumentLine));
            if (py.Diagnostics.Count > 0)
            {
                for (int i = 0; i < py.Diagnostics.Count; i++) Log("INFO", "note: " + py.Diagnostics[i]);
            }
            if (!py.ChosenWindowed)
            {
                Log("WARN", "pythonw.exe not found; using python.exe with CreateNoWindow=true / WindowStyle=Hidden");
            }

            try
            {
                Process p = Process.Start(psi);
                if (p == null)
                {
                    string msg = "无法启动画师收集器：系统未能创建 desktop.py 进程。\r\n\r\n命令：" + py.ChosenPath + " " + argumentLine
                        + "\r\n\r\n日志：" + _logPath;
                    Log("ERROR", "Process.Start returned null");
                    ShowError(msg);
                    return ExitLaunchFailed;
                }
                int pid = p.Id;
                p.Dispose();
                // 与 VBS 的 shell.Run(..., 0, False) 等价：不等待桌面窗口退出，由 desktop.py 常驻并复用后台。
                Log("INFO", "started desktop.py pid=" + pid + " | launcher exits immediately (does not wait for window)");
                return ExitOk;
            }
            catch (Exception ex)
            {
                string msg = "无法启动画师收集器。\r\n\r\n启动命令：" + py.ChosenPath + " " + argumentLine
                    + "\r\n工作目录：" + _root
                    + "\r\n错误：" + ex.Message
                    + "\r\n\r\n日志：" + _logPath;
                Log("ERROR", "Process.Start failed: " + ex.ToString());
                ShowError(msg);
                return ExitLaunchFailed;
            }
        }
    }
}
