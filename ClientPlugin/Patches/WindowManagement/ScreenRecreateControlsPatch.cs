using System;
using System.Collections.Generic;
using System.Reflection;
using HarmonyLib;
using Sandbox.Game.Screens;
using Sandbox.Graphics.GUI;
using SpaceEngineers.Game.GUI;

namespace ClientPlugin.Patches.WindowManagement;

// Keeps a resize from stacking a second copy of a dialog's controls on top of the first.
//
// MySandboxGame.UpdateScreenSize recreates the controls of every open screen when the backbuffer
// changes size. Screens clear their old controls in MyGuiScreenBase.RecreateControls, but these
// override it without calling it, so each resize adds a new caption, text and buttons on top of
// the old ones. The old multiline text keeps its line layout from the old size, so the Message of
// the Day shows its text twice, slightly shifted (SE-2909). On Windows the window has a fixed
// size and the video options can't be opened over these dialogs, but here the window manager
// resizes the window, and BackbufferResizeRequest follows it, at any time.
//
// The prefix runs the base method first, as every other screen does. The constructor's own call
// has nothing to clear.
[HarmonyPatch]
[HarmonyPatchCategory("Finish")]
static class ScreenRecreateControlsPatch
{
    static readonly Action<MyGuiScreenBase, bool> BaseRecreateControls = AccessTools.MethodDelegate<
        Action<MyGuiScreenBase, bool>
    >(
        AccessTools.Method(typeof(MyGuiScreenBase), nameof(MyGuiScreenBase.RecreateControls)),
        virtualCall: false
    );

    static IEnumerable<MethodBase> TargetMethods()
    {
        // The Message of the Day, shown instead of the respawn screen to a player who
        // joins while their character is still in the world
        yield return AccessTools.Method(typeof(MyGuiScreenMotD), "RecreateControls");
        // Join Game > Direct Connect
        yield return AccessTools.Method(typeof(MyGuiScreenServerConnect), "RecreateControls");
        // The password prompt of a server that has one
        yield return AccessTools.Method(typeof(MyGuiScreenServerPassword), "RecreateControls");
    }

    static void Prefix(MyGuiScreenBase __instance, bool constructor)
    {
        if (!constructor)
            BaseRecreateControls(__instance, false);
    }
}
