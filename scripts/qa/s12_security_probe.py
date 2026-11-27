"""QA Sprint 12 (qa-s12-security): quick in-process probes, printed.

    python3 scripts/qa/s12_security_probe.py idents

No DB, no server: calls pmtool.text_mask of this checkout. Fake keys are
built from fragments (s11_secrets_lib.make). Standard library only.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s11_secrets_lib as l  # noqa: E402
from pmtool import text_mask as tm  # noqa: E402

ORDINARY_IDENTS = [
    "rotate-aws-secret-access-key-2026", "feature/token-refresh-v2",
    "pm/fix-password-reset-Q4x2026abc", "Sprint 12 (token: refresh)",
    "password: reset bugs", "secret-scanning", "gpt-4o-2024-08-06",
    "meta-llama/Llama-3.1-70B-Instruct",
    "Qwen/Qwen2.5-Coder-32B-Instruct-GPTQ-Int4",
    "https://llm.example.com/v1?api-version=2024-10-21", "max_tokens",
    "src/auth/**", "Sprint token: 2026-11-27T10:00Z", "pm/qa-s12-security",
    "claude-opus-5-5@20261101",
    "accounts/fireworks/models/llama-v3p1-405b-instruct",
    "pm/token-bucket-Ratelimit2026",
]


def idents():
    for v in ORDINARY_IDENTS:
        print("ordinary %-55r %s" % (v, tm.identifier_kinds(v)))
    k = l.make("akia", "s12/probe")[0]
    g = l.make("ghp", "s12/probe")[0]
    s = l.make("sk-proj", "s12/probe")[0]
    rows = {
        "akia lower": k.lower(),
        "akia lower dash": (k[:8] + "-" + k[8:]).lower(),
        "akia cgj": k[:8] + "͏" + k[8:],
        "akia lower cgj": (k[:8] + "͏" + k[8:]).lower(),
        "ghp cgj": "pm/" + g[:10] + "͏" + g[10:],
        "ghp zwsp": "pm/" + g[:10] + "​" + g[10:],
        "ghp lower": g.lower(),
        "sk-proj cgj": "Sprint " + s[:12] + "͏" + s[12:],
        "sk-proj fullwidth": "".join(chr(ord(c) + 0xFEE0) for c in s),
        "sk-proj percent": "".join("%%%02X" % ord(c) for c in s),
        "akia percent lower": "".join("%%%02x" % ord(c) for c in k.lower()),
    }
    for name, v in rows.items():
        print("secret   %-20s %s" % (name, tm.identifier_kinds(v)))


if __name__ == "__main__":
    {"idents": idents}[sys.argv[1] if len(sys.argv) > 1 else "idents"]()
