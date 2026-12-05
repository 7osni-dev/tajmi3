// تشغيل مزوّد الويدجت: ويندوز بيشغّل هالبرنامج لحاله لما لوحة Widgets أو شاشة القفل بدها تعرض الويدجت
using System.Runtime.InteropServices;
using Tajmi3Widgets;

if (args.Length > 0 && args[0] == "--selftest")
{
    // CI check: build the cards from a sample data file and print them
    Console.WriteLine(Cards.SelfTest(args.Length > 1 ? args[1] : DataFile.Path));
    return 0;
}

if (args.Length == 0 || args[0] != "-RegisterProcessAsComServer")
    return 0;

WinRT.ComWrappersSupport.InitializeComWrappers();
var clsid = Guid.Parse(WidgetProvider.ClsId);
var factory = new COM.WidgetProviderFactory<WidgetProvider>();
Marshal.ThrowExceptionForHR(Native.CoRegisterClassObject(clsid, factory, 0x4 /* CLSCTX_LOCAL_SERVER */, 0x1 /* REGCLS_MULTIPLEUSE */, out uint cookie));
try
{
    WidgetProvider.EmptyWidgetListEvent.WaitOne();
}
finally
{
    Native.CoRevokeClassObject(cookie);
    GC.KeepAlive(factory);
}
return 0;

static partial class Native
{
    [DllImport("ole32.dll")]
    public static extern int CoRegisterClassObject([MarshalAs(UnmanagedType.LPStruct)] Guid rclsid,
        [MarshalAs(UnmanagedType.IUnknown)] object pUnk, uint dwClsContext, uint flags, out uint lpdwRegister);

    [DllImport("ole32.dll")]
    public static extern int CoRevokeClassObject(uint dwRegister);
}
