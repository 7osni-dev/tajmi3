using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Tajmi3Widgets
{
    // where the تجميع desktop app leaves the numbers for this widget
    static class DataFile
    {
        public static string Path => System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".tajmi3", "widget.json");

        public static JsonNode? Read(string? path = null)
        {
            for (int i = 0; i < 3; i++)
            {
                try
                {
                    using var fs = new FileStream(path ?? Path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
                    return JsonNode.Parse(fs);
                }
                catch (FileNotFoundException) { return null; }
                catch (DirectoryNotFoundException) { return null; }
                catch { Thread.Sleep(150); }
            }
            return null;
        }
    }

    static class Cards
    {
        static string Fmt(double n) => n.ToString("#,0.##", CultureInfo.InvariantCulture);

        // one Adaptive Card for all sizes; small is the one Windows allows on the lock screen
        public const string Template = """
{
  "type": "AdaptiveCard",
  "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
  "version": "1.5",
  "rtl": true,
  "backgroundImage": { "url": "${bg}", "fillMode": "Repeat" },
  "body": [
    {
      "type": "Container",
      "$when": "${empty}",
      "items": [
        { "type": "TextBlock", "text": "تجميع", "weight": "Bolder", "size": "Medium" },
        { "type": "TextBlock", "text": "${emptyText}", "wrap": true, "isSubtle": true, "spacing": "Small" }
      ]
    },
    {
      "type": "Container",
      "$when": "${!empty && $host.widgetSize == \"small\"}",
      "items": [
        { "type": "TextBlock", "text": "${name}", "weight": "Bolder", "maxLines": 1 },
        { "type": "TextBlock", "text": "${pct}%", "size": "ExtraLarge", "weight": "Bolder", "color": "Accent", "spacing": "None" },
        { "type": "TextBlock", "text": "${remText}", "isSubtle": true, "spacing": "None", "maxLines": 2, "wrap": true }
      ]
    },
    {
      "type": "Container",
      "$when": "${!empty && $host.widgetSize != \"small\"}",
      "items": [
        {
          "type": "ColumnSet",
          "columns": [
            { "type": "Column", "width": "stretch", "verticalContentAlignment": "Center",
              "items": [ { "type": "TextBlock", "text": "${name}", "weight": "Bolder", "size": "Large", "maxLines": 1 } ] },
            { "type": "Column", "width": "auto", "verticalContentAlignment": "Center",
              "items": [ { "type": "TextBlock", "text": "${pct}%", "size": "ExtraLarge", "weight": "Bolder", "color": "Accent" } ] }
          ]
        },
        {
          "type": "ColumnSet", "spacing": "Small", "minHeight": "10px",
          "columns": [
            { "type": "Column", "width": "${barDone}", "style": "accent", "minHeight": "10px", "items": [] },
            { "type": "Column", "width": "${barLeft}", "style": "emphasis", "minHeight": "10px", "spacing": "None", "items": [] }
          ]
        },
        { "type": "TextBlock", "text": "${savedText}", "isSubtle": true, "spacing": "Small", "wrap": true },
        { "type": "TextBlock", "text": "${remText}", "weight": "Bolder", "spacing": "None", "wrap": true }
      ]
    },
    {
      "type": "Container",
      "$when": "${!empty && $host.widgetSize == \"large\" && count(others) > 0}",
      "separator": true,
      "spacing": "Medium",
      "items": [
        {
          "type": "ColumnSet",
          "$data": "${others}",
          "columns": [
            { "type": "Column", "width": "stretch",
              "items": [ { "type": "TextBlock", "text": "${name}", "maxLines": 1 },
                         { "type": "TextBlock", "text": "${remText}", "isSubtle": true, "spacing": "None", "size": "Small" } ] },
            { "type": "Column", "width": "auto", "verticalContentAlignment": "Center",
              "items": [ { "type": "TextBlock", "text": "${pct}%", "weight": "Bolder", "color": "Accent" } ] }
          ]
        }
      ]
    }
  ]
}
""";

        static JsonObject Page(JsonNode? p, string cur)
        {
            double saved = Math.Max(0, (double?)p?["saved"] ?? 0), target = (double?)p?["target"] ?? 0;
            int pct = target > 0 ? (int)Math.Min(100, Math.Floor(saved / target * 100)) : 0;
            double rem = Math.Max(0, target - saved);
            string remText = target <= 0 ? $"وفّرت {Fmt(saved)} {cur}" : rem > 0 ? $"المتبقي {Fmt(rem)} {cur}" : "وصلت للهدف 🎉";
            return new JsonObject
            {
                ["name"] = (string?)p?["name"] ?? "",
                ["pct"] = pct,
                ["remText"] = remText,
                ["savedText"] = target > 0 ? $"وفّرت {Fmt(saved)} من {Fmt(target)} {cur}" : $"وفّرت {Fmt(saved)} {cur}",
                ["barDone"] = Math.Max(1, pct).ToString(CultureInfo.InvariantCulture),
                ["barLeft"] = Math.Max(1, 100 - pct).ToString(CultureInfo.InvariantCulture)
            };
        }

        // a tiny see-through PNG in the page colour, used as the card background (Adaptive Cards have no custom colours)
        public static string Tint(string? hex, double alpha)
        {
            byte r = 0xf5, g = 0xa3, b = 0x00;
            try
            {
                var h = (hex ?? "").Trim().TrimStart('#');
                if (h.Length == 6) { r = Convert.ToByte(h[..2], 16); g = Convert.ToByte(h.Substring(2, 2), 16); b = Convert.ToByte(h.Substring(4, 2), 16); }
            }
            catch { }
            const int n = 4;
            var raw = new byte[n * (1 + n * 4)];
            for (int y = 0; y < n; y++)
            {
                int o = y * (1 + n * 4); raw[o] = 0;
                for (int x = 0; x < n; x++) { int p = o + 1 + x * 4; raw[p] = r; raw[p + 1] = g; raw[p + 2] = b; raw[p + 3] = (byte)Math.Round(alpha * 255); }
            }
            using var ms = new MemoryStream();
            ms.Write(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 });
            void Chunk(string type, byte[] data)
            {
                var t = System.Text.Encoding.ASCII.GetBytes(type);
                var len = BitConverter.GetBytes(data.Length); if (BitConverter.IsLittleEndian) Array.Reverse(len);
                ms.Write(len); ms.Write(t); ms.Write(data);
                var crc = BitConverter.GetBytes(Crc(t.Concat(data).ToArray())); if (BitConverter.IsLittleEndian) Array.Reverse(crc);
                ms.Write(crc);
            }
            var ihdr = new byte[13];
            ihdr[3] = n; ihdr[7] = n; ihdr[8] = 8; ihdr[9] = 6;
            Chunk("IHDR", ihdr);
            using (var z = new MemoryStream())
            {
                using (var zs = new System.IO.Compression.ZLibStream(z, System.IO.Compression.CompressionLevel.Optimal, true)) zs.Write(raw);
                Chunk("IDAT", z.ToArray());
            }
            Chunk("IEND", Array.Empty<byte>());
            return "data:image/png;base64," + Convert.ToBase64String(ms.ToArray());
        }

        static uint Crc(byte[] d)
        {
            uint c = 0xffffffff;
            foreach (var x in d) { c ^= x; for (int k = 0; k < 8; k++) c = (c & 1) != 0 ? 0xedb88320 ^ (c >> 1) : c >> 1; }
            return c ^ 0xffffffff;
        }

        public static string Data(JsonNode? s)
        {
            string cur = (string?)s?["cur"] ?? "₪";
            var pages = s?["pages"] as JsonArray;
            if (s == null || pages == null || pages.Count == 0)
            {
                return new JsonObject
                {
                    ["empty"] = true,
                    ["emptyText"] = s == null ? "افتح تطبيق تجميع على الكمبيوتر مرة وحدة عشان تطلع أرقامك هون" : "سوّي أول صفحة بتطبيق تجميع",
                    ["others"] = new JsonArray(),
                    ["bg"] = Tint("#f5a300", 0.18)
                }.ToJsonString();
            }
            var pid = s["pid"]?.ToString();
            var main = pages.FirstOrDefault(p => p?["id"]?.ToString() == pid) ?? pages[0];
            var o = Page(main, cur);
            o["empty"] = false;
            o["emptyText"] = "";
            var others = new JsonArray();
            foreach (var p in pages) if (p != main && others.Count < 4) others.Add(Page(p, cur));
            o["others"] = others;
            // follow the page colour like the app does
            o["bg"] = Tint((string?)main?["acc"] ?? "#f5a300", 0.26);
            return o.ToJsonString();
        }

        public static string SelfTest(string path)
        {
            var d = DataFile.Read(path);
            JsonNode.Parse(Template);   // template must be valid JSON
            var png = Convert.FromBase64String(Tint("#3b82f6", .3).Split(',')[1]);
            if (png.Length < 40 || png[1] != 80) throw new Exception("bad png");
            return "data: " + Data(d) + "\nempty: " + Data(null) + "\ntemplate: ok " + Template.Length + " chars";
        }
    }
}
