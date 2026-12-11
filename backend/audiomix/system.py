"""Systemzustand, Software-Update und Ausschalten (wie beim SHACK-SERVER).

  Werte:   CPU-Last, RAM, Temperatur, Unterspannung (vcgencmd), Laufzeit
  Update:  /opt/audiomix ist eine Git-Kopie. "Prüfen" = git fetch,
           "Jetzt aktualisieren" startet audiomix-update.service (root),
           das git reset, Dateien, Tests und den Neustart erledigt.
           Protokoll: /var/lib/audiomix/update.log
  Power:   sudo -n systemctl reboot | poweroff (sudo-Regel aus deploy/)
  SSH:     Service-Zugang einrichten über /usr/local/sbin/audiomix-ssh (root,
           nur solange noch kein Benutzer mit sudo existiert)
"""
import json
import os
import re
import socket
import subprocess
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
STATE_DIR = os.environ.get("AUDIOMIX_STATE_DIR", "/var/lib/audiomix")
UPDATE_LOG = os.path.join(STATE_DIR, "update.log")
UPDATE_STATE = os.path.join(STATE_DIR, "update-state.json")
UPDATE_HELPER = "/usr/local/sbin/audiomix-update"
BRANCH = "main"
DONE_MARK = "Audio mixer updated"
DONE_MARK_OLD = "Audio-Mixer ist aktualisiert"   # older helper still running during the update


def _run(args, timeout=30):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)


def _git(*args, timeout=30):
    return _run(["git", "-C", ROOT, *args], timeout=timeout)


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


# ---------------------------------------------------------------- Werte
class SysInfo:
    def __init__(self):
        self._cpu_prev = None
        self._thr_at = 0.0
        self._thr = None

    def _cpu(self):
        line = _read("/proc/stat").split("\n", 1)[0].split()
        if len(line) < 5:
            return None
        vals = [int(v) for v in line[1:]]
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        total = sum(vals)
        prev, self._cpu_prev = self._cpu_prev, (idle, total)
        if not prev or total == prev[1]:
            return None
        return round(100.0 * (1 - (idle - prev[0]) / (total - prev[1])), 1)

    @staticmethod
    def _mem():
        info = {}
        for line in _read("/proc/meminfo").splitlines():
            k, _, v = line.partition(":")
            if v.strip():
                info[k] = int(v.split()[0])  # kB
        total, avail = info.get("MemTotal"), info.get("MemAvailable")
        if not total or avail is None:
            return None, None
        return round((total - avail) / 1024), round(total / 1024)

    @staticmethod
    def _temp():
        t = _read("/sys/class/thermal/thermal_zone0/temp").strip()
        return round(int(t) / 1000, 1) if t.isdigit() else None

    def _throttled(self):
        """Bits von vcgencmd get_throttled (alle 10 s abgefragt)."""
        if time.time() - self._thr_at < 10:
            return self._thr
        self._thr_at = time.time()
        code, out, _ = _run(["vcgencmd", "get_throttled"], timeout=5)
        m = re.search(r"0x([0-9a-fA-F]+)", out) if code == 0 else None
        if not m:
            self._thr = None
            return None
        v = int(m.group(1), 16)
        self._thr = {"undervolt": bool(v & 0x1), "throttled": bool(v & 0x4),
                     "undervolt_seen": bool(v & 0x10000), "throttled_seen": bool(v & 0x40000)}
        return self._thr

    def read(self):
        used, total = self._mem()
        up = _read("/proc/uptime").split()
        return {"type": "sys", "cpu": self._cpu(), "mem_used": used, "mem_total": total,
                "temp": self._temp(), "power": self._throttled(),
                "uptime": int(float(up[0])) if up else None}


# ---------------------------------------------------------------- Version
def version_info():
    img = {}
    for line in _read("/etc/audiomix-image").splitlines():
        k, _, v = line.partition("=")
        img[k] = v.strip().strip('"')
    code, out, _ = _git("log", "-1", "--format=%h%x09%cs%x09%s")
    commit = dict(zip(("hash", "date", "subject"), out.split("\t", 2))) if code == 0 and out else None
    return {"image": img.get("AUDIOMIX_IMAGE_VERSION"), "commit": commit}


# ---------------------------------------------------------------- Update
class Updater:
    def __init__(self):
        self.behind = 0
        self.commits = []
        self.last_check = None
        self.check_error = ""

    def available(self):
        if not os.path.isdir(os.path.join(ROOT, ".git")):
            return False, "not a git install (copied manually or a development setup)"
        if not os.path.exists(UPDATE_HELPER):
            return False, "update helper missing (install with deploy/install.sh)"
        return True, ""

    @staticmethod
    def _state():
        try:
            with open(UPDATE_STATE) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {"startedAt": None, "lastRun": None}

    @staticmethod
    def _write_state(st):
        try:
            with open(UPDATE_STATE, "w") as f:
                json.dump(st, f)
        except OSError:
            pass

    @staticmethod
    def log_tail(lines=25):
        return "\n".join(_read(UPDATE_LOG).splitlines()[-lines:])

    def _finish(self):
        st = self._state()
        if not st.get("startedAt"):
            return st
        tail = self.log_tail(60)
        last = tail.rsplit("=== Update", 1)[-1]
        if DONE_MARK in last or DONE_MARK_OLD in last:
            st = {"startedAt": None, "lastRun": {"at": time.time(), "ok": True, "message": "update installed"}}
            self._write_state(st)
        else:
            err = re.findall(r"ERROR: (.+)", last)
            if err or time.time() - st["startedAt"] > 20 * 60:
                msg = err[-1] if err else "update did not finish - see update.log"
                st = {"startedAt": None, "lastRun": {"at": time.time(), "ok": False, "message": msg}}
                self._write_state(st)
        return st

    def status(self):
        ok, reason = self.available()
        st = self._finish()
        return {"type": "update", "available": ok, "reason": reason, "branch": BRANCH,
                "version": version_info(), "behind": self.behind, "commits": self.commits,
                "lastCheck": self.last_check, "checkError": self.check_error,
                "running": bool(st.get("startedAt")), "lastRun": st.get("lastRun"),
                "log": self.log_tail() if st.get("startedAt") or st.get("lastRun") else ""}

    def check(self):
        """Blockierend (git fetch) - im Thread aufrufen."""
        ok, reason = self.available()
        if not ok:
            self.check_error = reason
            return
        code, _, err = _git("fetch", "--quiet", "origin", BRANCH, timeout=90)
        self.last_check = time.time()
        if code != 0:
            self.check_error = (err.splitlines() or ["git fetch failed"])[-1]
            return
        self.check_error = ""
        _, n, _ = _git("rev-list", "--count", f"HEAD..origin/{BRANCH}")
        self.behind = int(n) if n.isdigit() else 0
        _, log, _ = _git("log", "--max-count=20", "--format=%h%x09%cs%x09%s", f"HEAD..origin/{BRANCH}")
        self.commits = [dict(zip(("hash", "date", "subject"), l.split("\t", 2))) for l in log.splitlines() if l]

    def run(self):
        ok, reason = self.available()
        if not ok:
            return False, reason
        if self._state().get("startedAt"):
            return False, "an update is already running"
        code, _, err = _run(["sudo", "-n", "systemctl", "start", "--no-block", "audiomix-update.service"])
        if code != 0:
            return False, err or "could not start the update (sudo rule?)"
        self._write_state({"startedAt": time.time(), "lastRun": self._state().get("lastRun")})
        return True, "update started - the audio mixer restarts afterwards"


SSH_HELPER = os.environ.get("AUDIOMIX_SSH_HELPER", "/usr/local/sbin/audiomix-ssh")
USER_RE = re.compile(r"^[a-z][a-z0-9_-]{0,30}$")


class SshAccess:
    """Service-Zugang (SSH) aus der Weboberfläche: Benutzer anlegen, SSH ein."""

    def _call(self, *args, stdin=None):
        if not os.path.exists(SSH_HELPER):
            return 1, "", "only on the Pi with the installed mixer"
        cmd = [SSH_HELPER, *args]
        if os.geteuid() != 0 and not os.environ.get("AUDIOMIX_SSH_NOSUDO"):
            cmd = ["sudo", "-n", *cmd]
        try:
            r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=60)
            return r.returncode, r.stdout.strip(), r.stderr.strip()
        except (OSError, subprocess.TimeoutExpired) as e:
            return 1, "", str(e)

    def status(self):
        host = socket.gethostname() + ".local"
        code, out, err = self._call("status")
        if code != 0:
            return {"type": "ssh", "available": False, "reason": err or "status not available", "host": host}
        try:
            st = json.loads(out.splitlines()[-1])
        except (ValueError, IndexError):
            return {"type": "ssh", "available": False, "reason": "unexpected answer", "host": host}
        return {"type": "ssh", "available": True, "configured": bool(st.get("configured")),
                "user": str(st.get("user") or ""), "active": bool(st.get("active")), "host": host}

    def setup(self, user, password):
        user = str(user or "").strip()
        password = str(password or "")
        if not USER_RE.match(user) or user in ("audiomix", "root"):
            return False, "invalid user name (lower case letters, digits, - and _)"
        if len(password) < 8 or "\n" in password or "\r" in password:
            return False, "password too short (at least 8 characters)"
        code, _, err = self._call("setup", user, stdin=password + "\n")
        if code != 0:
            return False, err or "could not set up the access (sudo rule?)"
        return True, f"SSH is on - log in with ssh {user}@{socket.gethostname()}.local"

    def enable(self):
        code, _, err = self._call("enable")
        if code != 0:
            return False, err or "could not switch SSH on"
        return True, "SSH is on"


def power(action):
    if action not in ("reboot", "poweroff"):
        return False, "unknown action"
    code, _, err = _run(["sudo", "-n", "systemctl", action], timeout=15)
    if code != 0:
        return False, err or f"systemctl {action} failed"
    return True, ("Pi is rebooting - back in 1-2 minutes" if action == "reboot"
                  else "Pi is shutting down - unplug only when the green LED has stopped blinking")
