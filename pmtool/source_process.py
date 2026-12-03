"""Private source launcher. Invoked in a fresh interpreter and session."""
import hashlib
import os
import select
import shutil
import signal
import sys
import time
import types

GRACE = 2
ENV_NAMES = {"HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "TZ", "LC_ALL",
             "PYTHONHASHSEED", "PYTHONUTF8", "PM_AGENT", "PM_SOURCE_RUN"}


def _signal(group, sig):
    try:
        os.killpg(group, sig)
    except (ProcessLookupError, PermissionError):
        # Darwin can report EPERM when the group has only its zombie leader.
        pass


def _execute(path, mode, digest, lifeline):
    try:
        os.setpgid(0, 0)
        os.close(lifeline)
        # The OS or interpreter can add entries at startup (e.g. on macOS).
        for name in os.environ.keys() - ENV_NAMES:
            del os.environ[name]
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path, flags), "rb") as ingest:
            data = ingest.read(64 * 1024 + 1)
        if hashlib.sha256(data).hexdigest() != digest:
            os._exit(1)
        sys.argv = [path, mode]
        main = types.ModuleType("__main__")
        main.__file__ = path
        sys.modules["__main__"] = main
        exec(compile(data.decode("utf-8"), path, "exec"), vars(main))
    except SystemExit as exc:
        if exc.code is None:
            return 0
        return exc.code if isinstance(exc.code, int) else 1
    except BaseException:
        # An exception can contain input or credentials.
        return 1
    return 0


def _supervise(path, mode, digest, lifeline, deadline):
    """Keep a lifeline to pm even when the source closes all its streams."""
    child = os.fork()
    if child == 0:
        status = _execute(path, mode, digest, lifeline)
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        finally:
            os._exit(status & 255)
    try:
        os.setpgid(child, child)
    except ProcessLookupError:
        pass
    for fd in (0, 1, 2):
        os.close(fd)
    # Keep the exited group leader unreaped until after signalling when
    # waitid is available, so its group id cannot be reused in the interim.
    waitid = getattr(os, "waitid", None)
    while True:
        if waitid:
            exited = waitid(os.P_PID, child, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            if exited is not None and exited.si_pid == child:
                _signal(child, signal.SIGKILL)
                _, status = os.waitpid(child, 0)
                break
        else:
            pid, status = os.waitpid(child, os.WNOHANG)
            if pid:
                _signal(child, signal.SIGKILL)
                break
        remaining = deadline - time.monotonic()
        pm_gone = bool(select.select([lifeline], [], [], max(0, min(0.025, remaining)))[0])
        if pm_gone or remaining <= 0:
            _signal(child, signal.SIGTERM)
            time.sleep(GRACE)
            _signal(child, signal.SIGKILL)
            os.waitpid(child, 0)
            if pm_gone:
                scratch = os.getcwd()
                os.chdir("/")
                shutil.rmtree(scratch, ignore_errors=True)
            return 124
    return os.WEXITSTATUS(status) if os.WIFEXITED(status) else 1


if __name__ == "__main__":
    _, path, mode, digest, lifeline, deadline = sys.argv
    os._exit(_supervise(path, mode, digest, int(lifeline), float(deadline)))
