using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Reflection;
using ClientPlugin.Rewriter;
using ClientPlugin.Tools;
using HarmonyLib;
using Sandbox.Game.GameSystems;

namespace ClientPlugin.Patches.SystemAbstraction;

// UpdateConveyorEndpointMapping ends a recompute chunk once
// new TimeSpan(Stopwatch.GetTimestamp() - start).TotalMilliseconds > 10, which reads Stopwatch
// ticks as 100 ns TimeSpan ticks. The code is vanilla, but only Linux shows the bug: Windows (and
// Proton) report a 10 MHz Stopwatch, where the two tick lengths match. Linux reports 1 GHz, so a
// chunk ends after 0.1 ms instead of 10 ms. One chunk runs per update, and a full recompute of a
// large conveyor network takes over a minute instead of a few seconds. Reading both timestamps in
// 10 MHz ticks gives the chunk the 10 ms budget it has on Windows.
[HarmonyPatch(typeof(MyGridConveyorSystem), "UpdateConveyorEndpointMapping")]
[HarmonyPatchCategory("Finish")]
// ReSharper disable once UnusedType.Global
static class MyGridConveyorSystemUpdateConveyorEndpointMappingPatch
{
    // ReSharper disable once UnusedMember.Local
    static IEnumerable<CodeInstruction> Transpiler(
        IEnumerable<CodeInstruction> instructions,
        MethodBase patchedMethod
    )
    {
        var il = instructions.ToList();
        il.RecordOriginalCode(patchedMethod);

        var getTimestamp = AccessTools.Method(typeof(Stopwatch), nameof(Stopwatch.GetTimestamp));
        var windowsTimestamp = AccessTools.Method(
            typeof(WindowsStopwatch),
            nameof(WindowsStopwatch.GetTimestamp)
        );
        int calls = 0;
        foreach (var ci in il.Where(ci => ci.Calls(getTimestamp)))
        {
            ci.operand = windowsTimestamp;
            calls++;
        }
        if (calls != 2)
            throw new InvalidOperationException(
                $"MyGridConveyorSystemUpdateConveyorEndpointMappingPatch: Expected 2 Stopwatch.GetTimestamp calls, found {calls}."
            );

        il.RecordPatchedCode(patchedMethod);
        return il;
    }
}
