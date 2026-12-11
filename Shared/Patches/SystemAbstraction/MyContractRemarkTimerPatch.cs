using System.Diagnostics;
using HarmonyLib;
using Sandbox.Game.Contracts;
using VRage.Game.ObjectBuilders.Components.Contracts;

namespace ClientPlugin.Patches.SystemAbstraction;

// Hunt and PvE bounty contracts save TimerNextRemark, the gameplay time of the next target GPS
// update, as raw MyTimeSpan ticks, which are Stopwatch ticks. A Linux save holds 1 GHz ticks, so
// the same world loaded on Windows reads the time as 100 times later, and the target GPS is not
// refreshed again for the rest of the contract. That happens with every world exported from a
// Linux server and played on Windows. The postfixes write the timer in 10 MHz Windows ticks.
// Loading needs no change: a Windows value read on Linux is 100 times earlier, so the GPS
// updates at once and then keeps its normal period.
static class ContractRemarkTimer
{
    internal static long ToWindowsTicks(long ticks) =>
        (long)(ticks * (10_000_000.0 / Stopwatch.Frequency));
}

[HarmonyPatch(typeof(MyContractHunt), nameof(MyContractHunt.GetObjectBuilder))]
[HarmonyPatchCategory("Finish")]
// ReSharper disable once UnusedType.Global
static class MyContractHuntGetObjectBuilderPatch
{
    // ReSharper disable once UnusedMember.Local
    static void Postfix(MyObjectBuilder_Contract __result)
    {
        if (__result is MyObjectBuilder_ContractHunt hunt)
            hunt.TimerNextRemark = ContractRemarkTimer.ToWindowsTicks(hunt.TimerNextRemark);
    }
}

[HarmonyPatch(typeof(MyContractPvEBounty), nameof(MyContractPvEBounty.GetObjectBuilder))]
[HarmonyPatchCategory("Finish")]
// ReSharper disable once UnusedType.Global
static class MyContractPvEBountyGetObjectBuilderPatch
{
    // ReSharper disable once UnusedMember.Local
    static void Postfix(MyObjectBuilder_Contract __result)
    {
        if (__result is MyObjectBuilder_PvEBountyContract bounty)
            bounty.TimerNextRemark = ContractRemarkTimer.ToWindowsTicks(bounty.TimerNextRemark);
    }
}
