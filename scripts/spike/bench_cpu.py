#!/usr/bin/env python3
"""Wall and CPU time of pm commands (tech-stack spike; throwaway).

    bench_cpu.py N DB PROJECT

Runs each command N times against DB (a copy you made: bench_serve.py
build) and prints median and p10 wall time and median CPU time (user + sys
of the child), which depends far less on the machine's load than wall
time; the load average is printed before and after. It refuses to run
without a temp HOME, PM_HOME and PM_DB, and on a database in a real pm
home (bench_guard.py). Standard library only.
"""

import os
import resource
import statistics as st
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bench_guard  # noqa: E402

ROOT = str(bench_guard.ROOT)


def main(argv):
    if len(argv) != 4:
        sys.exit(__doc__)
    n, dbp, proj = int(argv[1]), os.path.abspath(argv[2]), argv[3]
    bench_guard.check([dbp])
    env = dict(os.environ, PM_DB=dbp)
    pm = [os.path.join(ROOT, "bin", "pm")]
    cmds = [("python3 -c pass", ["python3", "-c", "pass"]),
            ("import pmtool.cli", ["python3", "-c", "import sys; sys.path."
                                   "insert(0, %r); import pmtool.cli" % ROOT]),
            ("pm --version", pm + ["--version"]),
            ("pm --no-plugins -p P status",
             pm + ["--no-plugins", "-p", proj, "status"]),
            ("pm -p P status", pm + ["-p", proj, "status"]),
            ("pm -p P --json next", pm + ["-p", proj, "--json", "next"]),
            ("pm -p P task list", pm + ["-p", proj, "task", "list"]),
            ("pm -p P stats", pm + ["-p", proj, "stats"]),
            ("pm -p P stats --sprint all",
             pm + ["-p", proj, "stats", "--sprint", "all"])]
    print("load before", [round(x, 1) for x in os.getloadavg()])
    for name, c in cmds:
        w, cpu = [], []
        for _ in range(n):
            r0 = resource.getrusage(resource.RUSAGE_CHILDREN)
            t = time.perf_counter()
            r = subprocess.run(c, env=env, cwd=ROOT, capture_output=True)
            w.append((time.perf_counter() - t) * 1000)
            r1 = resource.getrusage(resource.RUSAGE_CHILDREN)
            cpu.append(((r1.ru_utime - r0.ru_utime)
                        + (r1.ru_stime - r0.ru_stime)) * 1000)
        w.sort()
        print("%-30s rc=%d wall med %7.1f  p10 %7.1f  cpu med %7.1f ms"
              % (name, r.returncode, st.median(w), w[max(0, int(.1 * n))],
                 st.median(cpu)))
    print("load after", [round(x, 1) for x in os.getloadavg()])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
