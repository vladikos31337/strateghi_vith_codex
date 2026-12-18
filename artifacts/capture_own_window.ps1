$ErrorActionPreference = 'Stop'
$captureRoot = $PSScriptRoot
$captureInfo = Get-Content -LiteralPath (Join-Path $captureRoot 'window_environment.json') -Raw | ConvertFrom-Json
Add-Type -AssemblyName System.Drawing
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
public static class OwnGameCapture {
    [StructLayout(LayoutKind.Sequential)] public struct RECT {
        public int Left, Top, Right, Bottom;
    }
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr window, out RECT rect);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr window, IntPtr target, uint flags);
    public static void Save(long value, int expectedPid, string path) {
        IntPtr window = new IntPtr(value);
        uint pid;
        GetWindowThreadProcessId(window, out pid);
        if (pid != expectedPid) throw new Exception("Target is not the isolated game process.");
        RECT rect;
        if (!GetWindowRect(window, out rect)) throw new Exception("Game window is unavailable.");
        using (Bitmap bitmap = new Bitmap(rect.Right - rect.Left, rect.Bottom - rect.Top)) {
            using (Graphics graphics = Graphics.FromImage(bitmap)) {
                IntPtr dc = graphics.GetHdc();
                bool ok = PrintWindow(window, dc, 2);
                graphics.ReleaseHdc(dc);
                if (!ok) throw new Exception("PrintWindow failed.");
            }
            bitmap.Save(path, ImageFormat.Png);
        }
    }
}
'@
[OwnGameCapture]::Save([long]$captureInfo.hwnd, [int]$captureInfo.pid, (Join-Path $captureRoot 'game_window_review.png'))
Set-Content -LiteralPath (Join-Path $captureRoot 'window_capture.done') -Value 'captured'
Get-Item -LiteralPath (Join-Path $captureRoot 'game_window_review.png') | Select-Object Name, Length
