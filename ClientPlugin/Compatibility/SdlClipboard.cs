using System;
using System.Collections.Concurrent;
using System.Runtime.InteropServices;
using System.Threading;
using VRage.Utils;

namespace ClientPlugin.Compatibility;

/// <summary>
/// SDL3 clipboard access serialized through <see cref="SdlRenderThread"/>.
/// Off-thread reads ask the SDL thread for the current text and wait briefly;
/// <see cref="RequestText"/> returns fresh text asynchronously on the game thread.
/// </summary>
internal static class SdlClipboard
{
    private const string Lib = "libSDL3.so";

    // How long an off-thread read waits for the SDL thread. SDL's own X11
    // selection wait is shorter, so this only trips when the thread is stuck.
    private const int OffThreadReadTimeoutMs = 2000;

    private static string s_cachedText = string.Empty;
    private static readonly object s_cacheLock = new object();
    private static readonly ConcurrentQueue<string> s_pendingSets = new ConcurrentQueue<string>();

    public static string GetText()
    {
        if (SdlRenderThread.IsCurrent)
            return ReadOnRenderThread() ?? CachedText();

        if (!SdlRenderThread.IsInitialized)
            return CachedText();

        // SDL access is confined to its thread. The cache alone would only
        // ever hold text copied in the game, never text from other apps.
        string text = null;
        var done = new ManualResetEventSlim(false);
        SdlRenderThread.Dispatch(() =>
        {
            text = ReadOnRenderThread();
            done.Set();
        });
        return done.Wait(OffThreadReadTimeoutMs) ? text ?? CachedText() : CachedText();
    }

    public static void SetText(string text)
    {
        text ??= string.Empty;

        // Publish the value before the render-thread pump reaches SDL.
        lock (s_cacheLock)
            s_cachedText = text;

        if (!SdlRenderThread.IsCurrent)
        {
            s_pendingSets.Enqueue(text);
            return;
        }

        SetTextOnRenderThread(text);
    }

    /// <summary>
    /// Reads SDL clipboard text on the render thread and invokes the callback
    /// on the next game-thread update. Off-thread <see cref="GetText"/> is cached.
    /// </summary>
    public static void RequestText(Action<string> callback)
    {
        if (callback == null)
            return;

        SdlRenderThread.Dispatch(() =>
        {
            string result = ReadOnRenderThread() ?? CachedText();
            if (string.IsNullOrEmpty(result))
                result = null;
            MainThreadDispatcher.Post(() => callback(result));
        });
    }

    // Reads the SDL clipboard and refreshes the cache, null when SDL fails.
    private static string ReadOnRenderThread()
    {
        // A write queued before this read must land first.
        PumpRenderThread();
        try
        {
            IntPtr ptr = SDL_GetClipboardText();
            try
            {
                string value =
                    ptr == IntPtr.Zero
                        ? string.Empty
                        : (Marshal.PtrToStringUTF8(ptr) ?? string.Empty);
                lock (s_cacheLock)
                    s_cachedText = value;
                return value;
            }
            finally
            {
                if (ptr != IntPtr.Zero)
                    SDL_free(ptr);
            }
        }
        catch (Exception ex)
        {
            // Preserve in-game clipboard access if the native binding fails.
            try
            {
                MyLog.Default?.WriteLineAndConsole(
                    $"[LinuxCompat] SdlClipboard read failed: {ex.Message}"
                );
            }
            catch { }
            return null;
        }
    }

    private static string CachedText()
    {
        lock (s_cacheLock)
            return s_cachedText;
    }

    /// <summary>
    /// Applies pending clipboard writes from the render thread.
    /// </summary>
    public static void PumpRenderThread()
    {
        // Only the newest pending clipboard value matters.
        string latest = null;
        bool any = false;
        while (s_pendingSets.TryDequeue(out var value))
        {
            latest = value;
            any = true;
        }

        if (any)
            SetTextOnRenderThread(latest ?? string.Empty);
    }

    private static void SetTextOnRenderThread(string text)
    {
        try
        {
            SDL_SetClipboardText(text);
        }
        catch (Exception ex)
        {
            try
            {
                MyLog.Default?.WriteLineAndConsole(
                    $"[LinuxCompat] SdlClipboard.SetText failed: {ex.Message}"
                );
            }
            catch { }
        }
    }

    [DllImport(Lib, EntryPoint = "SDL_GetClipboardText")]
    private static extern IntPtr SDL_GetClipboardText();

    [DllImport(Lib, EntryPoint = "SDL_SetClipboardText")]
    [return: MarshalAs(UnmanagedType.I1)]
    private static extern bool SDL_SetClipboardText(
        [MarshalAs(UnmanagedType.LPUTF8Str)] string text
    );

    [DllImport(Lib, EntryPoint = "SDL_free")]
    private static extern void SDL_free(IntPtr mem);
}
