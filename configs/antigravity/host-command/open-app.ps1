param(
    [Parameter(Mandatory)]
    [ValidateSet('calculator', 'notepad', 'paint', 'chrome', 'edge')]
    [string]$App
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$apps = @{
    calculator = @("$env:SystemRoot\System32\calc.exe", 'CalculatorApp', 'Calculator')
    notepad    = @("$env:SystemRoot\System32\notepad.exe", 'Notepad')
    paint      = @('shell:AppsFolder\Microsoft.Paint_8wekyb3d8bbwe!App', 'mspaint')
    chrome     = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", 'chrome')
    edge       = @("$([Environment]::GetFolderPath('ProgramFilesX86'))\Microsoft\Edge\Application\msedge.exe", 'msedge')
}

Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;

public static class DesktopWindow {
    private delegate bool WindowCallback(IntPtr hwnd, IntPtr data);
    [DllImport("user32.dll")] private static extern bool EnumWindows(WindowCallback callback, IntPtr data);
    [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr hwnd, WindowCallback callback, IntPtr data);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out int pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int count);
    [DllImport("user32.dll")] public static extern IntPtr GetShellWindow();
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern IntPtr MonitorFromWindow(IntPtr hwnd, uint flags);
    [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr hwnd, uint attr, out int value, uint size);

    public static bool IsShown(IntPtr hwnd) {
        int cloaked;
        return hwnd != IntPtr.Zero && IsWindowVisible(hwnd) && !IsIconic(hwnd)
            && MonitorFromWindow(hwnd, 0) != IntPtr.Zero
            && DwmGetWindowAttribute(hwnd, 14, out cloaked, 4) == 0 && cloaked == 0;
    }

    // Packaged apps can own a child inside an ApplicationFrameHost top-level window.
    public static string FindTitle(int[] appPids) {
        string found = null;
        EnumWindows(delegate(IntPtr top, IntPtr unused) {
            if (!IsShown(top)) return true;
            int pid;
            GetWindowThreadProcessId(top, out pid);
            bool matches = Array.IndexOf(appPids, pid) >= 0;
            if (!matches) {
                EnumChildWindows(top, delegate(IntPtr child, IntPtr data) {
                    int childPid;
                    GetWindowThreadProcessId(child, out childPid);
                    matches = Array.IndexOf(appPids, childPid) >= 0;
                    return !matches;
                }, IntPtr.Zero);
            }
            if (!matches) return true;
            var title = new StringBuilder(512);
            if (GetWindowText(top, title, title.Capacity) == 0) return true;
            found = title.ToString();
            return false;
        }, IntPtr.Zero);
        return found;
    }
}
'@

if ([DesktopWindow]::GetShellWindow() -eq [IntPtr]::Zero) {
    throw 'The Windows desktop shell is unavailable in this session.'
}

$program, $names = $apps[$App]
Start-Process -FilePath $program
$timer = [Diagnostics.Stopwatch]::StartNew()
do {
    $appIds = @(Get-Process -Name $names -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
    $title = [DesktopWindow]::FindTitle($appIds)
    if ($title) {
        [ordered]@{app=$App; visible=$true; title=$title} | ConvertTo-Json -Compress
        exit 0
    }
    Start-Sleep -Milliseconds 200
} while ($timer.Elapsed.TotalSeconds -lt 8)
throw "Launch requested, but no visible $App window was verified."
