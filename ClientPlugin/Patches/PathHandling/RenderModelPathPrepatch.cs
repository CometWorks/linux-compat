using System;
using System.Linq;
using ClientPlugin.Tools;
using Mono.Cecil;
using Mono.Cecil.Cil;
using VRage.FileSystem;

namespace ClientPlugin.Patches.PathHandling;

/// <summary>
/// Gives every model path in the renderer one spelling, so that loaded models reach the objects
/// waiting for them.
/// <para>
/// <c>MyModelFactory</c> dedups models by <c>MyMwmUtils.GetFullMwmFilepath</c>, which on Linux has
/// to resolve separators and casing against the disk, but the dummy-to-real swap after an async
/// load matches instances by the exact string the load was started with. Two spellings of one
/// file then share a factory entry while only instances of the first spelling get the real model;
/// the rest keep the invisible loading dummy forever. Mapping every ingress path to the factory's
/// own key makes both strings equal.
/// </para>
/// <para>
/// Seen with the vicinity preload from a Windows server: it sends the models of fat blocks near
/// the player as "Models\Cubes\...", while mod definitions that reuse a vanilla model hold the
/// normalized "Models/Cubes/..." on this client. Mods that build a model path from their own
/// folder hand over "C:\...".
/// </para>
/// <para>
/// These were Harmony prefixes. With Pulsar 2.4.3 (Harmony 2.4.2) they were bypassed for moments
/// in about half of the loads of one world: the original <c>GetFullMwmFilepath</c> returned
/// lowercased paths, <c>Init</c> stored raw ones, and up to 1,320 objects stayed invisible. Not
/// seen with Pulsar 2.5.1 (Harmony 3), but code in the method bodies can't be bypassed at all.
/// </para>
/// </summary>
public static class RenderModelPathPrepatch
{
    // Called from the prepatched methods. This class must not reference VRage.Render11 types:
    // it runs before that assembly is loaded.
    public static string Canonicalize(string path) =>
        string.IsNullOrEmpty(path) ? path : GetFullMwmFilepath(path);

    // Preserves the casing on disk, where the game's own method lowercases the path.
    public static string GetFullMwmFilepath(string mwmFilepath)
    {
        if (!mwmFilepath.EndsWith(".mwm"))
            mwmFilepath += ".mwm";
        return PathHelpers.ResolveContentFilePath(mwmFilepath, MyFileSystem.ContentPath);
    }

    public static void Prepatch(AssemblyDefinition asmDef)
    {
        var module = asmDef.MainModule;
        var canonicalize = module.ImportReference(
            typeof(RenderModelPathPrepatch).GetMethod(nameof(Canonicalize))
        );
        var getFullMwmFilepath = module.ImportReference(
            typeof(RenderModelPathPrepatch).GetMethod(nameof(GetFullMwmFilepath))
        );

        const string stage2 = "VRage.Render11.GeometryStage2.";
        ReplaceBody(module, stage2 + "Model.MyMwmUtils", "GetFullMwmFilepath", getFullMwmFilepath);

        // MyModelFactory stores this path as the one to match after the load.
        PatchArgument(
            module,
            stage2 + "Model.MyModelFactory",
            "GetOrCreateModels",
            "filepath",
            canonicalize
        );

        // These two store the path that is matched against it.
        PatchArgument(
            module,
            stage2 + "Instancing.MyInstanceComponent",
            "Init",
            "modelFilepath",
            canonicalize
        );
        PatchArgument(
            module,
            stage2 + "StaticGroup.MyStaticGroupComponent",
            "Init",
            "modelFilepath",
            canonicalize
        );
    }

    private static void ReplaceBody(
        ModuleDefinition module,
        string typeName,
        string methodName,
        MethodReference replacement
    )
    {
        var method = Find(module, typeName, methodName, "mwmFilepath", out _);
        if (method == null)
            return;

        var body = method.Body;
        body.Instructions.RecordOriginalCode(method);
        body.Instructions.Clear();
        body.ExceptionHandlers.Clear();
        body.Variables.Clear();
        var il = body.GetILProcessor();
        il.Append(il.Create(OpCodes.Ldarg_0));
        il.Append(il.Create(OpCodes.Call, replacement));
        il.Append(il.Create(OpCodes.Ret));
        body.Instructions.RecordPatchedCode(method);
        Log($"patched {method.DeclaringType.Name}.{method.Name}");
    }

    private static void PatchArgument(
        ModuleDefinition module,
        string typeName,
        string methodName,
        string parameterName,
        MethodReference canonicalize
    )
    {
        var method = Find(module, typeName, methodName, parameterName, out var parameter);
        if (method == null)
            return;

        var body = method.Body;
        body.Instructions.RecordOriginalCode(method);
        var il = body.GetILProcessor();
        var first = body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Ldarg, parameter));
        il.InsertBefore(first, il.Create(OpCodes.Call, canonicalize));
        il.InsertBefore(first, il.Create(OpCodes.Starg, parameter));
        body.Instructions.RecordPatchedCode(method);
        Log($"patched {method.DeclaringType.Name}.{method.Name}");
    }

    private static MethodDefinition Find(
        ModuleDefinition module,
        string typeName,
        string methodName,
        string parameterName,
        out ParameterDefinition parameter
    )
    {
        parameter = null;
        var methods =
            module
                .GetType(typeName)
                ?.Methods.Where(m =>
                    m.Name == methodName
                    && m.HasBody
                    && m.Parameters.Any(p => IsPath(p, parameterName))
                )
                .ToList()
            ?? [];
        if (methods.Count != 1)
        {
            Log(
                $"expected one {typeName}.{methodName} with a {parameterName}, found {methods.Count}. "
                    + "Some blocks may stay invisible."
            );
            return null;
        }

        parameter = methods[0].Parameters.Single(p => IsPath(p, parameterName));
        return methods[0];
    }

    private static bool IsPath(ParameterDefinition parameter, string name) =>
        parameter.Name == name && parameter.ParameterType.FullName == "System.String";

    private static void Log(string message) =>
        Console.WriteLine($"[LinuxCompat] RenderModelPathPrepatch: {message}");
}
