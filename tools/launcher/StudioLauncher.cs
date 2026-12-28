// StereoCrafter Studio.exe -- starts Studio, with the Studio icon (user,
// 2026-09-28: a .bat cannot carry an icon). Does what "StereoCrafter
// Studio.bat" does, without its console flash:
//
//   * runs the venv's pythonw.exe -u -m studio.app from the folder this
//     exe sits in (the repo root), with no window of its own;
//   * writes Studio's output to studio_last_run.log, as the .bat does;
//   * shows a splash at once (user, 2026-12-04), before Python has even
//     started, and closes it the instant Studio's window has drawn its first
//     frame (Studio prints "[studio] window shown", studio/app.py) -- or when
//     Studio ends, is already running, or fails to start;
//   * stays in the background, invisible, until Studio closes -- and if Studio
//     exits with an error, offers to open that log.
//
// Built by tools\launcher\build_launcher.bat with the C# compiler that ships
// with Windows (.NET Framework 4): nothing to install. C# 5, on purpose.

using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

static class StudioLauncher
{
    const string Title = "StereoCrafter Studio";
    // studio/app.py WINDOW_SHOWN_MARKER: Studio's window has drawn its first frame
    const string WindowShown = "[studio] window shown";

    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int pid);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr OpenMutex(int access, bool inherit, string name);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);

    // studio.single_instance's mutex held: a Studio is running, and no splash should flash up
    // before it is brought forward
    static bool StudioRunning()
    {
        try
        {
            IntPtr h = OpenMutex(0x00100000, false, @"Local\StereoCrafterStudio");     // SYNCHRONIZE
            if (h == IntPtr.Zero) return false;
            CloseHandle(h);
            return true;
        }
        catch (Exception) { return false; }
    }

    [STAThread]
    static int Main(string[] args)
    {
        string root = Path.GetDirectoryName(Application.ExecutablePath);
        // --splash-art <icon id> <out.png>: the splash's backdrop alone into a picture, at 150 % (a check)
        if (args.Length > 2 && args[0] == "--splash-art")
        {
            string[] art = Splash.LoadArtFile(Path.Combine(root, @"assets\icons\" + args[1] + ".splash"));
            if (art == null) return 2;
            using (Bitmap bmp = SplashArt.Draw(art, (int)(420 * 1.5f * 2), (int)(260 * 1.5f * 2), 1.5f * 2))
                bmp.Save(args[2], System.Drawing.Imaging.ImageFormat.Png);
            return 0;
        }
        // --splash-preview <out.png>: the whole card painted into a picture over a stand-in for the blurred desktop
        // (a check; no window is shown)
        if (args.Length > 1 && args[0] == "--splash-preview")
            return Splash.Preview(root, args[1]);
        // --splash-test: the splash alone for 8 s, no Studio (to look at it)
        if (args.Length > 0 && args[0] == "--splash-test")
        {
            try { SetProcessDPIAware(); } catch (Exception) { }
            Splash test = Splash.Start(root);
            Thread.Sleep(8000);
            test.Dismiss();
            Thread.Sleep(300);
            return 0;
        }
        string pythonw = Path.Combine(root, @".venv\Scripts\pythonw.exe");
        string log = Path.Combine(root, "studio_last_run.log");

        // sharp on a 150 % screen, not Windows' stretched bitmap (also keeps the message boxes crisp)
        try { SetProcessDPIAware(); } catch (Exception) { }
        Splash splash = StudioRunning() ? Splash.None() : Splash.Start(root);
        try { return Run(root, pythonw, log, splash); }
        finally { splash.Dismiss(); }
    }

    static int Run(string root, string pythonw, string log, Splash splash)
    {
        if (!File.Exists(pythonw))
        {
            splash.Dismiss();
            MessageBox.Show("The virtual environment was not found.\n\nExpected:\n" + pythonw +
                            "\n\nKeep StereoCrafter Studio.exe in the StereoCrafter folder, next to the .venv folder.",
                            Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }

        // One Studio at a time (bug sweep 2026-10-09, A1): when one is running,
        // studio.single_instance brings its window forward and exits 3 -- and
        // this launcher leaves the running Studio's log alone.
        try
        {
            ProcessStartInfo check = new ProcessStartInfo(pythonw, "-m studio.single_instance");
            check.WorkingDirectory = root;
            check.UseShellExecute = false;
            check.CreateNoWindow = true;
            using (Process c = Process.Start(check))
            {
                // A minute, not 15 s: going on while the check still ran started a second
                // Studio, whose log truncated the running one's (bug sweep 2026-10-14c). Still
                // no answer: nothing started, and nothing of the running one's touched.
                if (!c.WaitForExit(60000))
                {
                    try { c.Kill(); } catch (Exception) { }
                    splash.Dismiss();
                    MessageBox.Show("StereoCrafter Studio couldn't tell whether it is already running " +
                                    "(the check took over a minute).\n\nTry again in a moment.",
                                    Title, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return 1;
                }
                if (c.ExitCode == 3)
                    return 0;
            }
        }
        catch (Exception) { }

        // The previous run's log is kept beside it (Studio audit 2026-09-28):
        // relaunching after a crash overwrote the one log that explained it.
        try { if (File.Exists(log)) File.Copy(log, Path.Combine(root, "studio_last_run.prev.log"), true); }
        catch (Exception) { }

        int code;
        try
        {
            using (StreamWriter writer = new StreamWriter(log, false, new UTF8Encoding(false)))
            {
                writer.AutoFlush = true;
                object gate = new object();
                ProcessStartInfo info = new ProcessStartInfo(pythonw, "-u -m studio.app");
                info.WorkingDirectory = root;
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                info.RedirectStandardOutput = true;
                info.RedirectStandardError = true;
                info.StandardOutputEncoding = Encoding.UTF8;
                info.StandardErrorEncoding = Encoding.UTF8;
                using (Process p = new Process())
                {
                    p.StartInfo = info;
                    bool closed = false;
                    DataReceivedEventHandler write = delegate(object s, DataReceivedEventArgs e)
                    {
                        if (e.Data == null) return;
                        if (e.Data == WindowShown) splash.Dismiss();
                        lock (gate) { if (!closed) writer.WriteLine(e.Data); }
                    };
                    p.OutputDataReceived += write;
                    p.ErrorDataReceived += write;
                    p.Start();
                    // the splash may hold the foreground right: Studio's window still comes to the front
                    try { AllowSetForegroundWindow(p.Id); } catch (Exception) { }
                    splash.Watch(p.Id);
                    p.BeginOutputReadLine();
                    p.BeginErrorReadLine();
                    // Studio's own exit, not the pipes' end: the parameterless
                    // WaitForExit also waits for the redirected output to close,
                    // so a child still holding it (an orphaned encoder) kept this
                    // launcher waiting, invisibly, until that child ended (Studio
                    // audit 2026-09-28: 6 s child -> 6 s wait; now 0.4 s). The last
                    // lines get a moment to land, then the log is closed.
                    p.WaitForExit(int.MaxValue);
                    splash.Dismiss();
                    System.Threading.Thread.Sleep(300);
                    lock (gate) { closed = true; }
                    code = p.ExitCode;
                }
            }
        }
        catch (Exception ex)
        {
            splash.Dismiss();
            MessageBox.Show("Studio could not be started:\n\n" + ex.Message, Title,
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }

        if (code != 0)
        {
            DialogResult answer = MessageBox.Show(
                "StereoCrafter Studio exited abnormally (code " + code + ").\n\nOpen the log?\n" + log,
                Title, MessageBoxButtons.YesNo, MessageBoxIcon.Warning);
            if (answer == DialogResult.Yes)
            {
                try { Process.Start("notepad.exe", "\"" + log + "\""); } catch (Exception) { }
            }
        }
        return code;
    }
}

// The splash: a small borderless card with the app icon picked in Studio's theme popout
// (config\studio.json "app_icon"), the name, and a slim moving bar. Its own UI thread, so it
// paints while the launcher waits on Python. Dismiss() from any thread, any number of times.
//
// Glass (user, 2026-12-05: "make the splash screen glass and switch to the inter all caps 1 line"):
// what is behind it blurred (the acrylic accent -- it stays on while the splash is never the
// active window, which Windows 11's own backdrops don't), a dark tint over it so the text reads,
// a light rim brighter toward the top left, as Studio's Liquid Glass. The card is painted with
// real alpha: into a 32-bit DIB, copied to the window whole (GDI+ on the window's own DC would
// drop the alpha). The name as Studio's caption has it: Inter SemiBold capitals, letter-spaced, one
// line (assets\fonts\Inter-SemiBold.ttf, a static cut of Inter-Variable: GDI+ reads no weight axis).
// No blur to be had (older Windows): the old opaque card.
//
// The picked icon's art over the whole card (user, 2026-12-05: "extending the helix pattern side to side with
// the rings and grain in the whole background, but still transparent from the glass"; the helix a true red /
// cyan anaglyph standing out of the screen): assets\icons\<id>_splash.png, made with the icons by
// studio\tools\build_app_icons.py, part-clear; the grain laid over it here. No such file (the Classic icon):
// the icon over the plain card, as before.
sealed class Splash : Form
{
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int value, int size);
    [DllImport("dwmapi.dll")] static extern int DwmExtendFrameIntoClientArea(IntPtr hwnd, ref Margins margins);
    [DllImport("user32.dll")] static extern int SetWindowCompositionAttribute(IntPtr hwnd, ref CompositionData data);
    [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr hdc);
    [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr hdc);
    [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr hdc, IntPtr obj);
    [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr obj);
    [DllImport("gdi32.dll")] static extern bool BitBlt(IntPtr dst, int x, int y, int w, int h, IntPtr src, int sx, int sy, int rop);
    [DllImport("gdi32.dll")] static extern IntPtr CreateDIBSection(IntPtr hdc, ref BitmapInfoHeader bmi, int usage, out IntPtr bits, IntPtr section, int offset);

    [StructLayout(LayoutKind.Sequential)] struct Margins { public int Left, Right, Top, Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct AccentPolicy { public int State, Flags, Gradient, Animation; }
    [StructLayout(LayoutKind.Sequential)] struct CompositionData { public int Attribute; public IntPtr Data; public int Size; }
    [StructLayout(LayoutKind.Sequential)] struct BitmapInfoHeader
    {
        public int Size, Width, Height; public short Planes, BitCount; public int Compression, SizeImage, XPels, YPels, ClrUsed, ClrImportant;
    }
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc proc, IntPtr lParam);
    [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr hwnd, out int pid);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int max);
    delegate bool EnumProc(IntPtr hwnd, IntPtr lParam);

    const int Fps = 30;
    // no "window shown" line yet this long after Studio's window became visible: close anyway
    const int VisibleGraceMs = 4000;
    // and never a splash left over a Studio that is up but said nothing
    const int GiveUpMs = 180000;

    readonly ManualResetEvent ready = new ManualResetEvent(false);
    readonly System.Windows.Forms.Timer tick = new System.Windows.Forms.Timer();
    readonly Stopwatch clock = Stopwatch.StartNew();
    Bitmap icon;
    Bitmap backdrop;                    // the icon's art over the whole card, or null
    Bitmap grain;                       // the film grain over it, made once at the card's size
    Bitmap glassArt;                    // the art + grain bent at the rim (SplashGlass.Refract), made once
    Bitmap rimLight;                    // the rim's light and shade (SplashGlass.RimLight), made once
    // the card at twice its first size (user, 2026-12-05: "increase the size maybe 2x"): everything on it in
    // design units of a 420 x 260 card, k pixels each
    const float CardScale = 1.5f;     // (2x was too big: user, 2026-12-05)
    const float TextScale = 0.7f;     // the name + "Starting…" at 70 % (user, 2026-12-05)
    float dpi = 1f;                     // pixels per 96-dpi unit
    float k = 1f;                       // pixels per design unit (dpi x CardScale)
    bool glass;                         // the blur behind is on: paint with alpha
    readonly PrivateFontCollection fonts = new PrivateFontCollection();
    FontFamily inter;                   // null: Segoe UI
    IntPtr dib, dibBits;                // the card, painted with alpha
    Bitmap canvas;
    int dismissed;                      // 1 once Dismiss() has run
    int watchPid;                       // Studio's process, for the fallback
    long seenVisibleAt = -1;
    long lastProbe;

    // Made on its own thread too: a window belongs to the thread that creates its handle, and the
    // launcher's main thread sits in WaitForExit, never reading the splash's messages (its close).
    public static Splash Start(string root)
    {
        Splash splash = null;
        ManualResetEvent made = new ManualResetEvent(false);
        Thread t = new Thread(delegate()
        {
            try
            {
                splash = new Splash(root);
                made.Set();
                Application.Run(splash);
            }
            catch (Exception) { }
            finally { made.Set(); if (splash != null) splash.ready.Set(); }
        });
        t.IsBackground = true;          // never keeps the launcher alive
        t.SetApartmentState(ApartmentState.STA);
        t.Start();
        made.WaitOne(3000);
        if (splash == null) return None();                        // none could be made
        splash.ready.WaitOne(3000);     // the card is up before Python is started
        return splash;
    }

    // The card as it paints, into a picture (--splash-preview): glass on, over a soft stand-in for what the blur
    // shows behind it; nothing is shown on screen
    public static int Preview(string root, string outPath)
    {
        try
        {
            Splash s = new Splash(root);
            int w = s.Bounds.Width, h = s.Bounds.Height;
            s.glass = true;
            using (Bitmap bmp = new Bitmap(w, h, PixelFormat.Format32bppPArgb))
            using (Graphics g = Graphics.FromImage(bmp))
            {
                using (LinearGradientBrush behind = new LinearGradientBrush(new Rectangle(0, 0, w, h),
                           Color.FromArgb(255, 58, 70, 104), Color.FromArgb(255, 112, 64, 92), 30f))
                    g.FillRectangle(behind, 0, 0, w, h);
                using (Bitmap card = new Bitmap(w, h, PixelFormat.Format32bppPArgb))
                {
                    using (Graphics cg = Graphics.FromImage(card)) s.Draw(cg, w, h);
                    g.DrawImageUnscaled(card, 0, 0);
                }
                bmp.Save(outPath, ImageFormat.Png);
            }
            return 0;
        }
        catch (Exception ex) { Console.Error.WriteLine(ex); return 3; }
    }

    // a stand-in that never shows: Dismiss and Watch do nothing
    public static Splash None() { return new Splash(); }

    Splash() { dismissed = 1; }

    Splash(string root)
    {
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual;
        BackColor = Color.FromArgb(22, 23, 27);
        // not "StereoCrafter Studio": studio.single_instance.bring_forward looks for that title
        Text = "Starting StereoCrafter Studio";
        DoubleBuffered = false;          // painted into its own 32-bit card (OnPaint), copied whole
        using (Graphics g = Graphics.FromHwnd(IntPtr.Zero)) dpi = g.DpiX / 96f;
        k = dpi * CardScale;
        Size size = new Size((int)(420 * k), (int)(260 * k));
        Rectangle area = Screen.PrimaryScreen.WorkingArea;
        Bounds = new Rectangle(area.Left + (area.Width - size.Width) / 2,
                               area.Top + (area.Height - size.Height) / 2, size.Width, size.Height);
        string picked = PickedIcon(root);
        icon = LoadIcon(root, picked, (int)(104 * SplashArt.LogoScale * k));
        try
        {
            string[] art = picked == null ? null : LoadArt(Path.Combine(root, @"assets\icons\" + picked + ".splash"));
            if (art != null) backdrop = SplashArt.Draw(art, size.Width, size.Height, k);
        }
        catch (Exception) { backdrop = null; }
        try
        {
            string semi = Path.Combine(root, @"assets\fonts\Inter-SemiBold.ttf");
            if (File.Exists(semi)) { fonts.AddFontFile(semi); inter = fonts.Families[0]; }
        }
        catch (Exception) { inter = null; }
        tick.Interval = 1000 / Fps;
        tick.Tick += delegate { OnTick(); };
        Shown += delegate
        {
            ready.Set();
            if (Thread.VolatileRead(ref dismissed) == 1) { Close(); return; }    // dismissed before it was up
            tick.Start();
        };
    }

    protected override bool ShowWithoutActivation { get { return true; } }

    protected override CreateParams CreateParams
    {
        get
        {
            CreateParams cp = base.CreateParams;
            cp.ClassStyle |= 0x00020000;        // CS_DROPSHADOW
            cp.ExStyle |= 0x00000080;           // WS_EX_TOOLWINDOW: not in Alt+Tab
            return cp;
        }
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        try
        {
            int round = 2;                       // DWMWCP_ROUND (Windows 11; ignored before)
            DwmSetWindowAttribute(Handle, 33, ref round, 4);
            int dark = 1;                        // DWMWA_USE_IMMERSIVE_DARK_MODE: a dark border
            DwmSetWindowAttribute(Handle, 20, ref dark, 4);
        }
        catch (Exception) { }
        try
        {
            // the whole client is "frame": DWM takes the card's alpha, and the blur shows where it is clear
            Margins all = new Margins { Left = -1, Right = -1, Top = -1, Bottom = -1 };
            if (DwmExtendFrameIntoClientArea(Handle, ref all) != 0) return;
            AccentPolicy acc = new AccentPolicy { State = 4, Flags = 0, Gradient = 0x01000000, Animation = 0 };   // ACCENT_ENABLE_ACRYLICBLURBEHIND, an all-but-clear tint (we paint ours)
            int size = Marshal.SizeOf(acc);
            IntPtr ptr = Marshal.AllocHGlobal(size);
            try
            {
                Marshal.StructureToPtr(acc, ptr, false);
                CompositionData data = new CompositionData { Attribute = 19, Data = ptr, Size = size };   // WCA_ACCENT_POLICY
                glass = SetWindowCompositionAttribute(Handle, ref data) != 0;
            }
            finally { Marshal.FreeHGlobal(ptr); }
            if (glass)
            {
                int none = unchecked((int)0xFFFFFFFE);  // DWMWA_BORDER_COLOR = none: the rim is ours
                DwmSetWindowAttribute(Handle, 34, ref none, 4);
            }
        }
        catch (Exception) { glass = false; }
    }

    // the card painted whole each time (a 420 x 260 card: nothing), so no background pass of its own
    protected override void OnPaintBackground(PaintEventArgs e) { }

    void EnsureCanvas(int w, int h)
    {
        if (canvas != null && canvas.Width == w && canvas.Height == h) return;
        FreeCanvas();
        BitmapInfoHeader bi = new BitmapInfoHeader { Size = 40, Width = w, Height = -h, Planes = 1, BitCount = 32 };
        dib = CreateDIBSection(IntPtr.Zero, ref bi, 0, out dibBits, IntPtr.Zero, 0);
        if (dib == IntPtr.Zero) return;
        canvas = new Bitmap(w, h, w * 4, PixelFormat.Format32bppPArgb, dibBits);
    }

    void FreeCanvas()
    {
        if (canvas != null) { canvas.Dispose(); canvas = null; }
        if (dib != IntPtr.Zero) { DeleteObject(dib); dib = IntPtr.Zero; }
    }

    static GraphicsPath Rounded(RectangleF r, float rad)
    {
        GraphicsPath p = new GraphicsPath();
        float d = rad * 2;
        p.AddArc(r.Left, r.Top, d, d, 180, 90);
        p.AddArc(r.Right - d, r.Top, d, d, 270, 90);
        p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
        p.AddArc(r.Left, r.Bottom - d, d, d, 90, 90);
        p.CloseFigure();
        return p;
    }

    // letter-spaced text, centred on cx: GDI+ has no tracking, so a letter at a time
    static void DrawTracked(Graphics g, string text, Font font, Brush brush, float cx, float y, float track)
    {
        StringFormat tf = StringFormat.GenericTypographic;
        float[] widths = new float[text.Length];
        float total = 0;
        for (int i = 0; i < text.Length; i++)
        {
            widths[i] = g.MeasureString(text[i].ToString(), font, PointF.Empty, tf).Width;
            if (text[i] == ' ') widths[i] = Math.Max(widths[i], font.Size * 0.28f);
            total += widths[i] + (i < text.Length - 1 ? track : 0);
        }
        float x = cx - total / 2;
        for (int i = 0; i < text.Length; i++)
        {
            g.DrawString(text[i].ToString(), font, brush, x, y, tf);
            x += widths[i] + track;
        }
    }

    public void Watch(int pid) { watchPid = pid; }

    public void Dismiss()
    {
        if (Interlocked.Exchange(ref dismissed, 1) == 1) return;
        try
        {
            if (IsHandleCreated)
                BeginInvoke((MethodInvoker)delegate { tick.Stop(); Close(); });
        }
        catch (Exception) { }
    }

    void OnTick()
    {
        long now = clock.ElapsedMilliseconds;
        if (now > GiveUpMs) { Dismiss(); return; }
        // the fallback, should the line never come: Studio's own window visible for a while
        if (watchPid != 0 && now - lastProbe >= 250)
        {
            lastProbe = now;
            if (seenVisibleAt < 0 && StudioWindowVisible(watchPid)) seenVisibleAt = now;
            if (seenVisibleAt >= 0 && now - seenVisibleAt > VisibleGraceMs) { Dismiss(); return; }
        }
        Invalidate(BarRect());
    }

    static bool StudioWindowVisible(int pid)
    {
        bool found = false;
        EnumWindows(delegate(IntPtr hwnd, IntPtr lp)
        {
            int owner;
            GetWindowThreadProcessId(hwnd, out owner);
            if (owner != pid || !IsWindowVisible(hwnd)) return true;
            StringBuilder title = new StringBuilder(256);
            GetWindowText(hwnd, title, title.Capacity);
            if (title.ToString().StartsWith("StereoCrafter Studio")) { found = true; return false; }
            return true;
        }, IntPtr.Zero);
        return found;
    }

    Rectangle BarRect()
    {
        int w = (int)(150 * k), h = Math.Max(2, (int)(3 * k));
        return new Rectangle((ClientSize.Width - w) / 2, ClientSize.Height - (int)(40 * k), w, h);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        int w = ClientSize.Width, h = ClientSize.Height;
        if (w <= 0 || h <= 0) return;
        EnsureCanvas(w, h);
        if (canvas == null) { using (Brush b = new SolidBrush(Color.FromArgb(22, 23, 27))) e.Graphics.FillRectangle(b, ClientRectangle); return; }
        using (Graphics g = Graphics.FromImage(canvas))
            Draw(g, w, h);
        IntPtr hdc = e.Graphics.GetHdc();
        try
        {
            IntPtr mem = CreateCompatibleDC(hdc);
            IntPtr old = SelectObject(mem, dib);
            BitBlt(hdc, 0, 0, w, h, mem, 0, 0, 0x00CC0020);     // SRCCOPY, alpha and all
            SelectObject(mem, old);
            DeleteDC(mem);
        }
        finally { e.Graphics.ReleaseHdc(hdc); }
    }

    void Draw(Graphics g, int w, int h)
    {
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.InterpolationMode = InterpolationMode.HighQualityBicubic;
        g.PixelOffsetMode = PixelOffsetMode.HighQuality;
        g.TextRenderingHint = TextRenderingHint.AntiAlias;     // grey anti-aliasing: ClearType has no alpha
        g.Clear(glass ? Color.FromArgb(0, 0, 0, 0) : Color.FromArgb(255, 22, 23, 27));

        if (glass)
        {
            RectangleF card = new RectangleF(0, 0, w, h);
            // the tint: dark enough under white text whatever is behind (lighter over the art, which has its
            // own ground). One brush over a rect a little past the card's, flipped where it would wrap: a
            // gradient brush tiles at its rect's edge, which drew a line across the card (user, 2026-12-05)
            RectangleF wide = RectangleF.Inflate(card, 2, 2);
            using (LinearGradientBrush tint = new LinearGradientBrush(wide,
                       Color.FromArgb(backdrop != null ? 30 : 90, 20, 22, 28),        // more translucent (user, 2026-12-14;
                       Color.FromArgb(backdrop != null ? 70 : 130, 14, 15, 20), 90f))  //  was 60 / 110, 120 / 160)
            {
                tint.WrapMode = WrapMode.TileFlipXY;
                g.FillRectangle(tint, card);
            }
        }
        else if (backdrop != null)
        {
            using (Brush solid = new SolidBrush(Color.FromArgb(255, 22, 23, 27)))
                g.FillRectangle(solid, 0, 0, w, h);
        }

        if (backdrop != null)
        {
            // the art and its grain bent at the rim like Studio's Liquid Glass (user, 2026-12-14: "make the splash screen
            // more of a glass with refractive edges" -> "Bend the card's art"): made once, drawn each frame
            if (glassArt == null || glassArt.Width != w || glassArt.Height != h)
            {
                if (grain == null || grain.Width != w || grain.Height != h) grain = MakeGrain(w, h, k);
                glassArt = SplashGlass.Refract(backdrop, grain, w, h, 8f * dpi, 22f * k);
            }
            if (glassArt != null) g.DrawImageUnscaled(glassArt, 0, 0);
            else
            {
                g.DrawImageUnscaled(backdrop, 0, 0);
                if (grain != null) g.DrawImageUnscaled(grain, 0, 0);
            }
        }
        // the rim's light: brighter toward the top left, shaded at the bottom right, a bevel's band wide
        if (rimLight == null || rimLight.Width != w || rimLight.Height != h)
            rimLight = SplashGlass.RimLight(w, h, 8f * dpi, 22f * k);
        if (rimLight != null) g.DrawImageUnscaled(rimLight, 0, 0);

        if (glass)
        {
            RectangleF card = new RectangleF(0, 0, w, h);
            // no white outline any more (user, 2026-12-14: "can we remove the white outline"): the rim is the glass's own bend and band light (SplashGlass)
        }

        // the icon tile only without the art (the art's helix is where it stood)
        if (icon != null && backdrop == null)
            g.DrawImage(icon, (w - icon.Width) / 2, (int)(34 * k), icon.Width, icon.Height);

        const float ts = TextScale;
        using (Font name = inter != null ? new Font(inter, 15f * ts * k, FontStyle.Regular, GraphicsUnit.Pixel)
                                         : new Font("Segoe UI Semibold", 15f * ts * k, FontStyle.Regular, GraphicsUnit.Pixel))
        using (Font sub = new Font(inter != null ? inter.Name : "Segoe UI", 11.5f * ts * k, FontStyle.Regular, GraphicsUnit.Pixel))
        using (Brush fg = new SolidBrush(Color.FromArgb(244, 244, 247)))
        using (Brush muted = new SolidBrush(Color.FromArgb(glass ? 200 : 255, 160, 163, 172)))
        {
            float y = backdrop != null ? 140 * k : 34 * k + (icon != null ? icon.Height : 104 * SplashArt.LogoScale * k) + 16 * k;
            DrawTracked(g, "STEREOCRAFTER STUDIO 2", name, fg, w / 2f, y, 3f * ts * k);      // the 2 (user, 2026-12-14)
            DrawTracked(g, "Starting…", sub, muted, w / 2f, y + 26 * ts * k, 0.4f * ts * k);
        }

        // a slim track with a segment gliding across it
        Rectangle bar = BarRect();
        using (Brush track = new SolidBrush(glass ? Color.FromArgb(70, 255, 255, 255) : Color.FromArgb(46, 48, 56)))
            g.FillRectangle(track, bar);
        double t = (clock.ElapsedMilliseconds % 1600) / 1600.0;
        double ease = 0.5 - 0.5 * Math.Cos(t * Math.PI * 2);     // there and back, slowing at the ends
        int seg = bar.Width / 3;
        int x = bar.Left + (int)((bar.Width - seg) * ease);
        using (Brush lit = new SolidBrush(Color.FromArgb(235, 238, 244)))
            g.FillRectangle(lit, new Rectangle(x, bar.Top, seg, bar.Height));
    }

    protected override void OnFormClosed(FormClosedEventArgs e)
    {
        tick.Stop();
        FreeCanvas();
        base.OnFormClosed(e);
    }

    // The picked icon's splash colours (assets\icons\<id>.splash, written by build_app_icons.py), or null
    public static string[] LoadArtFile(string path) { return LoadArt(path); }
    static string[] LoadArt(string path)
    {
        if (!File.Exists(path)) return null;
        string[] want = { "bg", "a", "b", "ring", "shine" };
        string[] got = new string[want.Length];
        foreach (string line in File.ReadAllLines(path))
        {
            int eq = line.IndexOf('=');
            if (eq < 0) continue;
            int i = Array.IndexOf(want, line.Substring(0, eq).Trim());
            if (i >= 0) got[i] = line.Substring(eq + 1).Trim();
        }
        foreach (string v in got) if (v == null) return null;
        return got;
    }

    // The icon picked in the theme popout (config\studio.json "app_icon"), or null
    static string PickedIcon(string root)
    {
        try
        {
            string cfg = Path.Combine(root, @"config\studio.json");
            if (!File.Exists(cfg)) return null;
            Match m = Regex.Match(File.ReadAllText(cfg), "\"app_icon\"\\s*:\\s*\"([A-Za-z0-9_\\-]+)\"");
            return m.Success ? m.Groups[1].Value : null;
        }
        catch (Exception) { return null; }
    }

    // Film grain, premultiplied: dark grains and fainter light ones, one pixel each (user, 2026-12-05: "grain
    // looks way too strong" at studio\grain.py's 0.11 in 2 px cells): 0.035 dark at one sd, light 0.8 of that
    static Bitmap MakeGrain(int w, int h, float k)
    {
        try
        {
            Random rnd = new Random(7);
            int cell = 1;
            Bitmap bmp = new Bitmap(w, h, PixelFormat.Format32bppPArgb);
            BitmapData bd = bmp.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.WriteOnly, PixelFormat.Format32bppPArgb);
            byte[] px = new byte[bd.Stride * h];
            int cw = (w + cell - 1) / cell, ch = (h + cell - 1) / cell;
            for (int cy = 0; cy < ch; cy++)
                for (int cx = 0; cx < cw; cx++)
                {
                    double v = (rnd.NextDouble() + rnd.NextDouble() + rnd.NextDouble() - 1.5) * 2.0;    // about one sd
                    byte a, c;
                    if (v < 0) { a = (byte)Math.Min(255, -v * 0.035 * 255); c = 0; }
                    else { a = (byte)Math.Min(255, v * 0.035 * 0.8 * 255); c = a; }
                    for (int yy = cy * cell; yy < Math.Min(h, (cy + 1) * cell); yy++)
                        for (int xx = cx * cell; xx < Math.Min(w, (cx + 1) * cell); xx++)
                        {
                            int o = yy * bd.Stride + xx * 4;
                            px[o] = c; px[o + 1] = c; px[o + 2] = c; px[o + 3] = a;
                        }
                }
            Marshal.Copy(px, 0, bd.Scan0, px.Length);
            bmp.UnlockBits(bd);
            return bmp;
        }
        catch (Exception) { return null; }
    }

    // The icon Studio uses (theme popout), at its largest frame, scaled to `px`.
    static Bitmap LoadIcon(string root, string pickedId, int px)
    {
        string path = Path.Combine(root, @"assets\StereoCrafter.ico");
        try
        {
            if (pickedId != null)
            {
                string picked = Path.Combine(root, @"assets\icons\" + pickedId + ".ico");
                if (File.Exists(picked)) path = picked;
            }
        }
        catch (Exception) { }
        try
        {
            Image big = LargestFrame(path);
            if (big == null) return null;
            Bitmap scaled = new Bitmap(px, px);
            using (Graphics g = Graphics.FromImage(scaled))
            {
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                g.DrawImage(big, 0, 0, px, px);
            }
            big.Dispose();
            return scaled;
        }
        catch (Exception) { return null; }
    }

    // .ico frames: a 256 px one is usually PNG inside, which Icon.ToBitmap can't always read
    static Image LargestFrame(string path)
    {
        byte[] d = File.ReadAllBytes(path);
        int count = BitConverter.ToUInt16(d, 4), best = -1, bestSize = 0;
        for (int i = 0; i < count; i++)
        {
            int size = d[6 + 16 * i] == 0 ? 256 : d[6 + 16 * i];
            if (size > bestSize) { bestSize = size; best = i; }
        }
        if (best < 0) return null;
        int len = BitConverter.ToInt32(d, 6 + 16 * best + 8);
        int off = BitConverter.ToInt32(d, 6 + 16 * best + 12);
        if (len > 8 && d[off] == 0x89 && d[off + 1] == 0x50 && d[off + 2] == 0x4E && d[off + 3] == 0x47)
        {
            using (MemoryStream ms = new MemoryStream(d, off, len))
            using (Image png = Image.FromStream(ms))
                return new Bitmap(png);
        }
        using (Icon ico = new Icon(path, bestSize, bestSize))
            return ico.ToBitmap();
    }
}

// The splash's glass rim (user, 2026-12-14: "make the splash screen more of a glass with refractive edges" -> "Bend the
// card's art"): Studio's Liquid Glass done once on the CPU. Inside a band along the card's rounded edge each pixel shows
// the art from further in -- the deeper into the band, the further (t^2) -- so the rim bends what is under it like a
// lens; red reads a little further than blue, a thin fringe. RimLight: the band lit toward the top left, shaded at the
// bottom right, a bright hairline just inside the edge. Windows' blur behind the card can't be bent: the launcher never
// sees those pixels.
static class SplashGlass
{
    // the rounded rect's signed distance (negative inside) and its outward normal at (x, y)
    static float Sdf(float x, float y, float cx, float cy, float hw, float hh, float r, out float nx, out float ny)
    {
        float qx = Math.Abs(x - cx) - (hw - r), qy = Math.Abs(y - cy) - (hh - r);
        float ox = Math.Max(qx, 0f), oy = Math.Max(qy, 0f);
        float outside = (float)Math.Sqrt(ox * ox + oy * oy);
        float d = outside + Math.Min(Math.Max(qx, qy), 0f) - r;
        float sx = x < cx ? -1f : 1f, sy = y < cy ? -1f : 1f;
        if (qx > 0 && qy > 0) { nx = sx * qx / Math.Max(outside, 1e-4f); ny = sy * qy / Math.Max(outside, 1e-4f); }
        else if (qx > qy) { nx = sx; ny = 0f; }
        else { nx = 0f; ny = sy; }
        return d;
    }

    static int[] Pixels(Bitmap b, int w, int h)
    {
        int[] px = new int[w * h];
        BitmapData bd = b.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.ReadOnly, PixelFormat.Format32bppPArgb);
        try
        {
            for (int y = 0; y < h; y++) Marshal.Copy(IntPtr.Add(bd.Scan0, y * bd.Stride), px, y * w, w);
        }
        finally { b.UnlockBits(bd); }
        return px;
    }

    static Bitmap FromPixels(int[] px, int w, int h)
    {
        Bitmap b = new Bitmap(w, h, PixelFormat.Format32bppPArgb);
        BitmapData bd = b.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.WriteOnly, PixelFormat.Format32bppPArgb);
        try
        {
            for (int y = 0; y < h; y++) Marshal.Copy(px, y * w, IntPtr.Add(bd.Scan0, y * bd.Stride), w);
        }
        finally { b.UnlockBits(bd); }
        return b;
    }

    // one channel (shift 0 b, 8 g, 16 r, 24 a) of the premultiplied picture at (x, y), bilinear, clamped
    static float Sample(int[] px, int w, int h, float x, float y, int shift)
    {
        x = Math.Max(0f, Math.Min(w - 1.001f, x)); y = Math.Max(0f, Math.Min(h - 1.001f, y));
        int x0 = (int)x, y0 = (int)y;
        float fx = x - x0, fy = y - y0;
        int i = y0 * w + x0;
        float a = (px[i] >> shift) & 255, b = (px[i + 1] >> shift) & 255;
        float c = (px[i + w] >> shift) & 255, d = (px[i + w + 1] >> shift) & 255;
        return (a + (b - a) * fx) * (1 - fy) + (c + (d - c) * fx) * fy;
    }

    public static Bitmap Refract(Bitmap art, Bitmap grain, int w, int h, float radius, float band)
    {
        try
        {
            int[] src;
            using (Bitmap flat = new Bitmap(w, h, PixelFormat.Format32bppPArgb))
            {
                using (Graphics g = Graphics.FromImage(flat))
                {
                    g.DrawImageUnscaled(art, 0, 0);
                    if (grain != null) g.DrawImageUnscaled(grain, 0, 0);
                }
                src = Pixels(flat, w, h);
            }
            int[] dst = (int[])src.Clone();
            float cx = w / 2f, cy = h / 2f;
            for (int y = 0; y < h; y++)
                for (int x = 0; x < w; x++)
                {
                    float nx, ny;
                    float d = -Sdf(x + 0.5f, y + 0.5f, cx, cy, cx, cy, radius, out nx, out ny);     // depth inside
                    if (d >= band) continue;
                    float t = 1f - Math.Max(0f, d) / band;
                    float shiftIn = band * 0.4f * t * t;                 // how far in this pixel reads (< 0.5: never folds back)
                    float bx = x - nx * shiftIn, by = y - ny * shiftIn;
                    float fr = 0.12f * shiftIn;                          // red a little further in, blue less
                    float r = Sample(src, w, h, bx - nx * fr, by - ny * fr, 16);
                    float gg = Sample(src, w, h, bx, by, 8);
                    float b = Sample(src, w, h, bx + nx * fr, by + ny * fr, 0);
                    float a = Sample(src, w, h, bx, by, 24);
                    int ia = (int)(a + 0.5f);
                    int ir = Math.Min(ia, (int)(r + 0.5f)), ig = Math.Min(ia, (int)(gg + 0.5f)), ib = Math.Min(ia, (int)(b + 0.5f));
                    dst[y * w + x] = (ia << 24) | (ir << 16) | (ig << 8) | ib;
                }
            return FromPixels(dst, w, h);
        }
        catch (Exception) { return null; }
    }

    public static Bitmap RimLight(int w, int h, float radius, float band)
    {
        try
        {
            int[] px = new int[w * h];
            float cx = w / 2f, cy = h / 2f;
            const float L = 0.70710678f;                                 // the light from the top left
            for (int y = 0; y < h; y++)
                for (int x = 0; x < w; x++)
                {
                    float nx, ny;
                    float d = -Sdf(x + 0.5f, y + 0.5f, cx, cy, cx, cy, radius, out nx, out ny);
                    if (d >= band || d < 0) continue;
                    float t = 1f - d / band;
                    float facing = -(nx + ny) * L;                       // +1 facing the light, -1 away
                    float lit = Math.Max(0f, facing), shade = Math.Max(0f, -facing);
                    // the bevel's glow and shade, and the hairline just inside the edge
                    float white = 0.22f * lit * t * t * t;                   // (no hairline at the edge: user, 2026-12-14)
                    float black = 0.20f * shade * t * t * t;
                    float a = Math.Min(1f, white + black);
                    if (a <= 0.002f) continue;
                    int ia = (int)(a * 255f + 0.5f);
                    int v = (int)(white / Math.Max(a, 1e-4f) * ia + 0.5f);   // premultiplied: white's share of the alpha
                    v = Math.Min(ia, v);
                    px[y * w + x] = (ia << 24) | (v << 16) | (v << 8) | v;
                }
            return FromPixels(px, w, h);
        }
        catch (Exception) { return null; }
    }
}

// The splash's backdrop: the picked icon's art over the whole card (user, 2026-12-05), drawn here at the card's
// size, in design units of a 420 x 260 card. The icon's ground, part-clear so the glass shows; its rings from the
// bottom-left corner, SUNK into the screen ("rings should sink in too": uncrossed disparity, 2 px for the innermost
// to 6 for the outermost -- a bowl); its double helix across the card at the icon's place, a TRUE anaglyph ("not
// just rendered color edges"): a 3D helix seen by each eye, its pieces drawn far to near per eye, the left view's
// red with the right view's green and blue (red / cyan glasses). Mostly on the screen, the curves toward the viewer
// out a little ("just the curved bits coming out"): crossed disparity 3 x max(0, z)^1.5 px, z the strand's nearness.
static class SplashArt
{
    // the helix at 70 % of its first size (user, 2026-12-05: "shrink the splash text and logo size by 30%"),
    // its middle lowered so the smaller helix + name still sit in the card's middle
    public const float LogoScale = 0.7f;
    const float Lam = 118f * LogoScale, Amp = 30f * LogoScale, Mid = 94f, Stroke = 15f * LogoScale;
    const float GroundAlpha = 0.35f /* 0.55 until 2026-12-14: "more translucent" */, WaveAlpha = 0.94f, PopDepth = 3f;
    const float SinkNear = 2f, SinkFar = 6f, RingX = 30f, RingY = 266f, RingStep = 16f, RingWidth = 1.4f;
    const int Rings = 31;
    const double Phb = 0.8 * Math.PI;       // the second strand a little off the first's mirror, as the icon's

    static Color Hex(string h, int alpha)
    {
        h = h.Trim().TrimStart('#');
        return Color.FromArgb(alpha, Convert.ToInt32(h.Substring(0, 2), 16), Convert.ToInt32(h.Substring(2, 2), 16),
                              Convert.ToInt32(h.Substring(4, 2), 16));
    }

    static float Num(string v) { return float.Parse(v, System.Globalization.CultureInfo.InvariantCulture); }

    // art: bg, a, b, ring, shine (LoadArt's order)
    public static Bitmap Draw(string[] art, int w, int h, float k)
    {
        string[] bg = art[0].Split(','), a = art[1].Split(','), b = art[2].Split(','), ring = art[3].Split(',');
        float shine = Num(art[4]);
        Bitmap left = Eye(-1, w, h, k, bg, a, b, ring, shine);
        Bitmap right = Eye(1, w, h, k, bg, a, b, ring, shine);
        Bitmap outp = new Bitmap(w, h, PixelFormat.Format32bppPArgb);
        Rectangle r = new Rectangle(0, 0, w, h);
        BitmapData dl = left.LockBits(r, ImageLockMode.ReadOnly, PixelFormat.Format32bppPArgb);
        BitmapData dr = right.LockBits(r, ImageLockMode.ReadOnly, PixelFormat.Format32bppPArgb);
        BitmapData dout = outp.LockBits(r, ImageLockMode.WriteOnly, PixelFormat.Format32bppPArgb);
        int n = dl.Stride * h;
        byte[] pl = new byte[n], pr = new byte[n], po = new byte[n];
        Marshal.Copy(dl.Scan0, pl, 0, n);
        Marshal.Copy(dr.Scan0, pr, 0, n);
        for (int i = 0; i < n; i += 4)          // BGRA, premultiplied
        {
            po[i] = pr[i];                      // blue: the right eye
            po[i + 1] = pr[i + 1];              // green: the right eye
            po[i + 2] = pl[i + 2];              // red: the left eye
            po[i + 3] = Math.Max(pl[i + 3], pr[i + 3]);
        }
        Marshal.Copy(po, 0, dout.Scan0, n);
        outp.UnlockBits(dout); right.UnlockBits(dr); left.UnlockBits(dl);
        left.Dispose(); right.Dispose();
        return outp;
    }

    // one eye's picture (eye -1 left, +1 right)
    static Bitmap Eye(int eye, int w, int h, float k, string[] bg, string[] a, string[] b, string[] ring, float shine)
    {
        Bitmap bmp = new Bitmap(w, h, PixelFormat.Format32bppPArgb);
        using (Graphics g = Graphics.FromImage(bmp))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.Clear(Color.FromArgb(0, 0, 0, 0));
            int ga = (int)(GroundAlpha * 255);
            Rectangle card = new Rectangle(0, 0, w, h);
            using (LinearGradientBrush gb = new LinearGradientBrush(Rectangle.Inflate(card, 2, 2), Hex(bg[0], ga), Hex(bg[1], ga), 90f))
            {
                gb.WrapMode = WrapMode.TileFlipXY;
                g.FillRectangle(gb, card);
            }
            // the rings, sunk in: the left view left, the right view right
            using (Pen rp = new Pen(Hex(ring[0], (int)(Num(ring[1]) * 255)), RingWidth * k))
                for (int i = 1; i <= Rings; i++)
                {
                    float d = SinkNear + (SinkFar - SinkNear) * (i - 1) / (Rings - 1);
                    float cx = (RingX + eye * d / 2) * k, cy = RingY * k, rad = i * RingStep * k;
                    g.DrawEllipse(rp, cx - rad, cy - rad, 2 * rad, 2 * rad);
                }
            if (shine > 0.001f)
                using (GraphicsPath sp = new GraphicsPath())
                {
                    sp.AddEllipse(0.3f * w - 0.9f * w, 0.1f * h - 0.9f * h, 1.8f * w, 1.8f * h);
                    using (PathGradientBrush pg = new PathGradientBrush(sp))
                    {
                        pg.CenterPoint = new PointF(0.3f * w, 0.1f * h);
                        pg.CenterColor = Color.FromArgb((int)(shine * 255), 255, 255, 255);
                        pg.SurroundColors = new Color[] { Color.FromArgb(0, 255, 255, 255) };
                        g.FillRectangle(pg, card);
                    }
                }
            // the helix, opaque, then laid over the ground part-clear
            using (Bitmap hx = Helix(eye, w, h, k, a, b))
            using (ImageAttributes ia = new ImageAttributes())
            {
                ColorMatrix cm = new ColorMatrix();
                cm.Matrix33 = WaveAlpha;
                ia.SetColorMatrix(cm);
                g.DrawImage(hx, card, 0, 0, w, h, GraphicsUnit.Pixel, ia);
            }
        }
        return bmp;
    }

    struct Piece { public double Z, X, X2, T, T2; public int Strand; }

    static Bitmap Helix(int eye, int w, int h, float k, string[] a, string[] b)
    {
        System.Collections.Generic.List<Piece> pieces = new System.Collections.Generic.List<Piece>();
        for (int s = 0; s < 2; s++)
        {
            double phase = s == 0 ? 0 : Phb;
            for (double x = -40; x < 460; x += 1.5)
            {
                double x2 = x + 1.5;
                double t = 2 * Math.PI * x / Lam + phase, t2 = 2 * Math.PI * x2 / Lam + phase;
                pieces.Add(new Piece { Z = (Math.Cos(t) + Math.Cos(t2)) / 2, X = x, X2 = x2, T = t, T2 = t2, Strand = s });
            }
        }
        pieces.Sort(delegate(Piece p, Piece q) { return p.Z.CompareTo(q.Z); });     // far first
        Color a1 = Hex(a[0], 255), a2 = Hex(a[1], 255), b1 = Hex(b[0], 255), b2 = Hex(b[1], 255);
        Bitmap bmp = new Bitmap(w, h, PixelFormat.Format32bppPArgb);
        using (Graphics g = Graphics.FromImage(bmp))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.Clear(Color.FromArgb(0, 0, 0, 0));
            foreach (Piece p in pieces)
            {
                double d = PopDepth * Math.Pow(Math.Max(0, p.Z), 1.5);     // crossed: the left view right
                double dx = -eye * d / 2;
                double f = Math.Min(1, Math.Max(0, p.X / 420));
                Color c1 = p.Strand == 0 ? a1 : b1, c2 = p.Strand == 0 ? a2 : b2;
                double shade = 0.72 + 0.28 * (p.Z + 1) / 2;
                Color c = Color.FromArgb(255, (int)((c1.R + (c2.R - c1.R) * f) * shade), (int)((c1.G + (c2.G - c1.G) * f) * shade),
                                         (int)((c1.B + (c2.B - c1.B) * f) * shade));
                using (Pen pen = new Pen(c, Stroke * k))
                {
                    pen.StartCap = LineCap.Round; pen.EndCap = LineCap.Round;
                    g.DrawLine(pen, (float)((p.X + dx) * k), (float)((Mid - Amp * Math.Sin(p.T)) * k),
                                    (float)((p.X2 + dx) * k), (float)((Mid - Amp * Math.Sin(p.T2)) * k));
                }
            }
        }
        return bmp;
    }
}
