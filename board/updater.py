"""Keeps the board current from its git remote.

The board follows a branch (updates.branch, default the one the checkout
tracks) by fast-forward only: a push to GitHub is a release. Every
updates.check_min minutes a thread fetches and counts how far behind HEAD is.
In automatic mode it fast-forwards, installs requirements if they changed,
proves the new code compiles and imports in a fresh interpreter, and asks the
main loop to exit cleanly; systemd (Restart=always) or launchd (KeepAlive)
starts the new version within seconds. In notify mode it only reports, and
installs on the home page's button. A failed check resets the checkout to the
commit that was running and reports the failure instead of restarting into a
broken board.

Nothing here needs sudo or a git identity. A tree without .git, or without an
origin, runs with updates off and says so on the home page.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from board.i18n import t

log = logging.getLogger("board.updater")

ROOT = Path(__file__).resolve().parent.parent
MODES = ("automatic", "notify", "off")
QUIET_WAIT_S = 15 * 60              # hold a restart this long at most while tiles are on the screen
INSTALL_FILES = ("deploy/", "scripts/install-pi.sh")    # changes here need the install script run again
TITLES_SHOWN = 5


def _phase_text(phase: str) -> str:
    """The Board card's sentence for a phase. idle, failed and error are
    worded in status() from what the last check found."""
    if phase == "not_git":
        return t("Not a git checkout, so updates are off.")
    if phase == "no_remote":
        return t("No remote named origin, so updates are off.")
    if phase == "off":
        return t("Updates are off.")
    if phase == "checking":
        return t("Checking for updates...")
    if phase == "updating":
        return t("Updating...")
    if phase == "restart_pending":
        return t("Update installed; restarting when the screen is quiet.")
    return ""


def _git(*args: str, timeout: float = 60) -> tuple[int, str]:
    """One git call in the checkout; (exit code, combined output)."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    try:
        p = subprocess.run(["git", *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"git {' '.join(args)}: {e}"
    return p.returncode, (p.stdout + p.stderr).strip()


def version_info() -> dict | None:
    """The commit the checkout is on: {"sha", "short", "date"} or None outside git."""
    if not (ROOT / ".git").exists() or not shutil.which("git"):
        return None
    rc, out = _git("log", "-1", "--format=%H %h %ct")
    if rc or not out:
        return None
    sha, short, ts = out.split()
    return {"sha": sha, "short": short, "date": int(ts)}


class Updater:
    def __init__(self, cfg, state):
        self.cfg = cfg
        self.state = state
        self.lock = threading.Lock()
        self.version = version_info()      # what this process runs; the checkout may move ahead of it
        self.head = self.version
        self.phase = "not_git" if self.version is None else "idle"
        if self.version is not None and _git("remote", "get-url", "origin")[0]:
            self.phase = "no_remote"
        self.remote_sha = ""
        self.behind = 0
        self.titles: list[str] = []
        self.dirty = False
        self.ff_ok = True
        self.install_changed = False
        self.checked = 0.0
        self.error = ""
        self.failed_sha = ""            # an update that failed its check is not retried until origin moves on
        self.new_version: dict | None = None
        self._wake = threading.Event()
        self._check_asked = False
        self._update_asked = False
        self._thread: threading.Thread | None = None

    # The thread ---------------------------------------------------------------

    @property
    def enabled(self) -> bool:
        return self.phase not in ("not_git", "no_remote")

    def start(self) -> None:
        if not self.enabled or self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="updater", daemon=True)
        self._thread.start()

    def check_now(self) -> bool:
        if not self.enabled:
            return False
        self._check_asked = True
        self._wake.set()
        return True

    def restart_now(self) -> bool:
        """The home page's Restart button: a clean exit on the next loop pass
        (the screen is not waited for), which systemd or launchd answers."""
        self.state.request_restart("restart from the settings page", wait=False)
        return True

    def update_now(self) -> bool:
        if not self.enabled:
            return False
        self._update_asked = True
        self._check_asked = True
        self._wake.set()
        return True

    def _settings(self):
        u = getattr(self.cfg, "updates", None)
        mode = getattr(u, "mode", "automatic")
        if mode not in MODES:
            mode = "automatic"
        return mode, max(1, float(getattr(u, "check_min", 10) or 10)) * 60, (getattr(u, "branch", "") or "").strip()

    def _run(self) -> None:
        time.sleep(20)                      # let the board come up before the first fetch
        while True:
            mode, every, _ = self._settings()
            if mode == "off" and not self._check_asked:
                with self.lock:
                    self.phase = "off"
                self._wake.wait(30)
                self._wake.clear()
                continue
            if self.phase == "off":
                self.phase = "idle"
            due = self._check_asked or time.time() - self.checked >= every
            if due:
                self._check_asked = False
                self._check()
                mode, every, _ = self._settings()
                with self.lock:
                    ready = (self.phase == "idle" and self.behind and not self.dirty and self.ff_ok
                             and self.remote_sha != self.failed_sha)
                if ready and (mode == "automatic" or self._update_asked):
                    self._update_asked = False
                    self._apply()
                elif self._update_asked:
                    self._update_asked = False
            if self.phase == "restart_pending":
                self._wake.wait(60)         # nothing more to do until the loop restarts the process
            else:
                self._wake.wait(max(5.0, min(every - (time.time() - self.checked), every)))
            self._wake.clear()

    # Git ------------------------------------------------------------------------

    def _branch(self) -> str:
        _, _, wanted = self._settings()
        if wanted:
            return wanted
        rc, out = _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
        if not rc and out.startswith("origin/"):
            return out[len("origin/"):]
        return "main"

    def _check(self) -> None:
        with self.lock:
            self.phase = "checking"
        branch = self._branch()
        rc, out = _git("fetch", "--quiet", "origin", branch, timeout=120)
        if rc:
            self._log(f"fetch failed: {out}")
            with self.lock:
                self.phase, self.error, self.checked = "error", _first_line(out) or t("fetch failed"), time.time()
            return
        ref = f"origin/{branch}"
        _, remote = _git("rev-parse", ref)
        _, count = _git("rev-list", "--count", f"HEAD..{ref}")
        _, titles = _git("log", "--format=%s", f"HEAD..{ref}")
        _, dirty = _git("status", "--porcelain", "--untracked-files=no")
        ff_rc, _ = _git("merge-base", "--is-ancestor", "HEAD", ref)
        _, changed = _git("diff", "--name-only", f"HEAD..{ref}")
        with self.lock:
            self.remote_sha = remote.strip()
            self.behind = int(count.strip() or 0)
            self.titles = [t for t in titles.splitlines() if t.strip()][:TITLES_SHOWN]
            self.dirty = bool(dirty.strip())
            self.ff_ok = ff_rc == 0
            self.install_changed = any(f.startswith(INSTALL_FILES) for f in changed.splitlines())
            self.checked = time.time()
            self.error = ""
            self.phase = "idle"
        self.head = version_info()
        if self.behind:
            log.info("updates: %d change%s on %s%s", self.behind, "" if self.behind == 1 else "s", ref,
                     " (local changes here, not updating)" if self.dirty else "")

    def _apply(self) -> None:
        """Fast-forward, install requirements if they changed, prove the new code
        in a fresh interpreter, then ask the loop for a restart. Any failure puts
        the checkout back on the commit that is running."""
        with self.lock:
            self.phase = "updating"
        branch = self._branch()
        ref = f"origin/{branch}"
        _, prev = _git("rev-parse", "HEAD")
        prev = prev.strip()
        self._log(f"updating from {prev[:7]} to {self.remote_sha[:7]} on {ref}")
        rc, out = _git("merge", "--ff-only", ref)
        self._log(out)
        if rc:
            self._fail(prev, t("fast-forward failed"), out)
            return
        _, changed = _git("diff", "--name-only", prev, "HEAD")
        steps: list[list[str]] = []
        if "requirements.txt" in changed.splitlines():
            pip = Path(sys.executable).with_name("pip")
            steps.append([str(pip) if pip.exists() else sys.executable, *([] if pip.exists() else ["-m", "pip"]),
                          "install", "-q", "-r", "requirements.txt"])
        check = os.environ.get("LOOKOUT_UPDATE_CHECK_CMD")      # a test hook: any command standing in for the checks
        if check:
            steps.append(shlex.split(check))
        else:
            steps.append([sys.executable, "-m", "compileall", "-q", "board"])
            steps.append([sys.executable, "-c", "import board.main, board.render.web, board.render.admin"])
        for cmd in steps:
            self._log("$ " + " ".join(cmd))
            try:
                p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600)
            except (OSError, subprocess.TimeoutExpired) as e:
                self._fail(prev, t("{command} did not run", command=cmd[0]), str(e))
                return
            self._log((p.stdout + p.stderr).strip())
            if p.returncode:
                step = " ".join(Path(c).name for c in cmd[:2])
                self._fail(prev, t("check failed: {step}", step=step), p.stdout + p.stderr)
                return
        new = version_info()
        with self.lock:
            self.new_version = new
            self.behind = 0
            self.titles = []
            self.phase = "restart_pending"
        self._log(f"installed {new['short'] if new else '?'}; restart requested")
        log.info("updates: installed %s; restarting when the screen is quiet", new["short"] if new else "?")
        self.state.request_restart(f"update to {new['short'] if new else 'new version'}")

    def _fail(self, prev: str, what: str, out: str) -> None:
        rc, back = _git("reset", "--hard", prev)
        self._log(f"{what}; reset to {prev[:7]}: {back}")
        log.warning("updates: %s; checkout back on %s", what, prev[:7])
        with self.lock:
            self.phase = "failed"
            self.error = what + (": " + _first_line(out) if _first_line(out) else "")
            self.failed_sha = self.remote_sha

    def _log(self, text: str) -> None:
        if not text:
            return
        try:
            d = Path(getattr(self.cfg.enrich, "cache_dir", ".cache"))
            d.mkdir(parents=True, exist_ok=True)
            with open(d / "update.log", "a") as fp:
                stamp = time.strftime("%Y-%m-%d %H:%M:%S")
                for line in text.rstrip().splitlines():
                    fp.write(f"{stamp} {line}\n")
        except OSError:
            pass

    # For the home page ----------------------------------------------------------

    def status(self) -> dict:
        """What the Board card says: the version and one sentence on updates."""
        mode, every, branch = self._settings()
        with self.lock:
            phase, behind, dirty, ff_ok = self.phase, self.behind, self.dirty, self.ff_ok
            titles, checked, error = list(self.titles), self.checked, self.error
            install_changed, new = self.install_changed, self.new_version
        ago = int(time.time() - checked) if checked else None
        text = _phase_text(phase)
        one = behind == 1                   # each count has its own whole sentence (docs/languages.md)
        if phase == "idle":
            if not checked:
                text = t("Not checked yet.")
            elif behind and dirty:
                text = (t("1 change on GitHub, but this checkout has local changes; not updating.") if one
                        else t("{n} changes on GitHub, but this checkout has local changes; not updating.", n=behind))
            elif behind and not ff_ok:
                text = (t("1 change on GitHub, but this checkout has moved on its own; not updating.") if one
                        else t("{n} changes on GitHub, but this checkout has moved on its own; not updating.", n=behind))
            elif behind and self.remote_sha == self.failed_sha:
                text = (t("1 change on GitHub; the last try failed and is not retried until the next push.") if one
                        else t("{n} changes on GitHub; the last try failed and is not retried until the next push.", n=behind))
            elif behind:
                text = t("Update available: 1 change.") if one else t("Update available: {n} changes.", n=behind)
            elif self.head and self.version and self.head["sha"] != self.version["sha"]:
                text = t("Up to date, and the checkout ({short}) is ahead of what is running; restart to run it.", short=self.head["short"])
            else:
                text = t("Up to date.")
        elif phase == "failed":
            text = t("Update failed: {error}", error=error) if error else t("Update failed.")
        elif phase == "error":
            text = t("Could not check: {error}", error=error) if error else t("Could not check.")
        return {
            "version": self.version, "new_version": new, "phase": phase, "mode": mode, "every_min": every / 60,
            "branch": branch or self._tracked_branch(), "text": text, "behind": behind, "titles": titles,
            "checked_ago": ago, "install_changed": install_changed and behind > 0 or (phase == "restart_pending" and install_changed),
            "can_check": self.enabled and phase in ("idle", "failed", "error", "off"),
            "can_update": self.enabled and phase == "idle" and behind > 0 and not dirty and ff_ok and self.remote_sha != self.failed_sha,
            "can_restart": phase not in ("updating", "restart_pending") and not self.state.restart_requested,
            "ahead": bool(self.head and self.version and self.head["sha"] != self.version["sha"]),
        }

    def _tracked_branch(self) -> str:
        return self._branch() if self.enabled else ""


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()[:160]
    return ""
