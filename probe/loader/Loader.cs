using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using HarmonyLib;
using UnityEngine;

namespace SunlessSkies.Probe
{
    /// <summary>
    /// Doorstop entrypoint. Loads standalone Harmony, waits for TMP/UGUI to
    /// appear, and logs English strings. BepInEx is not used, because this
    /// build of the game ships a stripped mscorlib that breaks its preloader.
    /// </summary>
    public static class Bootstrap
    {
        private static readonly object Gate = new object();
        private static readonly HashSet<string> Patched = new HashSet<string>();

        internal static ProbeLog Log;
        private static object _harmony;

        public static void Start()
        {
            TryLog("loader start");
            try
            {
                Log = new ProbeLog();
                TryLog("log: " + Log.LogPath + " build: " + Log.BuildId);
            }
            catch (Exception ex)
            {
                TryLog("log init failed: " + ex);
            }

            try
            {
                _harmony = new Harmony("ua.sunlessskies.probe");
                AppDomain.CurrentDomain.AssemblyLoad += OnAssemblyLoad;
                AppDomain.CurrentDomain.ProcessExit += OnExit;
                foreach (var assembly in AppDomain.CurrentDomain.GetAssemblies())
                {
                    TryPatch(assembly);
                }
                TryLog("ready");
            }
            catch (Exception ex)
            {
                TryLog("bootstrap failed: " + ex);
            }
        }

        internal static void Record(Component instance, string text)
        {
            var log = Log;
            if (log != null)
            {
                log.Record(instance, text);
            }
        }

        internal static void RecordTextProperty(Component instance)
        {
            if (instance == null)
            {
                return;
            }
            try
            {
                var property = instance.GetType().GetProperty(
                    "text",
                    BindingFlags.Public | BindingFlags.Instance
                );
                if (property != null)
                {
                    Record(instance, property.GetValue(instance, null) as string);
                }
            }
            catch (Exception)
            {
            }
        }

        private static void OnAssemblyLoad(object sender, AssemblyLoadEventArgs args)
        {
            TryPatch(args.LoadedAssembly);
        }

        private static void OnExit(object sender, EventArgs args)
        {
            var log = Log;
            if (log != null)
            {
                log.Dispose();
            }
        }

        private static void TryPatch(Assembly assembly)
        {
            if (assembly == null || _harmony == null)
            {
                return;
            }
            try
            {
                var name = assembly.GetName().Name;
                if (name == "Unity.TextMeshPro")
                {
                    PatchTmp(assembly);
                }
                else if (name == "UnityEngine.UI")
                {
                    PatchUgui(assembly);
                }
            }
            catch (Exception ex)
            {
                TryLog("patch failed for " + assembly.GetName().Name + ": " + ex);
            }
        }

        private static void PatchTmp(Assembly assembly)
        {
            var type = assembly.GetType("TMPro.TMP_Text");
            if (type == null)
            {
                return;
            }
            var property = type.GetProperty(
                "text",
                BindingFlags.Public | BindingFlags.Instance
            );
            var setter = property != null ? property.GetSetMethod(true) : null;
            if (setter != null)
            {
                Patch(setter, "TmpSetText");
            }
            var setText = type.GetMethod(
                "SetText",
                BindingFlags.Public | BindingFlags.Instance,
                null,
                new[] { typeof(string) },
                null
            );
            if (setText != null)
            {
                Patch(setText, "TmpSetTextMethod");
            }
        }

        private static void PatchUgui(Assembly assembly)
        {
            var type = assembly.GetType("UnityEngine.UI.Text");
            if (type == null)
            {
                return;
            }
            var property = type.GetProperty(
                "text",
                BindingFlags.Public | BindingFlags.Instance
            );
            var setter = property != null ? property.GetSetMethod(true) : null;
            if (setter != null)
            {
                Patch(setter, "UguiSetText");
            }
        }

        private static void Patch(MethodInfo target, string postfixName)
        {
            if (target == null)
            {
                return;
            }
            var harmony = _harmony as Harmony;
            if (harmony == null)
            {
                return;
            }
            var key = target.DeclaringType.FullName + "::" + target.Name;
            lock (Gate)
            {
                if (Patched.Contains(key))
                {
                    return;
                }
                Patched.Add(key);
                var postfixMethod = typeof(Patches).GetMethod(
                    postfixName,
                    BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic
                );
                var postfix = new HarmonyMethod(postfixMethod);
                harmony.Patch(target, postfix: postfix);
                TryLog("patched " + key);
            }
        }

        internal static void TryLog(string message)
        {
            try
            {
                var root = Path.Combine(
                    AppDomain.CurrentDomain.BaseDirectory,
                    "probe"
                );
                Directory.CreateDirectory(root);
                File.AppendAllText(
                    Path.Combine(root, "loader.log"),
                    DateTime.UtcNow.ToString("o") + " " + message + "\n",
                    new System.Text.UTF8Encoding(false)
                );
            }
            catch (Exception)
            {
            }
        }
    }

    internal static class Patches
    {
        public static void TmpSetText(Component __instance, string value)
        {
            Bootstrap.Record(__instance, value);
        }

        public static void TmpSetTextMethod(Component __instance)
        {
            Bootstrap.RecordTextProperty(__instance);
        }

        public static void UguiSetText(Component __instance, string value)
        {
            Bootstrap.Record(__instance, value);
        }
    }
}

namespace Doorstop
{
    public static class Entrypoint
    {
        public static void Start()
        {
            // Doorstop loads us before Unity resolves managed assemblies.
            // Make sure Harmony and friends are found even if the search path
            // override is ignored by an older Doorstop build.
            AppDomain.CurrentDomain.AssemblyResolve += ResolveProbeDependency;
            SunlessSkies.Probe.Bootstrap.Start();
        }

        private static Assembly ResolveProbeDependency(object sender, ResolveEventArgs args)
        {
            try
            {
                var name = new AssemblyName(args.Name).Name;
                var path = Path.Combine(
                    AppDomain.CurrentDomain.BaseDirectory,
                    "probe",
                    "lib",
                    name + ".dll"
                );
                if (File.Exists(path))
                {
                    return Assembly.LoadFrom(path);
                }
            }
            catch (Exception)
            {
            }
            return null;
        }
    }
}
