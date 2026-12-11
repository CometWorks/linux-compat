using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;
using System.Threading;
using ClientPlugin.Tools;
using HarmonyLib;
using ParallelTasks;

namespace ClientPlugin.Patches.SystemAbstraction;

// The worker pool counts the time its tasks run in an int of Stopwatch ticks: each worker adds
// (int)(end - start) per task and the scheduler sums the workers once per frame. Game.Update turns
// the sum into ThreadLoad and ThreadTime, and the cluster balancer reads ThreadLoadSmooth. An int
// holds 214 s of 10 MHz Windows ticks but only 2.1 s of 1 GHz Linux ticks, so on Linux a main
// thread stall of a few seconds while a worker is busy (a save, a large paste, a handover) wraps
// the sum into a large negative or a wrong positive value. MathHelper.Smooth then carries that
// sample for a while. These transpilers saturate the conversion and the sums at int.MaxValue
// instead, so the sum is right up to 2.1 s and reads as 2.1 s after a longer stall.
static class SchedulerWorkSaturation
{
    internal static int ToInt(long ticks) =>
        ticks > int.MaxValue ? int.MaxValue
        : ticks < 0 ? 0
        : (int)ticks;

    internal static int Add(int a, int b) => ToInt((long)a + b);

    internal static int InterlockedAdd(ref int location, int value)
    {
        int current = Volatile.Read(ref location);
        while (true)
        {
            int sum = Add(current, value);
            int seen = Interlocked.CompareExchange(ref location, sum, current);
            if (seen == current)
                return sum;
            current = seen;
        }
    }

    // The `add` that sums what ReadAndClearWorklog returns becomes a saturating add.
    internal static IEnumerable<CodeInstruction> SaturateWorklogSum(
        IEnumerable<CodeInstruction> instructions,
        MethodBase patchedMethod,
        string patchName
    )
    {
        var il = instructions.ToList();
        il.RecordOriginalCode(patchedMethod);
        var add = AccessTools.Method(typeof(SchedulerWorkSaturation), nameof(Add));
        int replaced = 0;
        for (int k = 1; k < il.Count; k++)
        {
            if (
                il[k].opcode == OpCodes.Add
                && il[k - 1].operand is MethodInfo { Name: "ReadAndClearWorklog" }
            )
            {
                il[k].opcode = OpCodes.Call;
                il[k].operand = add;
                replaced++;
            }
        }
        if (replaced != 1)
            throw new InvalidOperationException(
                $"{patchName}: Expected 1 sum of ReadAndClearWorklog, found {replaced}."
            );
        il.RecordPatchedCode(patchedMethod);
        return il;
    }
}

[HarmonyPatch]
[HarmonyPatchCategory("Finish")]
// ReSharper disable once UnusedType.Global
static class PrioritizedSchedulerWorkerCloseWorkPatch
{
    // ReSharper disable once UnusedMember.Local
    static MethodBase TargetMethod() =>
        AccessTools.Method(AccessTools.Inner(typeof(PrioritizedScheduler), "Worker"), "CloseWork");

    // ReSharper disable once UnusedMember.Local
    static IEnumerable<CodeInstruction> Transpiler(
        IEnumerable<CodeInstruction> instructions,
        MethodBase patchedMethod
    )
    {
        var il = instructions.ToList();
        il.RecordOriginalCode(patchedMethod);

        var interlockedAdd = AccessTools.Method(
            typeof(Interlocked),
            nameof(Interlocked.Add),
            [typeof(int).MakeByRefType(), typeof(int)]
        );
        int conversions = 0,
            adds = 0;
        foreach (var ci in il)
        {
            if (ci.opcode == OpCodes.Conv_I4)
            {
                ci.opcode = OpCodes.Call;
                ci.operand = AccessTools.Method(
                    typeof(SchedulerWorkSaturation),
                    nameof(SchedulerWorkSaturation.ToInt)
                );
                conversions++;
            }
            else if (ci.Calls(interlockedAdd))
            {
                ci.operand = AccessTools.Method(
                    typeof(SchedulerWorkSaturation),
                    nameof(SchedulerWorkSaturation.InterlockedAdd)
                );
                adds++;
            }
        }
        if (conversions != 1 || adds != 1)
            throw new InvalidOperationException(
                $"PrioritizedSchedulerWorkerCloseWorkPatch: Expected 1 conv.i4 and 1 Interlocked.Add, found {conversions} and {adds}."
            );

        il.RecordPatchedCode(patchedMethod);
        return il;
    }
}

[HarmonyPatch]
[HarmonyPatchCategory("Finish")]
// ReSharper disable once UnusedType.Global
static class PrioritizedSchedulerWorkerArrayReadAndClearWorklogPatch
{
    // ReSharper disable once UnusedMember.Local
    static MethodBase TargetMethod() =>
        AccessTools.Method(
            AccessTools.Inner(typeof(PrioritizedScheduler), "WorkerArray"),
            "ReadAndClearWorklog"
        );

    // ReSharper disable once UnusedMember.Local
    static IEnumerable<CodeInstruction> Transpiler(
        IEnumerable<CodeInstruction> instructions,
        MethodBase patchedMethod
    ) =>
        SchedulerWorkSaturation.SaturateWorklogSum(
            instructions,
            patchedMethod,
            nameof(PrioritizedSchedulerWorkerArrayReadAndClearWorklogPatch)
        );
}

[HarmonyPatch(typeof(PrioritizedScheduler), nameof(PrioritizedScheduler.ReadAndClearExecutionTime))]
[HarmonyPatchCategory("Finish")]
// ReSharper disable once UnusedType.Global
static class PrioritizedSchedulerReadAndClearExecutionTimePatch
{
    // ReSharper disable once UnusedMember.Local
    static IEnumerable<CodeInstruction> Transpiler(
        IEnumerable<CodeInstruction> instructions,
        MethodBase patchedMethod
    ) =>
        SchedulerWorkSaturation.SaturateWorklogSum(
            instructions,
            patchedMethod,
            nameof(PrioritizedSchedulerReadAndClearExecutionTimePatch)
        );
}
