#!/usr/bin/env python3
import os
import re
import shutil
import json
import zipfile
import tempfile
import urllib.request
import sys
from pathlib import Path
import socket
import subprocess
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INSTALL_DIR = Path.cwd() / "kaihen"
GITHUB_API = "https://api.github.com/repos/ouncebrew/kaihen/releases/latest"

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
            if ":" in ip:
                continue
            if ip.startswith("127.") or ip.startswith("169.254."):
                continue
            ips.add(ip)
    except Exception:
        pass
    # Best-effort: default route source IP
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if not ip.startswith("127."):
            ips.add(ip)
    except Exception:
        pass
    return sorted(ips)


class MainFrame(wx.Frame):
    def __init__(self, basic_arity=5):
        self.basic_arity = basic_arity
        self.keep_run_folders = False
        super().__init__(None, title="kaiHEN launcher", size=(920, 720))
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

        # Top setup area
        setup = wx.FlexGridSizer(0, 2, 6, 8)
        setup.AddGrowableCol(1, 1)

        def row(label, widget):
            setup.Add(wx.StaticText(panel, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            setup.Add(widget, 1, wx.EXPAND)

        self.ip = wx.ComboBox(panel, choices=discover_ips(), style=wx.CB_DROPDOWN)
        if self.ip.GetCount():
            self.ip.SetSelection(0)
        row("PC LAN IP", self.ip)

        pass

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

        # State line
        state_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.state_txt = wx.StaticText(panel, label="Status: idle")
        state_sizer.Add(self.state_txt, 0, wx.RIGHT, 12)
        sizer.Add(state_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Progress
        self.progress = wx.Gauge(panel, range=4, style=wx.GA_HORIZONTAL)
        sizer.Add(self.progress, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.status_txt = wx.StaticText(panel, label="Idle")
        sizer.Add(self.status_txt, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Advanced settings
        adv_label = wx.StaticText(panel, label="Advanced")
        font = adv_label.GetFont()
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        adv_label.SetFont(font)
        sizer.Add(adv_label, 0, wx.LEFT | wx.TOP, 8)
        adv_sizer = wx.BoxSizer(wx.VERTICAL)
        arity_sizer = wx.BoxSizer(wx.HORIZONTAL)
        arity_sizer.Add(wx.StaticText(panel, label="BASIC arity:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.arity_ctrl = wx.TextCtrl(panel, value=str(self.basic_arity), size=(60, -1))
        arity_sizer.Add(self.arity_ctrl, 0, wx.RIGHT, 12)
        adv_sizer.Add(arity_sizer, 0, wx.ALL, 4)
        self.keep_runs_cb = wx.CheckBox(panel, label="Keep run folders (otherwise deleted after run)")
        self.keep_runs_cb.SetValue(self.keep_run_folders)
        adv_sizer.Add(self.keep_runs_cb, 0, wx.ALL, 4)
        self.wsl_cb = wx.CheckBox(panel, label="Use WSL (Windows)")
        self.wsl_cb.SetValue(sys.platform == "win32")
        adv_sizer.Add(self.wsl_cb, 0, wx.ALL, 4)
        distro_sizer = wx.BoxSizer(wx.HORIZONTAL)
        distro_sizer.Add(wx.StaticText(panel, label="WSL distro:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.distro_cb = wx.ComboBox(panel, choices=["archlinux", "Ubuntu", "Debian", "kali-linux"], style=wx.CB_DROPDOWN)
        self.distro_cb.SetValue("archlinux")
        distro_sizer.Add(self.distro_cb, 0)
        adv_sizer.Add(distro_sizer, 0, wx.ALL, 4)
        sizer.Add(adv_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        log_label = wx.StaticText(panel, label="Log")
        log_label.SetFont(font)
        sizer.Add(log_label, 0, wx.LEFT | wx.TOP, 8)
        self.log_box = wx.TextCtrl(
            panel,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP | wx.HSCROLL,
        )
        mono = wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        self.log_box.SetFont(mono)
        sizer.Add(self.log_box, 1, wx.EXPAND | wx.ALL, 8)

        panel.SetSizer(sizer)

    def append_log(self, stream, text):
        line = text.rstrip("\n")
        if hasattr(self, "log_box") and self.log_box:
            prefix = "" if stream == "stdout" else f"[{stream}] "
            try:
                self.log_box.AppendText(prefix + line + "\n")
            except Exception:
                pass
        try:
            self.status_txt.SetLabel(text)
        except Exception:
            pass
        m = re.search(r"(\d)\s*/\s*4", text)
        if m:
            try:
                n = int(m.group(1))
                if 0 <= n <= 4:
                    try:
                        self.progress.SetValue(n)
                    except Exception:
                        pass
            except ValueError:
                pass
        m2 = re.search(r"Run folder:\s*(.+)", text)
        if m2:
            self.run_dir = m2.group(1).strip()

        for part in text.replace("\\\\n", "\n").split("\n"):
            part = part.strip()
            if not part or "Run folder" in part:
                continue
            keys = ("RUN", "REMOVE", "LOAD", "V=START", "Waiting for", "HEN PID", "HEN launch completed", "Out of memory", "Direct mode")
            if any(k in part for k in keys):
                if part not in self.instructions:
                    self.instructions.append(part)
                    if self.popup_text is not None:
                        try:
                            self.popup_text.AppendText(part + "\n")
                        except Exception:
                            pass
        if "Run folder:" in text:
            self.show_popup()

    def show_popup(self):
        if self.popup is not None:
            try:
                self.popup.Raise()
            except Exception:
                pass
            return
        dlg = wx.Dialog(self, title="SmileBASIC commands", size=(600, 400))
        sizer = wx.BoxSizer(wx.VERTICAL)
        info = wx.StaticText(dlg, label="Enter these in SmileBASIC Direct mode:")
        sizer.Add(info, 0, wx.ALL, 8)
        txt = wx.TextCtrl(dlg, style=wx.TE_MULTILINE | wx.TE_READONLY)
        for line in self.instructions:
            txt.AppendText(line + "\n")
        sizer.Add(txt, 1, wx.EXPAND | wx.ALL, 8)
        self.popup_status = wx.StaticText(dlg, label="Waiting for RPC to connect...")
        sizer.Add(self.popup_status, 0, wx.ALL, 8)
        close = wx.Button(dlg, wx.ID_CLOSE, "Close")
        close.Bind(wx.EVT_BUTTON, lambda e: dlg.Destroy())
        sizer.Add(close, 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        dlg.SetSizer(sizer)
        dlg.Bind(wx.EVT_CLOSE, self.on_popup_close)
        self.popup = dlg
        self.popup_text = txt
        dlg.Show()

    def on_popup_close(self, event):
        self.popup = None
        self.popup_text = None
        self.popup_status = None
        event.Skip()

    def on_rpc_connected(self):
        if self.popup_status is not None:
            self.popup_status.SetLabel("RPC connected.")

        self.state_txt.SetLabel(f"Status: {'running' if self.proc and self.proc.poll() is None else ('exited' if self.proc else 'idle')}")

    def to_wsl_path(self, p):
        # Convert Windows path to WSL /mnt path
        p = str(p).replace("\\", "/")
        if len(p) >= 2 and p[1] == ":":
            drive = p[0].lower()
            rest = p[2:]
            if rest.startswith("/"):
                rest = rest[1:]
            return f"/mnt/{drive}/{rest}"
        return p

    def ensure_kaihen(self):
        INSTALL_DIR.mkdir(parents=True, exist_ok=True)
        installed = None
        vfile = INSTALL_DIR / "version.txt"
        if vfile.exists():
            installed = vfile.read_text().strip()
        # Check latest
        latest_tag = None
        asset_url = None
        try:
            wx.CallAfter(self.append_log, "system", "Checking latest kaiHEN release...")
            req = urllib.request.Request(GITHUB_API, headers={"User-Agent": "kaiHEN-launcher"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode())
            latest_tag = data.get("tag_name")
            for a in data.get("assets", []):
                name = a.get("name", "")
                if name.startswith("kaiHEN-") and name.endswith(".zip"):
                    asset_url = a.get("browser_download_url")
                    break
        except Exception as e:
            wx.CallAfter(self.append_log, "stderr", f"Could not check updates: {e}")
        # Decide
        need = (not (INSTALL_DIR / "bootstrap.bin").exists()) or (latest_tag and latest_tag != installed)
        if not need:
            wx.CallAfter(self.append_log, "system", f"kaiHEN {installed} already installed.")
            return INSTALL_DIR
        if not asset_url:
            if (INSTALL_DIR / "bootstrap.bin").exists():
                wx.CallAfter(self.append_log, "system", "No network; using installed kaiHEN.")
                return INSTALL_DIR
            raise RuntimeError("No kaiHEN installed and could not download.")
        wx.CallAfter(self.append_log, "system", f"Downloading kaiHEN {latest_tag}...")
        # Clean install dir
        for child in INSTALL_DIR.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                try:
                    child.unlink()
                except Exception:
                    pass
        fd, tmp = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        try:
            urllib.request.urlretrieve(asset_url, tmp)
            wx.CallAfter(self.append_log, "system", "Extracting...")
            with zipfile.ZipFile(tmp) as z:
                z.extractall(INSTALL_DIR)
            # If extracted into a single subdir, flatten? Check bootstrap.bin
            if not (INSTALL_DIR / "bootstrap.bin").exists():
                # find
                for sub in INSTALL_DIR.iterdir():
                    if sub.is_dir() and (sub / "bootstrap.bin").exists():
                        for item in sub.iterdir():
                            shutil.move(str(item), str(INSTALL_DIR / item.name))
                        sub.rmdir()
                        break
            if latest_tag:
                vfile.write_text(latest_tag)
            wx.CallAfter(self.append_log, "system", f"kaiHEN {latest_tag} ready.")
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
        return INSTALL_DIR

    def on_start(self, _):
        if self.proc is not None and self.proc.poll() is None:
            wx.MessageBox("A process is already running.", "Busy", wx.OK | wx.ICON_WARNING)
            return
        self.start_btn.Disable()
        self.progress.SetValue(0)
        self.status_txt.SetLabel("Starting...")
        if hasattr(self, "log_box") and self.log_box:
            self.log_box.Clear()
        self.run_dir = None
        self.instructions = []
        if self.popup is not None:
            try:
                self.popup.Destroy()
            except Exception:
                pass
            self.popup = None
            self.popup_text = None
            self.popup_status = None

        def worker():
            try:
                ip = self.ip.GetValue().strip()
                try:
                    arity = int(self.arity_ctrl.GetValue().strip())
                except ValueError:
                    arity = self.basic_arity
                self.keep_run_folders = self.keep_runs_cb.IsChecked()
                env = os.environ.copy()
                env["NS2_BASIC_ARITY"] = str(arity)

                wx.CallAfter(self.append_log, "system", "Checking kaiHEN installation...")
                pkg_dir = self.ensure_kaihen()
                wx.CallAfter(self.append_log, "system", f"Using kaiHEN at {pkg_dir}")

                use_wsl = self.wsl_cb.IsChecked() and sys.platform == "win32"
                if use_wsl:
                    distro = self.distro_cb.GetValue().strip() or "archlinux"
                    wsl_root = self.to_wsl_path(ROOT)
                    wsl_pkg = self.to_wsl_path(pkg_dir)
                    cmd = ["wsl", "-d", distro, "node", f"{wsl_root}/hen.cjs", "--dir", wsl_pkg]
                    if ip:
                        cmd.append(ip)
                else:
                    cmd = ["node", str(ROOT / "hen.cjs"), "--dir", str(pkg_dir)]
                    if ip:
                        cmd.append(ip)
                kwargs = dict(cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, bufsize=1, env=env)
                if sys.platform == "win32":
                    kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
                self.proc = subprocess.Popen(cmd, **kwargs)
                wx.CallAfter(self.stop_btn.Enable)
                wx.CallAfter(self.state_txt.SetLabel, "Status: running")

                def reader(pipe, stream):
                    try:
                        for line in iter(pipe.readline, ""):
                            if line == "":
                                break
                            wx.CallAfter(self.append_log, stream, line.rstrip("\\n"))
                    finally:
                        pipe.close()

                threading.Thread(target=reader, args=(self.proc.stdout, "stdout"), daemon=True).start()
                threading.Thread(target=reader, args=(self.proc.stderr, "stderr"), daemon=True).start()

                def wait_rpc():
                    import time
                    while self.proc is not None and self.proc.poll() is None:
                        rd = self.run_dir
                        if rd and (Path(rd) / "connection.json").exists():
                            wx.CallAfter(self.on_rpc_connected)
                            return
                        time.sleep(1)
                threading.Thread(target=wait_rpc, daemon=True).start()

                def waiter():
                    rc = self.proc.wait()
                    wx.CallAfter(self.on_proc_exit, rc)
                threading.Thread(target=waiter, daemon=True).start()
            except Exception as e:
                wx.CallAfter(self.append_log, "stderr", str(e))
                wx.CallAfter(self.start_btn.Enable)
                wx.CallAfter(self.stop_btn.Disable)

        threading.Thread(target=worker, daemon=True).start()

    def on_proc_exit(self, rc):
        if self.popup is not None:
            try:
                self.popup.Destroy()
            except Exception:
                pass
            self.popup = None
            self.popup_text = None
            self.popup_status = None
        self.append_log("system", f"Process exited (code={rc}).")
        if not self.keep_run_folders and self.run_dir:
            try:
                shutil.rmtree(self.run_dir, ignore_errors=True)
                self.append_log("system", f"Deleted run folder: {self.run_dir}")
            except Exception as e:
                self.append_log("stderr", f"Could not delete run folder: {e}")
        self.start_btn.Enable()
        self.stop_btn.Disable()
        self.state_txt.SetLabel("Status: exited")

    def on_stop(self, _):
        if self.proc is None:
            return
        try:
            self.proc.terminate()
        except Exception:
            pass
        # Escalate
        def escalate():
            import time
            time.sleep(3)
            if self.proc is not None and self.proc.poll() is None:
                try:
                    if sys.platform == "win32":
                        subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    else:
                        self.proc.kill()
                except Exception:
                    pass
        threading.Thread(target=escalate, daemon=True).start()

    def on_close(self, event):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass
        event.Skip()


def parse_arity(argv):
    arity = 5
    i = 0
    while i < len(argv):
        if argv[i] in ("--arity", "--basic-arity") and i + 1 < len(argv):
            try:
                arity = int(argv[i + 1])
            except ValueError:
                pass
            i += 2
            continue
        if argv[i].startswith("--arity=") or argv[i].startswith("--basic-arity="):
            try:
                arity = int(argv[i].split("=", 1)[1])
            except ValueError:
                pass
        i += 1
    return arity

def main():
    app = wx.App(False)
    frame = MainFrame(parse_arity(sys.argv[1:]))
    frame.Show()
    app.MainLoop()


if __name__ == "__main__":
    main()
