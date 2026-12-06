using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using UnityEngine;

namespace SunlessSkies.Probe
{
    /// <summary>
    /// Append-only JSONL log of observed English render strings.
    /// </summary>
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
                "probe",
                "logs"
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
                    ",\"game\":" + Quote(SafeVersion()) +
                    ",\"unity\":" + Quote(SafeUnity()) +
                    ",\"started\":" + Quote(DateTime.UtcNow.ToString("o")) +
                    ",\"plugin\":" + Quote("0.2.0") +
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
            var game = SafeVersion();
            var unity = SafeUnity();
            var dll = "unknown";
            try
            {
                var dataPath = Application.dataPath;
                if (string.IsNullOrEmpty(dataPath))
                {
                    dataPath = Path.Combine(
                        AppDomain.CurrentDomain.BaseDirectory,
                        "Sunless Skies_Data"
                    );
                }
                var path = Path.Combine(dataPath, "Managed", "Assembly-CSharp.dll");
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

        private static string SafeVersion()
        {
            try
            {
                return Application.version ?? "";
            }
            catch (Exception)
            {
                return "";
            }
        }

        private static string SafeUnity()
        {
            try
            {
                return Application.unityVersion ?? "";
            }
            catch (Exception)
            {
                return "";
            }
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
