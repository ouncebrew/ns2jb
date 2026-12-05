# ns2jb

A semi-untethered jailbreak for the Switch 2.
Piracy is not supported.

# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

# THERE HAVE BEEN REPORTS OF **BRICKS**. THUS, WHENEVER REBOOTING/POWERING OFF YOUR CONSOLE, ALWAYS HARD REBOOT, INCLUDING BETWEEN ATTEMPTS. DO NOT CLOSE THE GAME AFTER A FAILED ATTEMPT, HARD REBOOT BY HOLDING POWER FOR 12S

## GUI
NS2JB has a GUI now!

## Load kaiHEN改変
Use the GUI or follow the manual steps

Note: You need an SD card plugged in for kaiHEN改変, either formatted FAT32 or EXFAT.
Both regular microSD cards (press home on the popup to ignore it) and microSD Express cards work, but SD Express cards are reccomended due to the lack of nags and superior transfer speeds

You are not required to move any files to your SD card.

If you are using Windows, WSL is required

1. Download a release from [kaiHEN](https://github.com/ouncebrew/kaihen) and
   unzip it on your computer. Pass `--dir` the extracted directory that
   directly contains `bootstrap.bin` and `sdcard/`. Everything under
   `sdcard/` is copied to the SD card at the same path, and RO is read from
   `sdcard/kaihen/bin/ro/main`. Releases up to 20261123 have RO at `ro/main`
   instead, and releases before 20261123 have no `sdcard/` folder; their
   files are copied as before. When a release has OunceShell at
   `switch/ounceshell/ounceshell.nro`, the older `switch/ounceshell.nro` is
   deleted from the card; OunceShell's settings in `switch/ounceshell/` stay.
2. Complete the [one-time SmileBASIC setup](#one-time-setup), then open
   SmileBASIC and enter Direct mode. Leave it open.
3. From this `ns2jb` directory, run:

   ```sh
   node hen.cjs --dir /path/to/extracted/kaihen
   ```

   If the computer has multiple network addresses, add the IP address the
   Switch can reach after the directory path. Follow the printed SmileBASIC
   instructions, including `LOAD`, `RUN`, `REMOVE`, and `V=START(...)`.
4. Wait for `HEN launch completed!` and the HEN PID before leaving SmileBASIC.
   Press HOME and close SmileBASIC normally.
5. Hold **R** while opening a native Switch 2 game. On a fresh setup, the
   first launch captures the game's policy and opens the game normally.
   Close the game from HOME, then hold **R** and launch it a second time to
   open hbmenu. If a game policy was already saved, hbmenu may open on the
   first R-held launch.

You need **SmileBASIC 4.4.9 (or the unpatched 4.4.6 demo)***, **system software 23.0.1 (23.0.0 also works)**, **Node.js 22+**, **WSL if using Windows** and **No Ultranag**, alongside 20MB of free space in your smilebasic save
The computer and console must be on the same reachable network. Ethernet has the most recorded
successful runs; acquisition has also been tested over Wi-Fi.

Notes:

- Wi-Fi acquisition is timing-sensitive and can fail on a particular run or
  console even when the host and console can reach each other.
- Keep the game on internal storage of the console, not SD.
- FS exploit is still very unstable. At best you might get a 20% success rate.

## One-time setup

In SmileBASIC’s **Make a Program**, enter `bootstrap.bas` into slot 0 and save it
as `NS2`. A USB keyboard helps. The ZIP is a computer package, not a SmileBASIC
import file; there is no published download key.

For the demo version, you have to use code to save the file in direct mode:

```basic
PRGEDIT 0:C$="":FOR I=0 TO PRGSIZE(0)-1:C$=C$+PRGGET$() :NEXT:SAVEV "TXT:NS2",C$
```

## Run

1. Restart the console, open SmileBASIC, and enter Direct mode.
2. On the computer, open a terminal in the extracted folder and run:

   ```sh
   node run.cjs
   ```

   If asked, select the computer address reachable by the console. You can also
   supply it directly: `node run.cjs 192.168.1.10`. The connection uses port 39380.
3. In SmileBASIC, load the saved program and enter these commands separately:

   ```basic
   LOAD "TXT:NS2"
   RUN
   REMOVE NSR,&H60000000,&H3FFFFFFF
   ```

   Confirm the load. The **Out of memory** message from `REMOVE` is expected.
   Then enter the **`V=START(...)`** line printed by the computer.

   If SmileBASIC says **Wrong number of arguments**, your saved `NS2` may be
   the older nine-argument bootstrap. Use the second `V=START(...)` line the
   computer prints: it has the same port and four IP numbers, followed by
   `,0,0,0,0`. Do **not** repeat `RUN` or `REMOVE`; enter just that replacement
   `START` command while the computer is still waiting. The `bootstrap.bas`
   supplied with this repo uses the normal five-argument form, so alternatively
   you can rewrite the bootstrap.

Keep SmileBASIC open and the computer awake until **FS execution verified**.
Restart the console when finished; that also restores the original RO process.
This demo does not install custom firmware or persistence.

## Optional held RPC

To keep the same SmileBASIC-backed RPC available after the 4/4 checks, start a
fresh run with `node run.cjs --rpc [computer-IP]`. If you use the local keyboard
launcher, run `./connect-upstream.sh --rpc [computer-IP]` from its parent folder.
The normal run still closes its RPC after verification.

Once 4/4 is verified, the runner prints its `runs/switch2-*` folder and stays
open. In this mode it keeps both the SmileBASIC RPC and the existing FS memory
endpoint alive; it does not retire the FS worker after verification. The FS
instruction changes have already been restored, and the temporary RO donor
files have been cleaned up. In another terminal, check the connection with:

```sh
node rpc.cjs runs/switch2-RUNID status
```

The client also accepts one JSON bridge request, for example
`node rpc.cjs runs/switch2-RUNID '{"command":"query","address":4294967296}'`.
This is the existing native RPC, not a new process or unrestricted FS API.
It can read or change live process memory; incorrect calls can crash the app or
console. Requests are serialized, and a timed-out native request must not be
replayed because its outcome is uncertain. The bridge listens only on the PC's
loopback interface; it has no authentication, so use a trusted PC and stop it
when finished.

Keep SmileBASIC open. This RPC does **not** survive fully closing the app or a
console restart. Press Ctrl-C in the runner terminal when finished; only then
does the runner retire the FS endpoint and close the bridge and console
connection. A disconnect also ends the held run and attempts cleanup. A failed
or interrupted cleanup may require a console restart. Tools that use the FS
endpoint must finish their requests before the held run is stopped.

If acquisition fails before HEN is loaded, keep the `runs` folder, close and
reopen SmileBASIC, and retry on the same console boot. Enter `REMOVE` only
once per application process. Restart the console if the UI or process cannot
be closed normally, or if an already loaded HEN must be replaced. Logs and
temporary memory captures stay in `runs`; they are not part of the
distributable.

## GUI

A native window GUI is included (`gui.py`, wxPython). It drives the same Node.js
backend (`run.cjs` / `hen.cjs`) and shows live logs, SmileBASIC commands, and
the held RPC client.

Requirements: Python 3 with `wxPython` (`pip install wxPython`) and Node.js 22+.

Launch (no console window):

```sh
pythonw gui.pyw
```

or double-click `start-gui.bat` on Windows. Optional: `--arity 9` (default 5).
The GUI lets you pick the PC LAN IP, select the kaiHEN package directory, and
send RPC commands.

## Code

`run.cjs` is the host entrypoint. `engine/switch2/pipeline.cjs` contains the fixed
launch sequence; `engine/switch2/process/fs-execute.cjs` contains the FS demo.
The native helper and its source are in `engine/switch2/ro/payload/`.
Developers can reproduce it with Zig 0.15.2:
`node engine/build-payload.cjs --check --zig /path/to/zig`.
