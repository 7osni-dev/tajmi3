using Microsoft.Windows.Widgets.Providers;

namespace Tajmi3Widgets
{
    internal class WidgetInfo
    {
        public string Id = "";
        public string Definition = "";
        public bool Active;
    }

    // ويندوز بينادي هالكلاس: لما تنزاد ويدجت، تنحذف، تنفتح اللوحة أو شاشة القفل
    [System.Runtime.InteropServices.ComVisible(true)]
    [System.Runtime.InteropServices.Guid(ClsId)]
    internal class WidgetProvider : IWidgetProvider
    {
        public const string ClsId = "553790ca-ad56-45d4-935e-8cce8505da29";

        static readonly Dictionary<string, WidgetInfo> Running = new();
        static readonly object Gate = new();
        public static readonly ManualResetEvent EmptyWidgetListEvent = new(false);
        static FileSystemWatcher? watcher;
        static Timer? debounce;

        public WidgetProvider()
        {
            try
            {
                foreach (var info in WidgetManager.GetDefault().GetWidgetInfos())
                {
                    var ctx = info.WidgetContext;
                    lock (Gate) Running[ctx.Id] = new WidgetInfo { Id = ctx.Id, Definition = ctx.DefinitionId, Active = ctx.IsActive };
                }
            }
            catch { }
            StartWatching();
        }

        // the تجميع app writes the numbers to %USERPROFILE%\.tajmi3\widget.json; refresh when it changes
        static void StartWatching()
        {
            if (watcher != null) return;
            try
            {
                Directory.CreateDirectory(System.IO.Path.GetDirectoryName(DataFile.Path)!);
                watcher = new FileSystemWatcher(System.IO.Path.GetDirectoryName(DataFile.Path)!, "widget.json")
                {
                    NotifyFilter = NotifyFilters.LastWrite | NotifyFilters.Size | NotifyFilters.FileName,
                    EnableRaisingEvents = true
                };
                FileSystemEventHandler h = (s, e) => debounce?.Change(500, Timeout.Infinite);
                watcher.Changed += h; watcher.Created += h;
                watcher.Renamed += (s, e) => debounce?.Change(500, Timeout.Infinite);
                debounce = new Timer(_ => UpdateAll(), null, Timeout.Infinite, Timeout.Infinite);
            }
            catch { }
        }

        static void UpdateAll()
        {
            List<string> ids;
            lock (Gate) ids = Running.Keys.ToList();
            foreach (var id in ids) Update(id);
        }

        static void Update(string id)
        {
            try
            {
                var data = DataFile.Read();
                var opts = new WidgetUpdateRequestOptions(id)
                {
                    Template = Cards.Template,
                    Data = Cards.Data(data)
                };
                WidgetManager.GetDefault().UpdateWidget(opts);
            }
            catch { }
        }

        public void CreateWidget(WidgetContext ctx)
        {
            lock (Gate) Running[ctx.Id] = new WidgetInfo { Id = ctx.Id, Definition = ctx.DefinitionId, Active = true };
            EmptyWidgetListEvent.Reset();
            Update(ctx.Id);
        }

        public void DeleteWidget(string widgetId, string customState)
        {
            bool empty;
            lock (Gate) { Running.Remove(widgetId); empty = Running.Count == 0; }
            if (empty) EmptyWidgetListEvent.Set();
        }

        public void OnActionInvoked(WidgetActionInvokedArgs args)
        {
            if (args.Verb == "refresh") Update(args.WidgetContext.Id);
        }

        public void OnWidgetContextChanged(WidgetContextChangedArgs args) => Update(args.WidgetContext.Id);

        public void Activate(WidgetContext ctx)
        {
            lock (Gate)
            {
                if (!Running.TryGetValue(ctx.Id, out var w)) Running[ctx.Id] = w = new WidgetInfo { Id = ctx.Id, Definition = ctx.DefinitionId };
                w.Active = true;
            }
            Update(ctx.Id);
        }

        public void Deactivate(string widgetId)
        {
            lock (Gate) if (Running.TryGetValue(widgetId, out var w)) w.Active = false;
        }
    }
}
