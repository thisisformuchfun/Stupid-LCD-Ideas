"""LCDs On Everything on YouTube (Meatbag Labs): streams the broadcast view through OBS Studio.

The broadcast view is the live dashboard at http://127.0.0.1:8765/?broadcast=1 : the same show friends get on the shared
link, at 1920x1080, without buttons, viewer names or links, with the small print along the bottom and the sound on.

  start_broadcast.bat    First run: adds a profile and a scene collection named "LCDs On Everything" to OBS, then opens OBS
                         so you can paste your YouTube stream key (Settings, Stream, Use Stream Key). Every run after that:
                         starts OBS streaming, minimized to the tray.
  stop_broadcast.bat     Stops the stream by closing OBS.
  python run.py broadcast --bc status          what is set up, and whether OBS is running
  python run.py broadcast --bc setup           only add the profile and scene and open OBS
  python run.py broadcast --bc autostart-on    start streaming at every Windows logon (autostart-off removes it)

The stream key never passes through this code. You type it into OBS and OBS keeps it; this module only checks that one is set.
Existing OBS profiles, scenes and settings are never changed: files are only added, and only when they are missing.
Optional settings, under broadcast: in config.yaml: obs_path, bitrate (kbps, 6000), fps (30), encoder (nvenc), sound (true).
Log: out\\broadcast.log
"""
import json, os, subprocess, time
from .util import cfg, out, ROOT

NAME = "LCDs On Everything"            # the OBS profile, scene collection and scene all carry this name
SLUG = "LCDs_On_Everything"            # file and folder name inside OBS's settings folder
SOURCE = "Live view"
NOWIN = 0x08000000                     # CREATE_NO_WINDOW
STARTUP_FILE = "LCDs On Everything broadcast.bat"


def conf():
    return cfg().get("broadcast") or {}


def say(msg):
    print(msg)
    try:
        with open(out("broadcast.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def view_url():
    from . import dash
    return dash.url() + "?broadcast=1" + ("" if conf().get("sound", True) else "&sound=0")


# ---------------- where OBS lives ----------------
def obs_exe():
    c = conf().get("obs_path")
    if c and os.path.isfile(c):
        return c
    for v in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        p = os.path.join(os.environ.get(v) or "", "obs-studio", "bin", "64bit", "obs64.exe")
        if os.path.isfile(p):
            return p
    return None


def obs_version(exe):
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-Item -LiteralPath '%s').VersionInfo.ProductVersion" % exe.replace("'", "''")],
                           capture_output=True, text=True, timeout=20, creationflags=NOWIN)
        return r.stdout.strip() or "?"
    except Exception:
        return "?"


def obs_running():
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/NH"], capture_output=True, text=True, timeout=15, creationflags=NOWIN)
        return "obs64.exe" in r.stdout.lower()
    except Exception:
        return False


def obs_home():
    return os.path.join(os.environ.get("APPDATA") or "", "obs-studio", "basic")


def profile_dir():
    return os.path.join(obs_home(), "profiles", SLUG)


def scene_file():
    return os.path.join(obs_home(), "scenes", SLUG + ".json")


# ---------------- what gets added to OBS ----------------
def profile_ini():
    c = conf()
    return ("[General]\nName=%s\n\n"
            "[Video]\nBaseCX=1920\nBaseCY=1080\nOutputCX=1920\nOutputCY=1080\nFPSType=0\nFPSCommon=%d\n\n"
            "[Output]\nMode=Simple\nReconnect=true\nRetryDelay=10\nMaxRetries=1000\n\n"
            "[SimpleOutput]\nVBitrate=%d\nABitrate=160\nStreamEncoder=%s\n"
            % (NAME, int(c.get("fps", 30)), int(c.get("bitrate", 6000)), str(c.get("encoder", "nvenc"))))


def service_json():
    """YouTube over RTMPS with an empty key: the key is pasted in OBS, never here."""
    return {"type": "rtmp_common", "settings": {"service": "YouTube - RTMPS", "server": "rtmps://a.rtmps.youtube.com:443/live2", "key": "", "bwtest": False}}


def scene_collection():
    """One scene with one browser source filling the 1920x1080 canvas. The page's sound goes to the stream only
    (reroute_audio), so nothing else playing on the PC is broadcast: there is no desktop audio or microphone in this scene."""
    item = {"name": SOURCE, "id": 1, "visible": True, "locked": True, "rot": 0.0, "align": 5, "pos": {"x": 0.0, "y": 0.0}, "scale": {"x": 1.0, "y": 1.0},
            "bounds_type": 0, "bounds_align": 0, "bounds": {"x": 0.0, "y": 0.0}, "crop_left": 0, "crop_top": 0, "crop_right": 0, "crop_bottom": 0,
            "scale_filter": "disable", "blend_method": "default", "blend_type": "normal", "group_item_backup": False, "private_settings": {}}
    return {
        "name": NAME, "current_scene": NAME, "current_program_scene": NAME, "scene_order": [{"name": NAME}],
        "sources": [
            {"id": "browser_source", "versioned_id": "browser_source", "name": SOURCE, "enabled": True, "muted": False, "volume": 1.0, "balance": 0.5, "mixers": 255,
             "settings": {"url": view_url(), "width": 1920, "height": 1080, "fps_custom": True, "fps": int(conf().get("fps", 30)),
                          "reroute_audio": True, "shutdown": False, "restart_when_active": False, "css": ""}},
            {"id": "scene", "versioned_id": "scene", "name": NAME, "enabled": True, "mixers": 0,
             "settings": {"id_counter": 1, "custom_size": False, "items": [item]}},
        ],
        "groups": [],
    }


def install():
    """Add the profile and the scene collection to OBS when they are missing. Nothing that exists is overwritten."""
    made = []
    pd = profile_dir(); ini = os.path.join(pd, "basic.ini"); svc = os.path.join(pd, "service.json"); sf = scene_file()
    if not os.path.exists(ini):
        os.makedirs(pd, exist_ok=True)
        with open(ini, "w", encoding="utf-8-sig", newline="\r\n") as f:
            f.write(profile_ini())
        made.append("profile")
    if not os.path.exists(svc):
        with open(svc, "w", encoding="utf-8") as f:
            json.dump(service_json(), f, indent=4)
        made.append("YouTube service (no key yet)")
    if not os.path.exists(sf):
        os.makedirs(os.path.dirname(sf), exist_ok=True)
        with open(sf, "w", encoding="utf-8") as f:
            json.dump(scene_collection(), f, indent=4)
        made.append("scene")
    return made


def key_set():
    """True when OBS has a stream key saved in our profile. Only the yes/no leaves this function."""
    try:
        with open(os.path.join(profile_dir(), "service.json"), encoding="utf-8-sig") as f:
            return bool(str((json.load(f).get("settings") or {}).get("key") or "").strip())
    except Exception:
        return False


def account_linked():
    """OBS can also be signed in to YouTube instead of using a key. Then it asks which broadcast to use at every start,
    so it cannot go live by itself."""
    try:
        with open(os.path.join(profile_dir(), "basic.ini"), encoding="utf-8-sig") as f:
            s = f.read()
        return "[Auth]" in s and "Type=YouTube" in s
    except Exception:
        return False


# ---------------- start, stop, status ----------------
def launch(exe, stream):
    args = [exe, "--profile", NAME, "--collection", NAME, "--scene", NAME, "--disable-missing-files-check", "--disable-shutdown-check"]
    if stream:
        args += ["--startstreaming", "--minimize-to-tray", "--disable-updater"]
    # OBS has to start in its own folder
    subprocess.Popen(args, cwd=os.path.dirname(exe), creationflags=0x00000008 | 0x00000200, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


KEY_HELP = """
One step left, in OBS (it is opening now on the "LCDs On Everything" profile):
  1. YouTube Studio, Create, Go live, Stream tab: copy the stream key. (The first time YouTube takes up to a day to
     turn live streaming on for a channel.)
  2. OBS, Settings, Stream: Service is already YouTube - RTMPS. Click "Use Stream Key", paste the key, OK.
     Do not use "Connect Account": with an account link OBS asks which broadcast to use at every start.
  3. Close OBS and run start_broadcast.bat again. From then on it goes live by itself.
You should see the live view filling the OBS preview. If the preview is black, start the live view with watch.bat."""


def start(mode="start"):
    auto = mode == "auto"
    if os.name != "nt":
        say("broadcast: Windows only"); return 1
    exe = obs_exe()
    if not exe:
        say("broadcast: OBS Studio is not installed. It is free: run  winget install OBSProject.OBSStudio  and start this again. "
            "(Installed somewhere unusual? Set broadcast: obs_path: in config.yaml.)")
        return 1
    try:
        from . import dash
        dash.ensure()                              # the live view has to be up for OBS to capture it
    except Exception as e:
        say("broadcast: could not start the live view: %s" % str(e)[:200])
    running = obs_running()
    made = install()
    say("broadcast: OBS %s, view %s%s" % (obs_version(exe), view_url(), ("; added to OBS: " + ", ".join(made)) if made else ""))
    if made and running:
        say("broadcast: OBS is open and only sees new profiles and scenes when it starts. Close OBS and run this again.")
        return 2
    if mode == "setup" or not key_set():
        if auto:
            say("broadcast: no stream key in OBS yet, not starting. Run start_broadcast.bat by hand once."); return 2
        if account_linked():
            say("broadcast: OBS is signed in to YouTube on this profile instead of using a stream key. Switch it in OBS, Settings, Stream.")
        if running:
            say("broadcast: OBS is already open. Pick the profile and scene collection \"LCDs On Everything\" in its menus.")
        else:
            launch(exe, stream=False)
            say("broadcast: opened OBS for setup (no stream started)")
        print(KEY_HELP)
        return 2
    if running:
        say("broadcast: OBS is already running. If it is not streaming, close it (tray icon, Exit) and run this again.")
        return 0
    launch(exe, stream=True)
    time.sleep(8)
    if obs_running():
        say("broadcast: OBS is streaming from the tray. YouTube Studio should show the stream within about 20 seconds. Stop with stop_broadcast.bat.")
        return 0
    say("broadcast: OBS did not stay open. Start OBS by hand once and check for a message, then try again.")
    return 1


def stop():
    if os.name != "nt" or not obs_running():
        say("broadcast: OBS is not running"); return 0
    subprocess.run(["taskkill", "/IM", "obs64.exe"], capture_output=True, timeout=20, creationflags=NOWIN)     # asks OBS to close, no force
    for _ in range(20):
        time.sleep(1)
        if not obs_running():
            say("broadcast: OBS closed, stream stopped"); return 0
    say("broadcast: OBS is asking to confirm. Click Yes in its window (or tray icon, Exit).")
    return 2


def startup_path():
    return os.path.join(os.environ.get("APPDATA") or "", "Microsoft", "Windows", "Start Menu", "Programs", "Startup", STARTUP_FILE)


def autostart(on):
    p = startup_path()
    if on:
        with open(p, "w", encoding="ascii", newline="\r\n") as f:
            f.write("@echo off\nrem LCDs On Everything: start the YouTube stream at logon. Remove with: python run.py broadcast --bc autostart-off\n"
                    "cd /d \"%s\"\ncall start_broadcast.bat --auto\n" % ROOT)
        say("broadcast: will start streaming at every Windows logon (%s)" % p)
    else:
        if os.path.exists(p):
            os.remove(p)
        say("broadcast: logon start removed")
    return 0


def status():
    exe = obs_exe()
    print("OBS:            %s" % (("%s  (%s)" % (obs_version(exe), exe)) if exe else "not installed"))
    print("OBS profile:    %s" % ("added" if os.path.exists(os.path.join(profile_dir(), "basic.ini")) else "not added yet"))
    print("OBS scene:      %s" % ("added" if os.path.exists(scene_file()) else "not added yet"))
    print("Stream key:     %s" % ("set in OBS" if key_set() else ("OBS is signed in to YouTube instead (switch to a stream key)" if account_linked() else "not set yet")))
    print("OBS running:    %s" % ("yes" if os.name == "nt" and obs_running() else "no"))
    print("Start at logon: %s" % ("on" if os.path.exists(startup_path()) else "off"))
    print("Broadcast view: %s" % view_url())
    return 0


def main(mode="start"):
    if mode == "status":
        return status()
    if mode == "stop":
        return stop()
    if mode in ("autostart-on", "autostart-off"):
        return autostart(mode == "autostart-on")
    return start(mode)
