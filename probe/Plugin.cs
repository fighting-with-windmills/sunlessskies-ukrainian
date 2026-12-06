using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using BepInEx;
using HarmonyLib;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace SunlessSkies.Probe
{
    [BepInPlugin(PluginGuid, PluginName, PluginVersion)]
    public sealed class ProbePlugin : BaseUnityPlugin
    {
        public const string PluginGuid = "ua.sunlessskies.probe";
        public const string PluginName = "Sunless Skies Probe";
        public const string PluginVersion = "0.1.0";

        internal static ProbeLog Log;

        private void Awake()
        {
            Log = new ProbeLog();
            var harmony = new Harmony(PluginGuid);
            Patch(harmony, typeof(TmpTextPatch), "TMP set_text");
            Patch(harmony, typeof(TmpSetTextPatch), "TMP SetText");
            Patch(harmony, typeof(UguiTextPatch), "UGUI set_text");
            Logger.LogInfo("probe log: " + Log.LogPath);
            Logger.LogInfo("probe build: " + Log.BuildId);
        }

        private void Patch(Harmony harmony, Type type, string label)
        {
            try
            {
                harmony.PatchAll(type);
                Logger.LogInfo("patched " + label);
            }
            catch (Exception ex)
            {
                Logger.LogWarning("could not patch " + label + ": " + ex.Message);
            }
        }

        private void OnApplicationQuit()
        {
            if (Log != null)
            {
                Log.Dispose();
            }
        }
    }

    [HarmonyPatch(typeof(TMP_Text), "set_text")]
    internal static class TmpTextPatch
    {
        [HarmonyPostfix]
        private static void Postfix(TMP_Text __instance, string value)
        {
            var log = ProbePlugin.Log;
            if (log != null)
            {
                log.Record(__instance, value);
            }
        }
    }

    [HarmonyPatch(typeof(TMP_Text), "SetText", new[] { typeof(string) })]
    internal static class TmpSetTextPatch
    {
        [HarmonyPostfix]
        private static void Postfix(TMP_Text __instance)
        {
            var log = ProbePlugin.Log;
            if (log != null && __instance != null)
            {
                log.Record(__instance, __instance.text);
            }
        }
    }

    [HarmonyPatch(typeof(Text), "set_text")]
    internal static class UguiTextPatch
    {
        [HarmonyPostfix]
        private static void Postfix(Text __instance, string value)
        {
            var log = ProbePlugin.Log;
            if (log != null)
            {
                log.Record(__instance, value);
            }
        }
    }

    internal sealed class ProbeLog : IDisposable
    {
        private readonly object _lock = new object();
        private readonly HashSet<string> _seen = new HashSet<string>();
        private readonly SHA256 _sha = SHA256.Create();
        private readonly StreamWriter _writer;

        public string BuildId { get; private set; }
        public string LogPath { get; private set; }

        public ProbeLog()
        {
            BuildId = ComputeBuild();
            var root = Path.Combine(
                AppDomain.CurrentDomain.BaseDirectory,
                "BepInEx",
                "probe"
            );
            Directory.CreateDirectory(root);
            var stamp = DateTime.UtcNow.ToString("yyyyMMdd-HHmmss");
            LogPath = Path.Combine(
                root,
                "session-" + stamp + "-" + Sanitize(BuildId) + ".jsonl"
            );
            _writer = new StreamWriter(LogPath, false, new UTF8Encoding(false));
            _writer.AutoFlush = true;
            WriteMeta(root, stamp);
        }

        public void Record(Component instance, string text)
        {
            try
            {
                if (string.IsNullOrEmpty(text) || text.Length < 2)
                {
                    return;
                }
                if (text.IndexOf("[qvd:", StringComparison.Ordinal) >= 0)
                {
                    return;
                }
                if (!LooksTranslatable(text))
                {
                    return;
                }

                var scene = "";
                var path = "";
                if (instance != null && instance.gameObject != null)
                {
                    scene = instance.gameObject.scene.name;
                    path = Hierarchy(instance.transform);
                }

                var digest = Hash(text);
                var key = digest + "\n" + scene;
                lock (_lock)
                {
                    if (!_seen.Add(key))
                    {
                        return;
                    }
                    var line =
                        "{\"ts\":" + Quote(DateTime.UtcNow.ToString("o")) +
                        ",\"build\":" + Quote(BuildId) +
                        ",\"source\":\"probe\"" +
                        ",\"scene\":" + Quote(scene) +
                        ",\"path\":" + Quote(path) +
                        ",\"text\":" + Quote(text) +
                        ",\"hash\":" + Quote(digest) +
                        "}";
                    _writer.WriteLine(line);
                }
            }
            catch (Exception)
            {
                // A probe must never break the game.
            }
        }

        public void Dispose()
        {
            lock (_lock)
            {
                try
                {
                    _writer.Flush();
                    _writer.Dispose();
                }
                catch (Exception)
                {
                }
                try
                {
                    _sha.Dispose();
                }
                catch (Exception)
                {
                }
            }
        }

        private void WriteMeta(string root, string stamp)
        {
            try
            {
                var metaPath = Path.Combine(root, "session-" + stamp + ".meta.json");
                var meta =
                    "{\"build\":" + Quote(BuildId) +
                    ",\"game\":" + Quote(Application.version) +
                    ",\"unity\":" + Quote(Application.unityVersion) +
                    ",\"started\":" + Quote(DateTime.UtcNow.ToString("o")) +
                    ",\"plugin\":" + Quote(ProbePlugin.PluginVersion) +
                    "}";
                File.WriteAllText(metaPath, meta + "\n", new UTF8Encoding(false));
            }
            catch (Exception)
            {
            }
        }

        private static bool LooksTranslatable(string text)
        {
            var latin = 0;
            var cyrillic = 0;
            for (var i = 0; i < text.Length; i++)
            {
                var c = text[i];
                if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'))
                {
                    latin++;
                }
                else if (c >= '\u0400' && c <= '\u04FF')
                {
                    cyrillic++;
                }
            }
            return latin > 0 && cyrillic <= latin;
        }

        private string Hash(string text)
        {
            lock (_lock)
            {
                var bytes = _sha.ComputeHash(Encoding.UTF8.GetBytes(text));
                var builder = new StringBuilder(bytes.Length * 2);
                for (var i = 0; i < bytes.Length; i++)
                {
                    builder.Append(bytes[i].ToString("x2"));
                }
                return builder.ToString();
            }
        }

        private static string Hierarchy(Transform transform)
        {
            if (transform == null)
            {
                return "";
            }
            var parts = new List<string>();
            var current = transform;
            while (current != null)
            {
                parts.Add(current.name);
                current = current.parent;
            }
            parts.Reverse();
            return string.Join("/", parts.ToArray());
        }

        private static string ComputeBuild()
        {
            var game = Application.version;
            var unity = Application.unityVersion;
            var dll = "unknown";
            try
            {
                var path = Path.Combine(
                    Application.dataPath,
                    "Managed",
                    "Assembly-CSharp.dll"
                );
                using (var sha = SHA256.Create())
                using (var stream = File.OpenRead(path))
                {
                    var bytes = sha.ComputeHash(stream);
                    var builder = new StringBuilder(bytes.Length * 2);
                    for (var i = 0; i < bytes.Length; i++)
                    {
                        builder.Append(bytes[i].ToString("x2"));
                    }
                    dll = builder.ToString(0, 12);
                }
            }
            catch (Exception)
            {
            }
            return game + "+" + unity + "+" + dll;
        }

        private static string Sanitize(string value)
        {
            var builder = new StringBuilder(value.Length);
            for (var i = 0; i < value.Length && builder.Length < 32; i++)
            {
                var c = value[i];
                if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                    (c >= '0' && c <= '9'))
                {
                    builder.Append(c);
                }
                else
                {
                    builder.Append('-');
                }
            }
            return builder.Length == 0 ? "build" : builder.ToString();
        }

        private static string Quote(string value)
        {
            if (value == null)
            {
                return "null";
            }
            var builder = new StringBuilder(value.Length + 16);
            builder.Append('"');
            for (var i = 0; i < value.Length; i++)
            {
                var c = value[i];
                switch (c)
                {
                    case '\\':
                        builder.Append("\\\\");
                        break;
                    case '"':
                        builder.Append("\\\"");
                        break;
                    case '\n':
                        builder.Append("\\n");
                        break;
                    case '\r':
                        builder.Append("\\r");
                        break;
                    case '\t':
                        builder.Append("\\t");
                        break;
                    default:
                        if (c < ' ')
                        {
                            builder.Append("\\u");
                            builder.Append(((int)c).ToString("x4"));
                        }
                        else
                        {
                            builder.Append(c);
                        }
                        break;
                }
            }
            builder.Append('"');
            return builder.ToString();
        }
    }
}
