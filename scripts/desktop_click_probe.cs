// Interactive Windows integration fixture. Two independent processes observe
// their own button events only. No desktop automation or simulated input here.
// Build with csc /target:winexe /out:PulseTimer.exe desktop_click_probe.cs
// and csc /target:winexe /out:PulseCounter.exe desktop_click_probe.cs.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

class ClickProbe : Form {
    readonly Button start = new Button();
    readonly Label output = new Label();
    readonly Timer timer = new Timer();
    readonly Stopwatch watch = new Stopwatch();
    readonly bool counter = Path.GetFileName(Application.ExecutablePath)
        .IndexOf("Counter", StringComparison.OrdinalIgnoreCase) >= 0;
    readonly string log = Path.ChangeExtension(Application.ExecutablePath, "events");
    int ticks;

    void Record(string action) {
        File.AppendAllText(log, String.Format("{0:o} {1} {2}\n",
            DateTime.UtcNow, Process.GetCurrentProcess().Id, action));
    }

    ClickProbe() {
        Text = counter ? "PulseCounter" : "PulseTimer";
        ClientSize = new Size(310, 170);
        StartPosition = FormStartPosition.Manual;
        Location = new Point(counter ? 400 : 50, 180);
        Font = new Font("Segoe UI", 13);
        output.SetBounds(14, 14, 280, 50);
        output.Text = "Ready";
        start.SetBounds(14, 80, 280, 56);
        start.FlatStyle = FlatStyle.System;
        start.Text = counter ? "Count" : "Start";
        Controls.AddRange(new Control[]{output, start});
        timer.Interval = 100;
        start.Click += delegate {
            Record("click");
            start.Enabled = false;
            ticks = 0;
            watch.Restart();
            timer.Start();
        };
        timer.Tick += delegate {
            ticks++;
            output.Text = counter ? "Count " + ticks : watch.Elapsed.ToString();
            if (watch.Elapsed.TotalSeconds >= 15) {
                timer.Stop();
                Record("finished");
                start.Enabled = true;
            }
        };
    }

    [STAThread] static void Main() {
        Application.EnableVisualStyles();
        Application.Run(new ClickProbe());
    }
}
