#!/usr/bin/env python3
"""Native Windows/macOS/Linux launcher for ns2jb's kaiHEN installer (hen.cjs)."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INSTALL_DIR = Path.cwd() / "kaihen"
GITHUB_API = "https://api.github.com/repos/ouncebrew/kaihen/releases/latest"
ARITY_CHOICES = ["5", "9"]
DEFAULT_ARITY = 5
# Lines the runner prints that the user must enter in SmileBASIC.
COMMAND_PREFIXES = ("RUN", "REMOVE", "V=START")
COMMAND_FRAGMENTS = ("Out of memory", "HEN PID", "HEN launch completed")
LOAD_COMMAND = 'LOAD "TXT:NS2"'

try:
    import wx
except ImportError:
    print("wxPython is required: pip install wxPython", file=sys.stderr)
    sys.exit(1)


def discover_ips():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            ip = info[4][0]
            if ":" in ip or ip.startswith("127.") or ip.startswith("169.254."):
                continue
            ips.add(ip)
    except OSError:
        pass
    # The source address the OS would use for outbound traffic.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        if not ip.startswith("127."):
            ips.add(ip)
    except OSError:
        pass
    return sorted(ips)


def is_command_line(line):
    return line.startswith(COMMAND_PREFIXES) or any(f in line for f in COMMAND_FRAGMENTS)


class MainFrame(wx.Frame):
    def __init__(self, basic_arity=DEFAULT_ARITY):
        super().__init__(None, title="kaiHEN launcher", size=(920, 720))
        self.basic_arity = basic_arity
        self.proc = None
        self.run_dir = None
        self.instructions = []
        self.popup = None
        self.popup_text = None
        self.popup_status = None
        self._build_ui()
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.Centre()

    def _build_ui(self):
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        setup = wx.FlexGridSizer(0, 2, 6, 8)
        setup.AddGrowableCol(1, 1)

        def row(label, widget):
            setup.Add(wx.StaticText(panel, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            setup.Add(widget, 1, wx.EXPAND)

        self.ip = wx.ComboBox(panel, choices=discover_ips(), style=wx.CB_DROPDOWN)
        if self.ip.GetCount():
            self.ip.SetSelection(0)
        row("PC LAN IP", self.ip)

        self.package = wx.DirPickerCtrl(
            panel, message="kaiHEN package folder (the one containing bootstrap.bin and sdcard/)")
        row("kaiHEN package", self.package)
        row("", wx.StaticText(panel, label="Leave empty to use the latest downloaded kaiHEN release."))

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.start_btn = wx.Button(panel, label="Start")
        self.stop_btn = wx.Button(panel, label="Stop")
        self.stop_btn.Disable()
        self.start_btn.Bind(wx.EVT_BUTTON, self.on_start)
        self.stop_btn.Bind(wx.EVT_BUTTON, self.on_stop)
        btn_sizer.Add(self.start_btn, 0, wx.RIGHT, 6)
        btn_sizer.Add(self.stop_btn, 0)
        row("", btn_sizer)
        sizer.Add(setup, 0, wx.EXPAND | wx.ALL, 8)

        self.state_txt = wx.StaticText(panel, label="Status: idle")
        sizer.Add(self.state_txt, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.progress = wx.Gauge(panel, range=4, style=wx.GA_HORIZONTAL)
        sizer.Add(self.progress, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.status_txt = wx.StaticText(panel, label="Idle")
        sizer.Add(self.status_txt, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        bold = wx.StaticText(panel).GetFont()
        bold.SetWeight(wx.FONTWEIGHT_BOLD)
        adv_label = wx.StaticText(panel, label="Advanced")
        adv_label.SetFont(bold)
        sizer.Add(adv_label, 0, wx.LEFT | wx.TOP, 8)
        adv_sizer = wx.BoxSizer(wx.VERTICAL)
        arity_sizer = wx.BoxSizer(wx.HORIZONTAL)
        arity_sizer.Add(wx.StaticText(panel, label="BASIC arity:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.arity_ctrl = wx.ComboBox(panel, choices=ARITY_CHOICES, style=wx.CB_READONLY, size=(80, -1))
        self.arity_ctrl.SetValue(str(self.basic_arity))
        arity_sizer.Add(self.arity_ctrl, 0)
        adv_sizer.Add(arity_sizer, 0, wx.ALL, 4)
        self.keep_runs_cb = wx.CheckBox(panel, label="Keep run folders after successful runs (failed runs are always kept)")
        adv_sizer.Add(self.keep_runs_cb, 0, wx.ALL, 4)
        sizer.Add(adv_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        log_label = wx.StaticText(panel, label="Log")
        log_label.SetFont(bold)
        sizer.Add(log_label, 0, wx.LEFT | wx.TOP, 8)
        self.log_box = wx.TextCtrl(
            panel,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP | wx.HSCROLL,
        )
        self.log_box.SetFont(wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        sizer.Add(self.log_box, 1, wx.EXPAND | wx.ALL, 8)

        panel.SetSizer(sizer)

    def append_log(self, stream, text):
        line = text.rstrip("\r\n")
        prefix = "" if stream in ("stdout", "system") else f"[{stream}] "
        self.log_box.AppendText(prefix + line + "\n")
        self.status_txt.SetLabel(line)

        m = re.match(r"\s*([0-4])/4\b", line)
        if m:
            self.progress.SetValue(int(m.group(1)))
        m = re.match(r"Run folder:\s*(.+)", line)
        if m:
            self.run_dir = m.group(1).strip()
            self.show_popup()

        part = line.strip()
        if is_command_line(part) and part not in self.instructions:
            self.instructions.append(part)
            if self.popup_text is not None:
                self.popup_text.AppendText(part + "\n")

    def show_popup(self):
        if self.popup is not None:
            self.popup.Raise()
            return
        dlg = wx.Dialog(self, title="SmileBASIC commands", size=(600, 400))
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(dlg, label="Enter these in SmileBASIC Direct mode, one at a time:"), 0, wx.ALL, 8)
        txt = wx.TextCtrl(dlg, style=wx.TE_MULTILINE | wx.TE_READONLY)
        txt.AppendText(LOAD_COMMAND + "\n")
        for line in self.instructions:
            txt.AppendText(line + "\n")
        sizer.Add(txt, 1, wx.EXPAND | wx.ALL, 8)
        self.popup_status = wx.StaticText(dlg, label="Waiting for the Switch 2 to connect...")
        sizer.Add(self.popup_status, 0, wx.ALL, 8)
        close = wx.Button(dlg, wx.ID_CLOSE, "Close")
        close.Bind(wx.EVT_BUTTON, lambda e: self.close_popup())
        sizer.Add(close, 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        dlg.SetSizer(sizer)
        dlg.Bind(wx.EVT_CLOSE, self.on_popup_close)
        self.popup = dlg
        self.popup_text = txt
        dlg.Show()

    def close_popup(self):
        if self.popup is not None:
            self.popup.Destroy()
        self.on_popup_close(None)

    def on_popup_close(self, event):
        self.popup = None
        self.popup_text = None
        self.popup_status = None
        if event is not None:
            event.Skip()

    def on_rpc_connected(self):
        if self.popup_status is not None:
            self.popup_status.SetLabel("Connected.")
        self.state_txt.SetLabel("Status: running")

    def ensure_kaihen(self):
        INSTALL_DIR.mkdir(parents=True, exist_ok=True)
        vfile = INSTALL_DIR / "version.txt"
        installed = vfile.read_text().strip() if vfile.exists() else None
        have_bootstrap = (INSTALL_DIR / "bootstrap.bin").exists()

        latest_tag = None
        asset_url = None
        try:
            self.log_from_thread("system", "Checking latest kaiHEN release...")
            req = urllib.request.Request(GITHUB_API, headers={"User-Agent": "kaiHEN-launcher"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode())
            latest_tag = data.get("tag_name")
            for asset in data.get("assets", []):
                name = asset.get("name", "")
                if name.startswith("kaiHEN-") and name.endswith(".zip"):
                    asset_url = asset.get("browser_download_url")
                    break
        except Exception as e:
            self.log_from_thread("stderr", f"Could not check updates: {e}")

        if have_bootstrap and (not latest_tag or latest_tag == installed):
            self.log_from_thread("system", f"kaiHEN {installed} already installed.")
            return INSTALL_DIR
        if not asset_url:
            if have_bootstrap:
                self.log_from_thread("system", "No network; using installed kaiHEN.")
                return INSTALL_DIR
            raise RuntimeError("No kaiHEN installed and could not download one.")

        self.log_from_thread("system", f"Downloading kaiHEN {latest_tag}...")
        for child in INSTALL_DIR.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        try:
            urllib.request.urlretrieve(asset_url, tmp)
            self.log_from_thread("system", "Extracting...")
            with zipfile.ZipFile(tmp) as z:
                z.extractall(INSTALL_DIR)
            # Some releases wrap everything in one folder; hoist it.
            if not (INSTALL_DIR / "bootstrap.bin").exists():
                for sub in INSTALL_DIR.iterdir():
                    if sub.is_dir() and (sub / "bootstrap.bin").exists():
                        for item in sub.iterdir():
                            shutil.move(str(item), str(INSTALL_DIR / item.name))
                        sub.rmdir()
                        break
            if latest_tag:
                vfile.write_text(latest_tag)
            self.log_from_thread("system", f"kaiHEN {latest_tag} ready.")
        finally:
            os.remove(tmp)
        return INSTALL_DIR

    def log_from_thread(self, stream, text):
        wx.CallAfter(self.append_log, stream, text)

    def on_start(self, _):
        if self.proc is not None and self.proc.poll() is None:
            wx.MessageBox("A run is already in progress.", "Busy", wx.OK | wx.ICON_WARNING)
            return
        ip = self.ip.GetValue().strip()
        if not ip:
            wx.MessageBox("Enter the PC LAN IP the Switch can reach.", "Missing IP", wx.OK | wx.ICON_WARNING)
            return
        self.start_btn.Disable()
        self.progress.SetValue(0)
        self.status_txt.SetLabel("Starting...")
        self.log_box.Clear()
        self.run_dir = None
        self.instructions = []
        self.close_popup()
        arity = int(self.arity_ctrl.GetValue())
        custom_package = self.package.GetPath().strip()

        def worker():
            try:
                if custom_package:
                    pkg_dir = Path(custom_package)
                    if not (pkg_dir / "bootstrap.bin").is_file() or not (pkg_dir / "sdcard").is_dir():
                        raise RuntimeError(f"{pkg_dir} is not a kaiHEN package (needs bootstrap.bin and sdcard/).")
                else:
                    self.log_from_thread("system", "Checking kaiHEN installation...")
                    pkg_dir = self.ensure_kaihen()
                self.log_from_thread("system", f"Using kaiHEN at {pkg_dir}")
                env = dict(os.environ, NS2_BASIC_ARITY=str(arity))
                cmd = ["node", str(ROOT / "hen.cjs"), "--dir", str(pkg_dir), ip]
                kwargs = dict(cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                              bufsize=1, env=env)
                if sys.platform == "win32":
                    kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
                self.proc = subprocess.Popen(cmd, **kwargs)
                wx.CallAfter(self.stop_btn.Enable)
                wx.CallAfter(self.state_txt.SetLabel, "Status: running")
                for pipe, stream in ((self.proc.stdout, "stdout"), (self.proc.stderr, "stderr")):
                    threading.Thread(target=self._pump, args=(pipe, stream), daemon=True).start()
                threading.Thread(target=self._watch_rpc, args=(self.proc,), daemon=True).start()
                threading.Thread(target=self._wait_exit, args=(self.proc,), daemon=True).start()
            except Exception as e:
                self.log_from_thread("stderr", str(e))
                wx.CallAfter(self.start_btn.Enable)
                wx.CallAfter(self.stop_btn.Disable)

        threading.Thread(target=worker, daemon=True).start()

    def _pump(self, pipe, stream):
        try:
            for line in pipe:
                wx.CallAfter(self.append_log, stream, line)
        finally:
            pipe.close()

    def _watch_rpc(self, proc):
        while proc.poll() is None:
            run = self.run_dir
            if run and (Path(run) / "connection.json").exists():
                wx.CallAfter(self.on_rpc_connected)
                return
            time.sleep(1)

    def _wait_exit(self, proc):
        rc = proc.wait()
        wx.CallAfter(self.on_proc_exit, rc)

    def on_proc_exit(self, rc):
        self.close_popup()
        self.append_log("system", f"Process exited (code={rc}).")
        # The README asks users to keep failed runs' logs, so only a clean exit
        # deletes the run folder (and only when the user did not ask to keep it).
        if self.run_dir and rc == 0 and not self.keep_runs_cb.IsChecked():
            shutil.rmtree(self.run_dir, ignore_errors=True)
            self.append_log("system", f"Deleted run folder: {self.run_dir}")
        elif self.run_dir:
            self.append_log("system", f"Kept run folder for diagnostics: {self.run_dir}")
        self.proc = None
        self.start_btn.Enable()
        self.stop_btn.Disable()
        self.state_txt.SetLabel("Status: exited")

    def on_stop(self, _):
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()

        def escalate():
            time.sleep(3)
            if proc.poll() is None:
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    proc.kill()

        threading.Thread(target=escalate, daemon=True).start()

    def on_close(self, event):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
        event.Skip()


def parse_arity(argv):
    arity = DEFAULT_ARITY
    for i, arg in enumerate(argv):
        value = None
        if arg in ("--arity", "--basic-arity") and i + 1 < len(argv):
            value = argv[i + 1]
        elif arg.startswith(("--arity=", "--basic-arity=")):
            value = arg.split("=", 1)[1]
        if value is not None and value.isdigit() and int(value) in (5, 9):
            arity = int(value)
    return arity


def main():
    app = wx.App(False)
    frame = MainFrame(parse_arity(sys.argv[1:]))
    frame.Show()
    app.MainLoop()


if __name__ == "__main__":
    main()
