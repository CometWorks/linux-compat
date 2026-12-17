using System;
using System.Diagnostics;
using HarmonyLib;
using Sandbox;

namespace ClientPlugin.Patches.SystemAbstraction;

[HarmonyPatch(typeof(MySandboxGame), nameof(MySandboxGame.ExitThreadSafe))]
[HarmonyPatchCategory("Finish")]
static class MySandboxGameExitThreadSafePatch
{
#if MAGNETAR
    // ExitThreadSafe can hang while waiting for tasks on Linux.
    static bool Prefix()
    {
        MySandboxGame.IsExiting = true;
        Process.GetCurrentProcess().Kill();
        return false;
    }
#else
    internal static Action BeforeKill;

    // Release the display before Pulsar runs its exit prefix.
    [HarmonyPriority(Priority.First)]
    static void Prefix()
    {
        MySandboxGame.IsExiting = true;
        try
        {
            BeforeKill?.Invoke();
        }
        catch (Exception e)
        {
            Console.WriteLine($"[LinuxCompat] Failed to leave exclusive fullscreen on exit: {e}");
        }
    }
#endif
}
