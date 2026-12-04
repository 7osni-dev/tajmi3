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
                    ["others"] = new JsonArray()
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
            return o.ToJsonString();
        }

        public static string SelfTest(string path)
        {
            var d = DataFile.Read(path);
            JsonNode.Parse(Template);   // template must be valid JSON
            return "data: " + Data(d) + "\nempty: " + Data(null) + "\ntemplate: ok " + Template.Length + " chars";
        }
    }
}
