// Replace WinForms/OLE clipboard access with SDL. Native calls stay on the SDL
// thread; SdlClipboard waits for it when called from another thread.
// MyClipboardHelper is patched too: plugins call it directly, and on Linux it
// would start an STA thread and load WinForms.

using ClientPlugin.Compatibility;
using HarmonyLib;

namespace ClientPlugin.Patches.SystemAbstraction;

[HarmonyPatch("VRage.Platform.Windows.Sys.MyWindowsSystem", "Clipboard", MethodType.Getter)]
[HarmonyPatchCategory("Finish")]
static class MyWindowsSystemClipboardGetterPatch
{
    static bool Prefix(ref string __result)
    {
        __result = SdlClipboard.GetText();
        return false;
    }
}

[HarmonyPatch("VRage.Platform.Windows.Sys.MyWindowsSystem", "Clipboard", MethodType.Setter)]
[HarmonyPatchCategory("Finish")]
static class MyWindowsSystemClipboardSetterPatch
{
    static bool Prefix(string value)
    {
        SdlClipboard.SetText(value);
        return false;
    }
}

[HarmonyPatch("VRage.Platform.Windows.Forms.MyClipboardHelper", "GetClipboardText")]
[HarmonyPatchCategory("Finish")]
static class MyClipboardHelperGetClipboardTextPatch
{
    static bool Prefix(ref string __result)
    {
        __result = SdlClipboard.GetText();
        return false;
    }
}

[HarmonyPatch("VRage.Platform.Windows.Forms.MyClipboardHelper", "SetClipboard")]
[HarmonyPatchCategory("Finish")]
static class MyClipboardHelperSetClipboardPatch
{
    static bool Prefix(string text)
    {
        SdlClipboard.SetText(text);
        return false;
    }
}
