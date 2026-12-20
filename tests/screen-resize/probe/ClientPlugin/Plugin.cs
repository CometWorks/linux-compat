// SE-2909 test probe. Each game-thread update looks for <appdata>/resize-probe-request:
// "open" opens the Message of the Day, Direct Connect and server password dialogs, "<W>x<H>"
// switches the backbuffer to that size with MySandboxGame.SwitchSettings, the call
// BackbufferResizeRequest makes when the window changes size. The probe logs each size
// MySandboxGame.UpdateScreenSize applies, so the test knows when the game recreated its screens.

using System;
using System.IO;
using System.Text;
using HarmonyLib;
using Sandbox;
using Sandbox.Engine.Platform.VideoMode;
using Sandbox.Game.Screens;
using Sandbox.Graphics.GUI;
using VRage.FileSystem;
using VRage.Plugins;
using VRage.Utils;

namespace ScreenResizeProbe;

public class Plugin : IPlugin
{
    public void Init(object gameInstance)
    {
        new Harmony("se2909-screen-resize-probe").Patch(
            AccessTools.Method(typeof(MySandboxGame), nameof(MySandboxGame.UpdateScreenSize)),
            postfix: new HarmonyMethod(typeof(Plugin), nameof(AfterUpdateScreenSize))
        );
    }

    static void AfterUpdateScreenSize(int width, int height) =>
        MyLog.Default.WriteLine($"ScreenResizeProbe: screen size {width}x{height}");

    public void Dispose() { }

    public void Update()
    {
        string folder = MyFileSystem.UserDataPath;
        if (folder == null)
            return;
        string request = Path.Combine(folder, "resize-probe-request");
        if (!File.Exists(request))
            return;
        string command = File.ReadAllText(request).Trim();
        File.Delete(request);
        if (command == "open")
        {
            MyGuiSandbox.AddScreen(new MyGuiScreenServerConnect());
            MyGuiSandbox.AddScreen(new MyGuiScreenServerPassword(_ => { }));
            // internal in SpaceEngineers.Game
            var motd = AccessTools.TypeByName("SpaceEngineers.Game.GUI.MyGuiScreenMotD");
            MyGuiSandbox.AddScreen(
                (MyGuiScreenBase)
                    Activator.CreateInstance(
                        motd,
                        new StringBuilder(
                            "Welcome to the resize test!\n\nLine two of the message.\n\n"
                                + "Line three, a bit longer than the others."
                        )
                    )
            );
            MyLog.Default.WriteLine("ScreenResizeProbe: opened the dialogs");
            return;
        }
        var size = command.Split('x');
        var settings = MyVideoSettingsManager.CurrentDeviceSettings;
        settings.BackBufferWidth = int.Parse(size[0]);
        settings.BackBufferHeight = int.Parse(size[1]);
        MyLog.Default.WriteLine($"ScreenResizeProbe: switching the backbuffer to {command}");
        MySandboxGame.Static.SwitchSettings(settings);
    }
}
