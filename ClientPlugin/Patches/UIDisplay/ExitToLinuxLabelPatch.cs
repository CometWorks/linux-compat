using System;
using System.IO;
using HarmonyLib;
using VRage;
using VRage.Utils;

namespace ClientPlugin.Patches.UIDisplay;

// The main menu's quit button and its gamepad hint say "Exit to Windows". Name the
// distribution instead, in every language whose text contains the word. The loaded
// entries are rewritten once per language load, so text lookups stay untouched.
[HarmonyPatch(typeof(MyTexts), nameof(MyTexts.LoadTexts))]
[HarmonyPatchCategory("Finish")]
static class MyTextsLoadTextsExitLabelPatch
{
    const int MaxNameLength = 24;

    static readonly MyStringId[] Ids =
    [
        MyStringId.GetOrCompute("ScreenMenuButtonExitToWindows"),
        MyStringId.GetOrCompute("MainMenuScreen_Help_Exit"),
    ];

    static string osName;

    // MyProgram.InitTexts loads the texts at the top of Main, which may come before the
    // patch is applied, so rewrite whatever is loaded already.
    static bool Prepare()
    {
        Rename();
        return true;
    }

    static void Postfix() => Rename();

    static void Rename()
    {
        var entries = MyTexts.m_package.m_entries;
        foreach (var id in Ids)
        {
            if (!entries.TryGetValue(id, out var entry))
                continue;
            var name = osName ??= ReadOsName("/etc/os-release");
            entry.Message = entry.Message?.Replace("Windows", name, StringComparison.Ordinal);
            for (var i = 0; i < entry.Variants.Length; i++)
                entry.Variants[i].Message = entry
                    .Variants[i]
                    .Message?.Replace("Windows", name, StringComparison.Ordinal);
            entries[id] = entry;
        }
        // The first load runs from Main, before the game log exists.
        if (osName != null)
            MyLog.Default?.WriteLine($"[LinuxCompat] Exit button names the OS as \"{osName}\"");
    }

    // Some PRETTY_NAMEs carry the release and edition, too long for a button.
    static string ReadOsName(string path)
    {
        string pretty = null,
            name = null;
        try
        {
            foreach (var line in File.ReadLines(path))
            {
                if (line.StartsWith("PRETTY_NAME=", StringComparison.Ordinal))
                    pretty = Unquote(line, 12);
                else if (line.StartsWith("NAME=", StringComparison.Ordinal))
                    name = Unquote(line, 5);
            }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }

        return !string.IsNullOrEmpty(pretty) && pretty.Length <= MaxNameLength ? pretty
            : !string.IsNullOrEmpty(name) ? name
            : "Linux";
    }

    static string Unquote(string line, int start) => line.Substring(start).Trim('"', '\'', ' ');
}
