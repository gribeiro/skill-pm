"""Run one source program with capped pipes and an absolute deadline."""
import hashlib
import os
from pathlib import Path
import platform
import pwd
import selectors
import subprocess
import sys
import tempfile
import time

from pmtool import home, secrets_store, source_records as wire

FETCH_SECONDS = 30
MAP_SECONDS = 10
LAUNCHER = Path(__file__).with_name("source_process.py").resolve()
# -s disables user site packages. Remove the -c cwd entry before importing
# anything else, then run our launcher. Unlike -P, this also works on 3.9.
BOOTSTRAP = (
    "import sys; del sys.path[0]; "
    "launcher = sys.argv.pop(1); sys.argv[0] = launcher; "
    "exec(compile(open(launcher, 'rb').read(), launcher, 'exec'), "
    "{'__name__': '__main__', '__file__': launcher})"
)


def interpreter_version():
    return "%s %s" % (platform.python_implementation(), platform.python_version())


def environment(cwd, *, hash_seed=0):
    login = pwd.getpwuid(os.getuid()).pw_name
    return {"HOME": home.user_home(), "USER": login, "LOGNAME": login,
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": str(cwd),
            "TZ": "UTC", "LC_ALL": "C.UTF-8", "PYTHONHASHSEED": str(hash_seed),
            "PYTHONUTF8": "1", "PM_AGENT": "1", "PM_SOURCE_RUN": "1"}


def _remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise wire.SourceError("timed_out")
    return left


def _exchange(proc, data, deadline, *, checkpoint=None, stdout_chunk=None,
              stdout_cap=wire.STDOUT_BYTES):
    output = {proc.stdout: bytearray(), proc.stderr: bytearray()}
    caps = {proc.stdout: stdout_cap, proc.stderr: wire.STDERR_BYTES}
    sizes = dict.fromkeys(output, 0)
    data = memoryview(data)
    with selectors.DefaultSelector() as selector:
        os.set_blocking(proc.stdin.fileno(), False)
        selector.register(proc.stdin, selectors.EVENT_WRITE)
        for stream in output:
            selector.register(stream, selectors.EVENT_READ)
        while selector.get_map():
            left = _remaining(deadline)
            if checkpoint is not None:
                checkpoint()
                left = min(left, 0.1)
            for key, _ in selector.select(left):
                stream = key.fileobj
                if stream is proc.stdin:
                    try:
                        data = data[os.write(stream.fileno(), data):]
                    except BlockingIOError:
                        continue
                    except BrokenPipeError:
                        data = data[len(data):]
                    if data:
                        continue
                else:
                    buf = output[stream]
                    chunk = os.read(stream.fileno(), min(8192, caps[stream] + 1 - sizes[stream]))
                    if chunk:
                        sizes[stream] += len(chunk)
                        if sizes[stream] > caps[stream]:
                            raise wire.SourceError("output_too_big")
                        if stream is proc.stdout and stdout_chunk is not None:
                            stdout_chunk(chunk)
                        else:
                            buf.extend(chunk)
                        continue
                selector.unregister(stream)
                stream.close()
    return bytes(output[proc.stdout]), bytes(output[proc.stderr])


def fixed_process(version, mode, request, deadline, cwd, *, checkpoint=None, hash_seed=0):
    data = wire.encode(request)
    _remaining(deadline)
    read_end, write_end = os.pipe()
    path = version.folder / "ingest.py"
    digest = hashlib.sha256(version.files["ingest.py"]).hexdigest()
    argv = [sys.executable, "-s", "-B", "-c", BOOTSTRAP, str(LAUNCHER),
            str(path), mode, digest, str(read_end), repr(deadline)]
    try:
        with subprocess.Popen(argv, cwd=cwd, env=environment(cwd, hash_seed=hash_seed),
                              stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
                              start_new_session=True, pass_fds=(read_end,)) as proc:
            try:
                stdout, stderr = _exchange(proc, data, deadline, checkpoint=checkpoint)
                while checkpoint is not None and proc.poll() is None:
                    checkpoint()
                    try:
                        proc.wait(timeout=min(0.1, _remaining(deadline)))
                    except subprocess.TimeoutExpired:
                        continue
                return proc.wait(timeout=_remaining(deadline)), stdout, stderr
            finally:
                # Closing the lifeline asks the supervisor to end the source
                # group. It can do that even if pm itself disappears.
                os.close(write_end)
                write_end = None
    except subprocess.TimeoutExpired:
        raise wire.SourceError("timed_out") from None
    except OSError:
        raise wire.SourceError("exit_status") from None
    finally:
        os.close(read_end)
        if write_end is not None:
            os.close(write_end)


def _contains_secret(value, secrets):
    if isinstance(value, str):
        return any(secret in value for secret in secrets)
    if isinstance(value, list):
        return any(_contains_secret(child, secrets) for child in value)
    if isinstance(value, dict):
        return any(_contains_secret(key, secrets) or _contains_secret(child, secrets)
                   for key, child in value.items())
    return False


def check_output(protocol, mode, raw, *, status=0, stderr=b"", secrets=(), limit=None):
    """Validate one response. Only approved protocol meanings leave this layer."""
    if mode not in ("fetch", "map"):
        raise wire.SourceError("bad_shape")
    if len(raw) > wire.STDOUT_BYTES or len(stderr) > wire.STDERR_BYTES:
        raise wire.SourceError("output_too_big")
    for secret in secrets:
        value = secret.encode("utf-8")
        if value in raw or value in stderr:
            raise wire.SourceError("printed_secret")
    if status not in (0, 3):
        raise wire.SourceError("exit_status")
    value = wire.decode(raw)
    if secrets:
        try:
            leaked = _contains_secret(value, secrets)
        except RecursionError:
            raise wire.SourceError("bad_shape") from None
        if leaked:
            raise wire.SourceError("printed_secret")
    if status == 3:
        reason = value.get("error") if isinstance(value, dict) and len(value) == 1 else None
        if not isinstance(reason, str) or reason not in protocol.failures:
            raise wire.SourceError("undeclared_error")
        raise wire.SourceError(reason, meaning=protocol.failures[reason])
    if mode == "fetch":
        payload = wire.shape(value, ("items",))
        return wire.validate_items(payload["items"], protocol,
                                   limit=wire.MAX_ITEMS if limit is None else limit)
    payload = wire.shape(value, ("records",))
    return wire.validate_records(payload["records"],
                                 limit=wire.MAX_RECORDS if limit is None else limit)


def _call(version, mode, request, *, deadline, pm_home, secrets, limit, checkpoint, hash_seed):
    own_deadline = time.monotonic() + (FETCH_SECONDS if mode == "fetch" else MAP_SECONDS)
    deadline = own_deadline if deadline is None else min(own_deadline, deadline)
    working = Path(pm_home or home.pm_home()).absolute() / "sources" / "runs"
    working.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=working) as cwd:
        if checkpoint is not None:
            checkpoint()
        options = {} if checkpoint is None else {"checkpoint": checkpoint}
        status, raw, stderr = fixed_process(version, mode, request, deadline, cwd,
                                            hash_seed=hash_seed, **options)
    if status == 124 and time.monotonic() >= deadline:
        raise wire.SourceError("timed_out")
    try:
        return raw, check_output(version.protocol, mode, raw, status=status, stderr=stderr,
                                 secrets=secrets, limit=limit)
    except wire.SourceError as err:
        if err.reason != "printed_secret":
            text = stderr.decode("utf-8", errors="replace")
            for secret in secrets:
                text = secrets_store.redact(text, secret)
            err.diagnostic = text
        raise


def fetch(version, since, until, secrets, *, deadline=None, pm_home=None, checkpoint=None,
          hash_seed=0):
    """Return stdout bytes and validated items from a checked version."""
    since, until = wire.window(since, until)
    if secrets.keys() != set(version.protocol.secrets) or not all(
            wire.utf8(key, 1, 4096) for key in secrets.values()):
        raise wire.SourceError("bad_shape")
    request = {"since": wire.iso(since), "until": wire.iso(until),
               "max_items": wire.MAX_ITEMS, "secrets": secrets}
    return _call(version, "fetch", request, deadline=deadline, pm_home=pm_home,
                 secrets=tuple(secrets.values()), limit=wire.MAX_ITEMS, checkpoint=checkpoint,
                 hash_seed=hash_seed)


def map_once(version, items, since, until, *, max_records=wire.MAX_RECORDS,
             deadline=None, pm_home=None, secret_values=(), checkpoint=None, hash_seed=0):
    """Return stdout bytes and validated records. Secrets are scan-only."""
    since, until = wire.window(since, until)
    if type(max_records) is not int or not 1 <= max_records <= wire.MAX_RECORDS:
        raise wire.SourceError("bad_shape")
    request = {"since": wire.iso(since), "until": wire.iso(until),
               "max_records": max_records, "items": items}
    return _call(version, "map", request, deadline=deadline, pm_home=pm_home,
                 secrets=secret_values, limit=max_records, checkpoint=checkpoint,
                 hash_seed=hash_seed)


def first_difference(left, right):
    for before, after in zip(left, right):
        if before != after:
            return before["from"]
    if len(left) != len(right):
        return (left if len(left) > len(right) else right)[min(len(left), len(right))]["from"]
    return None


def map_pair(version, items, since, until, **kwargs):
    raw, records = map_once(version, items, since, until, **kwargs)
    second, repeated = map_once(version, items, since, until, hash_seed=1, **kwargs)
    if raw != second:
        raise wire.SourceError("not_deterministic", locator=first_difference(records, repeated))
    return raw, records


def map_twice(version, items, since, until, **kwargs):
    return map_pair(version, items, since, until, **kwargs)[1]


def run(version, since, until, secrets, *, limit=5, deadline=None, pm_home=None):
    """Fetch once, validate, map twice, then select the job's records."""
    _, items = fetch(version, since, until, secrets, deadline=deadline, pm_home=pm_home)
    records = map_twice(version, items, since, until, deadline=deadline, pm_home=pm_home,
                        secret_values=tuple(secrets.values()))
    return wire.pack(records, since, until, limit=limit)
