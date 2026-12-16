"""Updates components for the application shell."""

import os
import re
import sys
import json
import subprocess
import tempfile
import threading
import webbrowser
import tools_logic as logic
from .constants import (
    APP_VERSION,
    UPDATE_API_URL,
    UPDATE_REPO,
)


def _relaunch_process():
    """Starts a fresh instance of the app and ends this one. Used instead
    of the more obvious `os.execv(sys.executable, ...)` because that fails
    with "Failed to import encodings module" on a PyInstaller --onefile
    build: sys.executable there is the bootloader .exe itself, and execv
    replaces the current process image in place without letting the
    bootloader's own cleanup run — the re-exec'd process inherits the
    outgoing one's PyInstaller-internal environment variables (which point
    at its temp extraction folder, among other bootloader bookkeeping),
    which are about to be invalidated, so it can't find its own bundled
    Python standard library.

    Spawning a genuinely new, separate process instead avoids that — but
    every PyInstaller-internal variable needs stripping from the child's
    environment for this to actually work every time, not just _MEIPASS2:
    an instance that was itself already relaunched this way (i.e. this is
    the *second* restart in a row) has more of these set in its own
    os.environ than the original, user-launched instance did, since it's
    itself running as an already-extracted bootloader child — stripping
    only _MEIPASS2 fixed the first restart but left the second one broken
    for exactly that reason. Stripping anything with a recognized
    PyInstaller-internal prefix (regardless of the exact variable name,
    which can vary by version/platform) is the robust fix."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_MEI", "_PYI"))}
    if getattr(sys, "frozen", False):
        # Frozen executable: sys.executable is the .exe; sys.argv already
        # excludes it, so it doesn't need to be re-added.
        subprocess.Popen([sys.executable] + sys.argv[1:], env=env)
    else:
        subprocess.Popen([sys.executable] + sys.argv, env=env)
    os._exit(0)  # hard exit — skips Tcl/Tk teardown that a half-destroyed
                 # root window could otherwise get stuck on


def _version_tuple(v: str):
    """Parses a dotted version string like "1.2.3" (an optional leading
    "v" is stripped, e.g. GitHub tag "v1.2.3") into a tuple of ints for
    comparison. A non-numeric segment is treated as 0 rather than raising,
    so a weird/unexpected tag string degrades to "not newer" instead of
    crashing the update check."""
    v = v.strip()
    if v[:1].lower() == "v":
        v = v[1:]
    parts = []
    for chunk in v.split("."):
        m = re.match(r"\d+", chunk)
        parts.append(int(m.group()) if m else 0)
    return tuple(parts)


def check_for_update(timeout=6):
    """Best-effort GitHub "latest release" check. Returns a dict with
    "version", "url", "is_newer", "asset_url", "asset_size" on success (the
    latter two are None if the release has no .exe asset attached — an
    update still shows up as available, just without the option to install
    it automatically), or None on any failure (no internet, GitHub
    unreachable, unexpected response shape, ...) — fails closed like
    osu_memory.py, since this only ever runs silently in the background or
    behind an explicit button click and never anything the rest of the app
    depends on."""
    import urllib.request
    import urllib.error

    try:
        req = urllib.request.Request(
            UPDATE_API_URL,
            headers={
                "User-Agent": "osu-taiko-mapping-tools",
                "Accept": "application/vnd.github+json",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
        latest = str(data.get("tag_name", "")).strip()
        if not latest:
            return None
        url = data.get("html_url") or f"https://github.com/{UPDATE_REPO}/releases/latest"
        asset_url = None
        asset_size = None
        for asset in data.get("assets", []) or []:
            if str(asset.get("name", "")).lower().endswith(".exe"):
                asset_url = asset.get("browser_download_url")
                asset_size = asset.get("size")
                break
        return {
            "version": latest,
            "url": url,
            "is_newer": _version_tuple(latest) > _version_tuple(APP_VERSION),
            "asset_url": asset_url,
            "asset_size": asset_size,
        }
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


class UpdateCancelled(Exception):
    """Raised by _download_update_asset when cancel_event gets set
    mid-download — a deliberate user action, not a real error, so callers
    should catch it separately from the RuntimeErrors download_and_apply_
    update raises for genuine failures."""


def _download_update_asset(url: str, dest_path: str, cancel_event, timeout: int = 300,
                            chunk_size: int = 1 << 16):
    """Like tools_logic._download_to_file, but reads the response in
    chunks and checks `cancel_event` between each one, so a user-initiated
    cancel takes effect within a fraction of a second instead of only
    after the whole (30+ MB) body has already downloaded. Doesn't need
    _download_to_file's "meta refresh" HTML-redirect handling — GitHub
    release assets redirect via a normal HTTP Location header, which
    urlopen already follows on its own."""
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        try:
            total = int(resp.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            total = 0
        downloaded = 0
        logic.report_job_progress(0.0 if total > 0 else None)
        with open(dest_path, "wb") as f:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise UpdateCancelled()
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if total > 0:
                    logic.report_job_progress(downloaded / total)
        logic.report_job_progress(None)


def download_and_apply_update(asset_url: str, expected_size=None, timeout: int = 300,
                               cancel_event=None):
    """Downloads `asset_url` (a GitHub release's .exe asset) and arranges
    for it to replace the currently-running exe and relaunch once this
    process exits — Windows won't let a running .exe's own file be
    replaced while it's still executing, so the swap has to happen from a
    separate process that outlives this one. Meant to run on a worker
    thread; on success, the caller is responsible for actually exiting
    (os._exit(0), same as _relaunch_process) once back on the main thread
    — this function only downloads and stages things, it never tears down
    the running app itself.

    Only meaningful for the actual built/frozen exe — there's no single
    "the app" file to replace when running from source (just a folder of
    .py files), so this raises RuntimeError up front in that case and
    callers should fall back to the plain "open the download page" flow.
    Also raises RuntimeError on any download failure or if the downloaded
    file's size doesn't match what GitHub reported for it (a partial or
    corrupted download) — in every failure case, nothing has touched the
    currently-running exe, only a separate temp copy alongside it, so the
    running app is left completely unaffected. Raises UpdateCancelled
    (left for the caller to catch separately) if `cancel_event` gets set
    partway through — the partial download is cleaned up the same as any
    other failure."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Automatic update is only available in the built app — "
                            "you're running from source. Download the new version "
                            "manually from the releases page instead.")

    exe_path = os.path.abspath(sys.executable)
    exe_dir = os.path.dirname(exe_path)
    tmp_path = exe_path + ".new"

    try:
        _download_update_asset(asset_url, tmp_path, cancel_event, timeout=timeout)
    except UpdateCancelled:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    except (OSError, RuntimeError) as e:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise RuntimeError(f"Couldn't download the update ({e}).")

    downloaded_size = os.path.getsize(tmp_path)
    if downloaded_size < 1_000_000 or (expected_size and downloaded_size != expected_size):
        os.remove(tmp_path)
        raise RuntimeError("The downloaded update looked incomplete or corrupted "
                            "— nothing was changed. Please try again.")

    # A .bat that waits for this process to actually exit, then swaps the
    # new build into place and relaunches it — written to a temp file
    # (not exe_dir) so it doesn't linger next to the app if its own
    # self-delete somehow doesn't run. tmp_path sits directly alongside
    # exe_path (not in a generic temp dir) specifically so `move` is a
    # same-volume rename rather than a cross-volume copy.
    pid = os.getpid()
    bat_fd, bat_path = tempfile.mkstemp(suffix=".bat")
    os.close(bat_fd)
    bat_contents = (
        "@echo off\r\n"
        "setlocal\r\n"
        "set waittries=0\r\n"
        ":wait\r\n"
        f'tasklist /FI "PID eq {pid}" 2>NUL | find "{pid}" >NUL\r\n'
        'if "%ERRORLEVEL%"=="0" (\r\n'
        "    set /a waittries+=1\r\n"
        # Caps the wait instead of looping forever — a real PID can only
        # be reused by an unrelated process after this one exits, but if
        # that ever races this check, waiting forever would leave the
        # download stranded exactly like the failure this script exists
        # to avoid. 60 tries (~60s) is generous for a normal exit.
        "    if %waittries% GEQ 60 goto proceed\r\n"
        "    timeout /t 1 /nobreak >NUL\r\n"
        "    goto wait\r\n"
        ")\r\n"
        ":proceed\r\n"
        # A short extra pause after the process disappears from tasklist —
        # the OS can take a moment to fully release the file handle.
        "timeout /t 1 /nobreak >NUL\r\n"
        "set movetries=0\r\n"
        ":trymove\r\n"
        f'move /y "{tmp_path}" "{exe_path}" >NUL 2>&1\r\n'
        # move deletes its source on success — its own ERRORLEVEL isn't
        # always reliable across every Windows version/path-quoting edge
        # case, but the source file genuinely being gone is: this is what
        # actually caught the original bug (move failing silently — e.g.
        # antivirus still scanning the freshly-downloaded exe — while the
        # script carried on as if nothing was wrong, leaving the ".new"
        # file behind with the old exe never replaced).
        f'if not exist "{tmp_path}" goto moved\r\n'
        "set /a movetries+=1\r\n"
        "if %movetries% GEQ 10 goto moved\r\n"
        "timeout /t 1 /nobreak >NUL\r\n"
        "goto trymove\r\n"
        ":moved\r\n"
        # A short settle delay between the successful move and actually
        # launching the freshly-written exe — confirmed for real: without
        # this, the very first auto-relaunch could hit "Failed to load
        # Python DLL" (PyInstaller's own bootloader failing to unpack
        # itself) immediately after the swap, while manually double-
        # clicking the exact same exe moments later worked fine every
        # time. Consistent with something (most likely antivirus
        # real-time scanning) still briefly touching the file right after
        # it's written, clearing up well within a couple seconds.
        "timeout /t 2 /nobreak >NUL\r\n"
        f'start "" "{exe_path}"\r\n'
        'del "%~f0"\r\n'
    )
    with open(bat_path, "w", encoding="utf-8") as f:
        f.write(bat_contents)

    # DETACHED_PROCESS was the actual root cause of the "leaves a .new
    # file, never replaces the old exe, never relaunches" bug: it means
    # the child gets *no console at all*, and this bat script's own
    # internal `tasklist | find` pipe silently breaks without one —
    # confirmed for real, reproduced in isolation: with
    # DETACHED_PROCESS | CREATE_NO_WINDOW, the script never got past its
    # first pipe; with CREATE_NO_WINDOW alone (still no visible window,
    # but a real hidden console backs it so internal pipes/redirects work
    # normally), the exact same script completed every step correctly.
    # Don't reintroduce DETACHED_PROCESS here.
    #
    # CREATE_BREAKAWAY_FROM_JOB matters whenever this app itself is
    # running inside a Windows Job Object — e.g. launched from VS Code's/
    # Windows Terminal's integrated terminal, or under some IDE/launcher
    # setups — since a job can be configured to kill every process it
    # owns the instant the job's own process (this app) exits. Without
    # breaking away, this cmd.exe/bat helper could get killed in the same
    # instant os._exit(0) fires below, before it ever reaches its "wait
    # for PID to vanish, then move+relaunch" loop. Falls back to the
    # plain flags if breakaway is refused (some jobs explicitly disallow
    # it) — that reintroduces the job-object risk in that narrower case,
    # but every other launch context still gets it.
    # The relaunched exe lands at the *same path* as this currently-running
    # one (only its contents changed, via the move above) — and a PyInstaller
    # onefile bootloader, by default, treats a child process pointed at a
    # path it recognizes as "a worker of the same already-running app" and
    # tries to reuse this process's own extraction state instead of
    # unpacking fresh. That's wrong here (the file underneath that path is
    # a different build now) and is exactly what caused a real, confirmed
    # failure: the auto-relaunched exe hit "Failed to load Python DLL"
    # immediately after a successful swap, while manually double-clicking
    # the identical file moments later always worked fine. PYINSTALLER_
    # RESET_ENVIRONMENT is PyInstaller's own documented flag for forcing a
    # spawned process to treat itself as fresh rather than inherited;
    # _MEIPASS2/_PYI_ARCHIVE_FILE are stripped too for older bootloader
    # versions that use those directly instead. Applies to the whole
    # cmd.exe -> bat -> start chain, since env inherits all the way down
    # to whichever process actually launches the new exe.
    clean_env = dict(os.environ)
    clean_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for var in ("_MEIPASS2", "_PYI_ARCHIVE_FILE", "_PYI_APPLICATION_HOME_DIR"):
        clean_env.pop(var, None)

    base_flags = subprocess.CREATE_NO_WINDOW
    try:
        subprocess.Popen(
            ["cmd", "/c", bat_path],
            creationflags=base_flags | subprocess.CREATE_BREAKAWAY_FROM_JOB,
            cwd=exe_dir,
            env=clean_env,
        )
    except OSError:
        subprocess.Popen(
            ["cmd", "/c", bat_path],
            creationflags=base_flags,
            cwd=exe_dir,
            env=clean_env,
        )


class UpdateMixin:
    def _check_for_update_async(self, on_done):
        """Runs check_for_update() on a worker thread, delivering the
        result back on the main thread via on_done(result). Callers whose
        own widgets might have closed by the time this returns (e.g. the
        Settings window) should guard with winfo_exists() inside on_done."""
        def worker():
            result = check_for_update()
            self.after(0, on_done, result)
        threading.Thread(target=worker, daemon=True).start()

    def _auto_check_for_update(self):
        """Silent startup check — says nothing if already up to date or if
        the check fails (offline, GitHub unreachable, ...); only surfaces a
        prompt when a real update is actually available."""
        self._check_for_update_async(self._on_auto_update_result)

    def _on_auto_update_result(self, result):
        if result and result["is_newer"]:
            self._offer_update_install(result)

    def _offer_update_install(self, result):
        """Shared "an update is available" prompt for both the silent
        startup check and the Settings "Check for Update" button. Offers
        to download and install it automatically (see
        download_and_apply_update — only actually works in the built app)
        alongside the existing "just open the download page" fallback."""
        from ui.dialogs import _ask_choice_dialog
        choice = _ask_choice_dialog(
            self, "Update available",
            f"A new version is available: {result['version']} (you have {self.app_version}).",
            [("Download and Install", "install"),
             ("Open Download Page", "browser"),
             ("Cancel", "cancel")],
        )
        if choice == "browser":
            webbrowser.open(result["url"])
        elif choice == "install":
            self._download_and_install_update(result)

    def _download_and_install_update(self, result):
        from ui.dialogs import _show_alert
        asset_url = result.get("asset_url")
        if not asset_url:
            _show_alert(self,
                "Update available",
                "This release doesn't have a downloadable build attached — "
                "opening the download page instead.",
            )
            webbrowser.open(result["url"])
            return

        def work(cancel_event):
            # UpdateCancelled (a plain Exception subclass) can bubble out
            # of this uncaught when the Cancel button fires — harmless,
            # since run_cancellable_job's own "already cancelled" guard
            # skips on_error before ever looking at it.
            download_and_apply_update(asset_url, result.get("asset_size"), cancel_event=cancel_event)

        def on_success(_result):
            # The new build has already been staged to take over on
            # relaunch (see download_and_apply_update) — a hard exit here,
            # same as _relaunch_process, skips Tcl/Tk teardown that a
            # half-destroyed root window could otherwise get stuck on.
            os._exit(0)

        def on_error(err_msg):
            _show_alert(self, "Update failed", err_msg)

        self.run_cancellable_job("Downloading update... Please wait...", work,
                                  on_success=on_success, on_error=on_error,
                                  cancelled_toast="Download Failed!")
