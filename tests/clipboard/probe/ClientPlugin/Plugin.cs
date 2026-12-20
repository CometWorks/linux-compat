// SE-2169 test probe. Each game-thread update looks for <appdata>/clip-probe-request and answers in
// clip-probe-result: "get-system" reads MyVRage.Platform.System.Clipboard (the getter the game's own
// screens use), "get-helper" calls VRage.Platform.Windows.Forms.MyClipboardHelper.GetClipboardText
// and "set-helper:<text>" calls MyClipboardHelper.SetClipboard, as plugins do.

using System;
using System.IO;
using VRage;
using VRage.FileSystem;
using VRage.Plugins;
using Helper = VRage.Platform.Windows.Forms.MyClipboardHelper;

namespace ClipboardProbe;

public class Plugin : IPlugin
{
    public void Init(object gameInstance) { }

    public void Dispose() { }

    public void Update()
    {
        string folder = MyFileSystem.UserDataPath;
        if (folder == null)
            return;
        string request = Path.Combine(folder, "clip-probe-request");
        if (!File.Exists(request))
            return;
        string command = File.ReadAllText(request);
        File.Delete(request);
        string result;
        try
        {
            if (command == "get-system")
                result = "OK:" + MyVRage.Platform.System.Clipboard;
            else if (command == "get-helper")
                result = "OK:" + Helper.GetClipboardText();
            else if (command.StartsWith("set-helper:"))
            {
                Helper.SetClipboard(command.Substring("set-helper:".Length));
                result = "OK:";
            }
            else
                result = "ERR:unknown command";
        }
        catch (Exception e)
        {
            result = "EXC:" + e.GetType().Name + ": " + e.Message;
        }
        File.WriteAllText(Path.Combine(folder, "clip-probe-result.tmp"), result);
        File.Move(
            Path.Combine(folder, "clip-probe-result.tmp"),
            Path.Combine(folder, "clip-probe-result"),
            true
        );
    }
}
