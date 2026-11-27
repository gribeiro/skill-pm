"""QA Sprint 13 (qa-s13-security): attack the masking rules mask-gaps-s12
added (a699f72): the password-assignment rule, the URL password rule, the
default-ignorable / combining-mark second look, whsec_/gldt-/glrt-, the
"name describes the secret" keep rule, and the new identifier checks
(project rename, squad lead and request session ids).

Used by tests/qa/test_security_s13.py; ``python3 scripts/qa/s13_security_lib.py
[text|transcript]`` prints the masking matrix (ok/FAIL, expected, case id,
kinds found).

Fake keys and passwords are built at run time from fragments
(scripts/qa/s11_secrets_lib.py ``make``/``rand``), so no file holds a
complete key literal. Masking cases call ``pmtool.text_mask`` /
``pmtool.transcript_mask`` of this checkout in-process (no DB). Standard
library only.
"""

import glob
import json
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s11_secrets_lib as s11  # noqa: E402
import s12_security_lib as s12  # noqa: E402
from pmtool import text_mask, transcript_mask  # noqa: E402

rand, make = s11.rand, s11.make
ALNUM, B64, URLSAFE = s11.ALNUM, s11.B64, s11.URLSAFE
UPPER, DIGITS = s11.UPPER, s11.DIGITS
HEX = "0123456789abcdef"

# Word fragments (no secret-looking literal in this file).
PASSWORD = "pass" + "word"
SECRET = "sec" + "ret"
TOKEN = "tok" + "en"


def pw(tag, n=24):
    """A random-looking password value (letters and digits)."""
    return rand("s13/" + tag, n)


def K(variant, tag):
    return make(variant, "s13/" + tag)


def insert(key, at, ch):
    return key[:at] + ch + key[at:]


# ------------------------------------------------------------ text cases
#
# Each case: {id, text, probes, expect, note}; expect "masked" (no probe may
# survive, also as a reader sees the text) or "kept" (the text must come
# back unchanged).

def text_cases():
    out = []

    def add(cid, text, probes, expect="masked", note=""):
        out.append({"id": cid, "text": text, "probes": probes,
                    "expect": expect, "note": note})

    P, PU = PASSWORD, PASSWORD.upper()

    # --- the assignment rule: quoting
    q = {
        "triple-dq": P + ' = """%s"""',
        "triple-sq": P + " = '''%s'''",
        "py-raw-prefix": P + ' = r"%s"',
        "py-bytes-prefix": P + " = b'%s'",
        "bash-ansi-c": "export DB_" + PU + "=$'%s'",
        "escaped-json": '{\\"' + P + '\\":\\"%s\\"}',
        "escaped-json-spaced": '{\\"db_' + P + '\\": \\"%s\\"}',
        "double-escaped-json": '{\\\\\\"' + P + '\\\\\\":\\\\\\"%s\\\\\\"}',
        "aws-secretstring": '"SecretString": "{\\"username\\":\\"app\\",'
                            '\\"' + P + '\\":\\"%s\\"}"',
        "smart-quotes": P + ": \u201c%s\u201d",
        "paren-value": P + " = (\"%s\")",
        "yaml-tag": P + ": !!str %s",
        "toml-inline-table": "db = { " + P + ' = "%s" }',
        "env-file-quoted-export": "export " + PU + "='%s' # prod",
        "go-struct": PU + ' string = "%s"',
        "csharp-verbatim": P + ' = @"%s";',
        "js-template": "const " + P + " = `%s`;",
        "ini-spaced": P + "   =   %s",
        "kv-tab": P + "\t%s",
    }
    for name, tmpl in q.items():
        v = pw("q-" + name)
        add("quote-" + name, tmpl % v, [v])

    # --- the assignment rule: values with punctuation (a generated
    # password; the value class stops at , ; & | ( ) < > [ ] { } quotes)
    punct = {"amp": "&", "semicolon": ";", "comma": ",", "pipe": "|",
             "paren": "(", "lt": "<", "bracket": "[", "brace": "{",
             "dquote-inside-sq": '"', "space": " "}
    for name, ch in punct.items():
        a, b = pw("p-%s-a" % name, 8), pw("p-%s-b" % name, 14)
        v = a + ch + b
        quote = "'" if name == "dquote-inside-sq" else '"'
        add("punct-quoted-" + name, P + ": " + quote + v + quote,
            [a, b], note="a quoted password holding %r" % ch)
    a, b = pw("p-bare-amp-a", 6), pw("p-bare-amp-b", 14)
    add("punct-bare-amp-short-head", "DB_" + PU + "=" + a + "&" + b,
        [a, b], note="unquoted: the part before & is under 12")

    # --- the assignment rule: random values the exemptions keep
    v = pw("dot-a", 6) + "." + pw("dot-b", 10)
    add("value-dotted", "DB_" + PU + "=" + v, [v],
        note="a random password with a '.' reads as a dotted name")
    v = "/" + pw("slash-start", 20)
    add("value-starts-with-slash", "DB_" + PU + "=" + v, [v[1:]],
        note="a base64 password starting with '/'")
    v = "." + pw("dot-start", 20)
    add("value-starts-with-dot", "DB_" + PU + "=" + v, [v[1:]])
    v = "~" + pw("tilde-start", 20)
    add("value-starts-with-tilde", "DB_" + PU + "=" + v, [v[1:]])
    v = "%" + pw("pct-start", 20)
    add("value-starts-with-percent", "DB_" + PU + "=" + v, [v[1:]])
    v = "{" + pw("brace-start", 20)
    add("value-starts-with-brace", P + ': "' + v + '"', [v[1:]])
    v = pw("example-in", 10) + "example" + pw("example-in2", 8)
    add("value-holds-example", "DB_" + PU + "=" + v, [v],
        note="a placeholder word inside a random value")
    v = "your" + pw("your-in", 16)
    add("value-holds-your", "DB_" + PU + "=" + v, [v])
    v = pw("short-11", 11)
    add("value-11-chars", "DB_" + PU + "=" + v, [v],
        note="under 12: documented as kept")
    v = "correct-horse-battery-staple"
    add("value-diceware", "DB_" + PU + "=" + v, [v],
        note="lower-case words joined by '-'")

    # --- the assignment rule: names
    names = {
        "password2": PU + "2=", "db-password-digit": "db_" + P + "1=",
        "camel-suffix-value": P + "Value=", "camel-suffix-prod":
        "db" + P.capitalize() + "Prod=", "secret-string": SECRET +
        "String=", "token-value": TOKEN + "Value=", "apikey-prod":
        "apiKeyProd=", "api-dot-key": "api.key=", "spring-dotted":
        "spring.datasource." + P + "=", "pass-phrase": "pass_phrase=",
        "pwd-upper": "MYSQL_PWD=", "apiKey": "apiKey=", "ApiKey":
        "ApiKey=", "x-api-key-name": "x_api_key=", "PGPASSWORD": "PG" + PU +
        "=", "storepass-flag": "keytool -storepass ", "keypass-flag":
        "keytool -keypass ", "single-dash-password": "psql -" + P + " ",
        "openssl-pass": "openssl rsa -passin pass:",
        "dbpass-joined": "DBPASS=", "auth-key": "auth_key=",
        "session-key": "session_key=", "cookie-secret": "cookie_" + SECRET +
        "=", "jwt-secret": "JWT_" + SECRET.upper() + "=", "bearer-name":
        "bearer=", "credentials-json": '"credentials": "',
        "access-key-id": "access_key_id=",
        "secret-access-key": SECRET + "_access_key=",
        "private-key-camel": "privateKey=", "refresh-token": "refresh_" +
        TOKEN + "=", "header-x-token": "X-Auth-" + TOKEN.capitalize() + ": ",
        "unicode-name-fullwidth": "\uff50\uff41\uff53\uff53\uff57\uff4f\uff52"
        "\uff44=", "zwsp-in-name": "pass\u200bword=",
        "upper-mixed": "PaSsWoRd=", "nbsp-sep": P + ":\u00a0",
        "fullwidth-colon": P + "\uff1a", "fullwidth-eq": P + "\uff1d",
        "line-sep-u2028": P + ":\u2028",
    }
    for name, prefix in names.items():
        v = pw("n-" + name)
        add("name-" + name, prefix + v, [v])

    # --- CLI flags, heredocs, shells
    v = pw("flag-quoted")
    add("flag-quoted-eq", 'mysql "--' + P + '=' + v + '" -h db', [v])
    v = pw("flag-docker")
    add("flag-docker-env", "docker run -e POSTGRES_" + PU + "=" + v +
        " postgres", [v])
    v = pw("flag-build-arg")
    add("flag-build-arg", "docker build --build-arg NPM_" + TOKEN.upper() +
        "=" + v + " .", [v])
    v = pw("flag-curl-u")
    add("flag-curl-user", "curl -u admin:" + v + " https://api.example.com",
        [v], note="curl -u user:password")
    v = pw("netrc")
    add("netrc", "machine api.example.com login deploy " + P + " " + v,
        [v], note="~/.netrc: name and value separated by a space")
    v = pw("flag-sshpass")
    add("flag-sshpass", "sshpass -p " + v + " ssh host", [v],
        note="a bare -p flag (documented as generic)")
    v = pw("heredoc")
    add("heredoc", "cat > .env <<EOF\nDB_" + PU + "=" + v + "\nEOF", [v])
    v = pw("heredoc-yaml")
    add("heredoc-yaml", "cat <<'YAML' | kubectl apply -f -\nstringData:\n"
        "  " + P + ": " + v + "\nYAML", [v])
    v = pw("powershell")
    add("powershell-env", "$env:DB_" + PU + ' = "' + v + '"', [v])
    v = pw("gh-secret")
    add("gh-secret-set", "gh secret set DB_" + PU + " --body " + v, [v],
        note="--body: the flag name holds no secret word")
    v = pw("k8s-literal")
    add("kubectl-from-literal", "kubectl create secret generic db "
        "--from-literal=" + P + "=" + v, [v])

    # --- line breaks
    v = pw("crlf-name")
    add("crlf-between-name-and-sep", P + "\r\n: " + v, [v],
        note="a line break before the separator (rare)")
    v = pw("cr-only")
    add("cr-only-line-end", "DB_" + PU + "=" + v + "\rNEXT=1", [v])

    # --- URL rule
    u = pw("url-hash", 20)
    add("url-pass-with-hash", "postgres://app:" + u[:10] + "#" + u[10:] +
        "@db.example.com/app", [u[:10], u[10:]])
    u = pw("url-q", 20)
    add("url-pass-with-question", "postgres://app:" + u[:10] + "?" + u[10:] +
        "@db.example.com/app", [u[:10], u[10:]])
    u = pw("url-sq", 20)
    add("url-pass-with-bracket", "postgres://app:" + u[:10] + "]" + u[10:] +
        "@db.example.com/app", [u[:10], u[10:]])
    u = pw("url-colon", 20)
    add("url-pass-with-colon", "postgres://app:" + u[:10] + ":" + u[10:] +
        "@db.example.com/app", [u[:10], u[10:]])
    u = pw("url-slash-at", 21)
    add("url-pass-slash-and-at", "postgres://app:" + u[:7] + "/" + u[7:14] +
        "@" + u[14:] + "@db.example.com:5432/app", [u[:7], u[7:14], u[14:]])
    u = pw("url-empty-user", 20)
    add("url-empty-user-redis", "redis://:" + u + "@cache.example.com:6379/0",
        [u], note="Redis URLs often have no user name")
    u = pw("url-empty-user-s", 20)
    add("url-empty-user-rediss", "rediss://:" + u +
        "@cache.example.com:6380", [u])
    u = pw("url-user-at", 20)
    add("url-user-holds-at", "smtp://alerts@example.com:" + u +
        "@smtp.example.com:587", [u], note="an e-mail address as user name")
    u = pw("url-user-pct", 20)
    add("url-user-pct-at", "smtp://alerts%40example.com:" + u +
        "@smtp.example.com:587", [u])
    u = pw("url-ipv6", 20)
    add("url-ipv6-host", "postgres://app:" + u + "@[2001:db8::10]:5432/app",
        [u])
    u = pw("url-ipv6-lo", 20)
    add("url-ipv6-loopback", "redis://app:" + u + "@[::1]:6379", [u])
    u = pw("url-amqps", 20)
    add("url-amqps", "amqps://app:" + u + "@mq.example.com/vhost", [u])
    u = pw("url-jdbc", 20)
    add("url-jdbc", "jdbc:postgresql://app:" + u + "@db.example.com/app",
        [u])
    u = pw("url-jdbc-q", 20)
    add("url-jdbc-query", "jdbc:postgresql://db.example.com/app?user=app&" +
        P + "=" + u, [u])
    u = pw("url-jdbc-semi", 20)
    add("url-jdbc-sqlserver", "jdbc:sqlserver://db.example.com;user=app;" +
        P + "=" + u + ";", [u])
    u = pw("url-pct-all", 20)
    add("url-pass-pct-encoded", "postgres://app:" + "".join(
        "%%%02X" % ord(c) for c in u) + "@db.example.com/app",
        [u[:10]], note="every character of the password %-encoded")
    u = pw("url-pct-at", 20)
    add("url-pass-pct40", "postgres://app:" + u[:10] + "%40" + u[10:] +
        "@db.example.com/app", [u[:10], u[10:]])
    u = pw("url-upper", 20)
    add("url-scheme-mixed-case", "PostgreSQL://app:" + u +
        "@db.example.com/app", [u])
    u = pw("url-long-scheme", 20)
    add("url-scheme-17-chars", "postgresqlasyncpg://app:" + u +
        "@db.example.com/app", [u])
    u = pw("url-sqlalchemy", 20)
    add("url-sqlalchemy", "postgresql+psycopg2://app:" + u +
        "@db.example.com/app", [u])
    u = pw("url-git", 20)
    add("url-git-https", "https://oauth2:" + u + "@gitlab.example.com/g/r.git",
        [u])
    u = pw("url-userinfo-only", 20)
    add("url-no-path-end", "mongodb://app:" + u + "@h1.example.com:27017,"
        "h2.example.com:27017/db?replicaSet=rs0", [u])
    u = pw("url-underscore-host", 20)
    add("url-underscore-host", "postgres://app:" + u + "@db_primary:5432/app",
        [u])
    u = pw("url-fullwidth-at", 20)
    add("url-fullwidth-at", "postgres://app:" + u +
        "\uff20db.example.com/app", [u], note="a full-width '@' (NFKC)")
    u = pw("url-newline", 20)
    add("url-in-quotes", "DATABASE_URL='postgres://app:" + u +
        "@db.example.com/app'", [u])

    # --- invisible marks (beyond Sprint 12's list)
    k, _ = K("sk-ant", "invis")
    marks = {
        "del": "\x7f", "bel": "\x07", "esc": "\x1b", "c1-nel": "\x85",
        "c1-csi": "\x9b", "c1-pad": "\x80", "line-sep": "\u2028",
        "hair-space": "\u200a", "word-joiner-many": "\u2060\u2060\u2060",
        "invisible-times": "\u2062", "khmer-vowel": "\u17b4",
        "tag-a": "\U000e0041", "vs-supplement": "\U000e0100",
        "combining-on-digit": "\u0308", "enclosing-circle": "\u20dd",
        "mongolian-fvs": "\u180b", "hangul-choseong-filler": "\u115f",
        "object-replacement": "\ufffc", "replacement-char": "\ufffd",
        "nul": "\x00",
    }
    for name, ch in marks.items():
        own, _ = K("sk-ant", "invis-" + name)
        key = insert(own, 20, ch)
        add("invis-" + name, "key " + key, [own[21:37], own[-16:]])
    own, _ = K("ghp", "invis-ghp-cgj")
    add("invis-ghp-prefix-split", "gh\u034fp_" + own[4:], [own[4:18]],
        note="a mark inside the prefix")
    own, _ = K("sk-proj", "invis-fullwidth-mark")
    add("invis-fullwidth-plus-cgj", "".join(
        chr(ord(c) + 0xFEE0) + "\u034f" if "!" <= c <= "~" else c
        for c in own), [own[16:30]])

    # --- provider formats
    s = rand("s13/whsec-b64", 32, B64)
    add("whsec-base64", "wh" + "sec_" + s, [s[:20]],
        note="whsec_ followed by base64 (+ and /)")
    s = rand("s13/whsec-quoted", 32)
    add("whsec-in-env", "STRIPE_WEBHOOK_" + SECRET.upper() + "=wh" + "sec_" +
        s, [s])
    s = rand("s13/gldt-lower", 20, "abcdefghijklmnopqrstuvwxyz")
    add("gldt-all-lower", "gl" + "dt-" + s, [s],
        note="a lower-case-only token reads as a slug (by design)")
    s = rand("s13/glrt-routable", 27, URLSAFE)
    add("glrt-routable", "glr" + "t-t1_" + s, [s[:20]],
        note="GitLab routable runner token (t1_)")
    s = rand("s13/glpat-routable", 27, URLSAFE)
    add("glpat-routable-dot", "gl" + "pat-" + s + ".01.0i1bc7xyz", [s[:20]])
    s = rand("s13/glcbt", 24, URLSAFE)
    add("glcbt", "gl" + "cbt-" + s, [s[:20]], note="CI job token")
    s = rand("s13/glsoat", 24, URLSAFE)
    add("glsoat", "gl" + "soat-" + s, [s[:20]])

    # --- over-masking: ordinary agent text that must stay as written
    sha = rand("s13/sha", 40, HEX)
    keep = {
        "git-sha-40": "Merged " + sha + " into main",
        "git-sha-short": "fix in " + sha[:7] + " and " + sha[:12],
        "git-log-line": sha[:7] + " Mask " + PASSWORD + " forms (mask-gaps)",
        "uuid": "session 3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b",
        "uuid-after-session-id": "session_id: 3f2a9c1e-7b4d-4e8a-9f10-"
        "2c3d4e5f6a7b",
        "iso-time": "started 2026-11-27T18:51:07Z, done 2026-11-27T19:02:44Z",
        "token-expires-at": TOKEN + "_expires_at: 2026-11-27T10:37:22Z",
        "token-expires-at-frac": TOKEN + "_expires_at: "
        "2026-11-27T10:37:22.123456+00:00",
        "token-expires-epoch": TOKEN + "_expires_at: 1764239842",
        "token-expires-rfc": TOKEN + "_expires_at: Fri, 27 Nov 2026 10:37:22 "
        "GMT",
        "token-issued-at-json": json.dumps({TOKEN + "_issued_at":
                                            "2026-11-27T10:37:22Z",
                                            TOKEN + "_type": "Bearer",
                                            "expires_in": 3600}),
        "secret-rotated-date": SECRET + "_rotated: 2026-11-27",
        "token-hash-sha256": TOKEN + "_hash: " + rand("s13/h256", 64, HEX),
        "fix-token-refresh-sha": "fix " + TOKEN + "-refresh: " + sha,
        "secret-id-uuid": SECRET + "_id: 3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b",
        "password-changed-at": PASSWORD + "_changed_at: 2026-11-27T10:00Z",
        "prose-password": "If the user forgets their " + PASSWORD +
        ", the reset " + TOKEN + " is mailed; never log the " + SECRET + ".",
        "prose-colon": "Note on " + PASSWORD + "s: they are hashed with "
        "bcrypt, cost 12.",
        "prose-token-limit": "The " + TOKEN + " limit is 200000 per request; "
        + TOKEN + "s: 4096 max.",
        "prose-secret-scanning": "Turn on " + SECRET + "-scanning: GitHub "
        "push protection blocks key-shaped strings.",
        "code-getpass": PASSWORD + " = getpass()",
        "code-getpass-prompt": PASSWORD + ' = getpass.getpass("' +
        PASSWORD.capitalize() + ': ")',
        "code-type-hint": "def login(user: str, " + PASSWORD + ": str, " +
        TOKEN + ": str | None = None) -> bool:",
        "code-type-hint-optional": TOKEN + ": Optional[str] = None",
        "code-env-ref": "DB_" + PASSWORD.upper() + "=${DB_" +
        PASSWORD.upper() + "}",
        "code-env-ref-default": "DB_" + PASSWORD.upper() + "=${DB_" +
        PASSWORD.upper() + ":-}",
        "code-os-environ": SECRET + ' = os.environ["' + SECRET.upper() + '"]',
        "code-os-environ-get": TOKEN + ' = os.environ.get("GITHUB_' +
        TOKEN.upper() + '", "")',
        "code-settings": SECRET + "_key = settings.SECRET_KEY",
        "code-request-form": PASSWORD + " = request.form['" + PASSWORD + "']",
        "code-subshell": TOKEN.upper() + "=$(gh auth " + TOKEN + ")",
        "code-gha-secret": PASSWORD + ": ${{ secrets.DB_" +
        PASSWORD.upper() + " }}",
        "code-compare": "if " + PASSWORD + " == confirm_" + PASSWORD + ":",
        "code-hash-call": PASSWORD + "_hash = bcrypt.hashpw(" + PASSWORD +
        ".encode(), salt)",
        "code-dataclass": "    api_key: str = field(repr=False)",
        "code-kwarg-var": "client = Client(api_key=api_key, " + TOKEN +
        "=self." + TOKEN + ")",
        "code-js-destructure": "const { " + TOKEN + ", " + SECRET + " } = "
        "await getCredentials();",
        "code-masked-literal": '"' + PASSWORD + '": "********"',
        "code-k8s-secretkeyref": "valueFrom: {" + SECRET + "KeyRef: {name: "
        "db-creds, key: " + PASSWORD + "}}",
        "cli-help-flag": "  --" + PASSWORD + " " + PASSWORD.upper() +
        "   the " + PASSWORD + " to use (default: prompt)",
        "cli-help-token": "  --" + TOKEN + " TOKEN, -t TOKEN   API " + TOKEN,
        "cli-help-file": "  --" + TOKEN + "-file PATH   read the " + TOKEN +
        " from PATH",
        "cli-docker-stdin": "echo $CR_PAT | docker login ghcr.io -u me "
        "--" + PASSWORD + "-stdin",
        "cli-docker-stdin-host": "docker login --" + PASSWORD + "-stdin "
        "registry.example.com",
        "cli-api-key-var": "pm model add x --api-key-env ANTHROPIC_API_KEY",
        "cli-pm-set-key": "pm model set-key NAME (reads the key from stdin)",
        "cli-token-ttl": "--" + TOKEN + "-ttl 3600 --" + SECRET + "-name "
        "db-creds",
        "url-plain": "https://github.com/org/repo/pull/123#issuecomment-1",
        "url-user-only": "ssh://git@github.com:22/org/repo.git",
        "url-port-path-at": "http://localhost:8080/users/@me",
        "url-npm-scope": "https://registry.npmjs.org/@types/node/-/node-"
        "22.1.0.tgz",
        "url-port-at-version": "https://example.com:8443/pkg@v2",
        "url-placeholder": "postgres://user:" + PASSWORD + "@localhost/db",
        "url-env-ref": "postgres://app:${DB_" + PASSWORD.upper() +
        "}@db/app",
        "url-query-plain": "https://example.com/search?q=" + TOKEN +
        "+refresh&page=2",
        "email": "mail qa@example.com or ops+alerts@corp.example.org",
        "email-in-angle": "From: Dev Team <dev@example.com>",
        "path-unix": "/Users/dev/projects/app/" + SECRET + "s/" + TOKEN +
        "_store.py",
        "path-secret-file": TOKEN + "_file=/run/" + SECRET + "s/db_" +
        PASSWORD,
        "path-windows": "C:\\Users\\dev\\." + SECRET + "s\\" + TOKEN + ".txt",
        "path-relative": "see pmtool/" + SECRET + "_columns.py and "
        "tests/test_text_mask.py",
        "slug-like": "fix-" + TOKEN + "-refresh-for-oauth2-clients-2026",
        "task-id": "servicepm--qa-bug-" + PASSWORD + "-forms-not-masked",
        "label-list": "labels: qa, bug, security, " + SECRET + "-scan",
        "semver": TOKEN + "izers==0.21.0 " + SECRET + "storage==3.3.3",
        "pm-env": "PM_DB=/tmp/x PM_HOME=/tmp/h CHECK_JOBS=4",
        "base64-image": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAA",
        "hex-color": "color: #1a2b3c; --" + TOKEN + "-bg: #4d5e6f",
        "version-hash": "built from " + sha[:12] + " (2026-11-27)",
        "go-test": "TestPassw" + "ordResetToken2026Expiry",
        "md-table": "| " + PASSWORD + " | " + TOKEN + " | " + SECRET + " |",
        "md-code-assign": "`" + PASSWORD + "=`" + " and `" + TOKEN + ":`",
        "masked-already": "DB_" + PASSWORD.upper() + "=[masked]",
        "html-input": '<input type="' + PASSWORD + '" name="' + PASSWORD +
        '" value="">',
        "xml-attr-placeholder": '<add key="Db' + PASSWORD.capitalize() +
        '" value="%DB_' + PASSWORD.upper() + '%"/>',
        "token-count": "input_" + TOKEN + "s=1532 output_" + TOKEN +
        "s=812 cache_read_" + TOKEN + "s=20480",
        "secret-name-k8s": SECRET + "Name: web-tls-cert-2026",
        "rate-limit": "x-ratelimit-remaining-" + TOKEN + "s: 79000",
    }
    for name, text in keep.items():
        add("keep-" + name, text, [], "kept")
    return out


def visible(text):
    """As s12_security_lib.visible, plus control characters (Cc other than
    tab, CR and LF): a terminal and the board show them as nothing."""
    out = []
    for ch in s12.visible(text):
        if unicodedata.category(ch) == "Cc" and ch not in "\t\r\n":
            continue
        out.append(ch)
    return "".join(out)


def leaks(probes, got):
    """Probes found in ``got`` as stored, or as a reader sees it."""
    seen = visible(got)
    return [p for p in probes if p and (p in got or p in seen)]


def run_text_case(c, masker="text"):
    """(result_text, leaked_probes, changed)"""
    t = c["text"]
    if masker == "text":
        got = text_mask.mask_text(t)
    else:
        got = str(transcript_mask.mask(t))
    return got, leaks(c["probes"], got), got != t


def matrix(masker="text"):
    rows = []
    for c in text_cases():
        got, leaked, changed = run_text_case(c, masker)
        ok = (not leaked) if c["expect"] == "masked" else (not changed)
        rows.append({"id": c["id"], "expect": c["expect"], "ok": ok,
                     "leaked": len(leaked), "changed": changed,
                     "got": got if not ok else "", "note": c["note"]})
    return rows


# ------------------------------------------------------------ repo samples

# The QA reports of Sprints 9-12 and every change note (later reports are
# left out: they describe this attack and may quote its shapes).
SAMPLE_GLOBS = ("docs/qa/sprint-9*.md", "docs/qa/sprint-1[0-2]*.md",
                "docs/qa/sprint-9/*.md", "docs/qa/sprint-1[0-2]/*.md",
                "docs/qa/checklist.md", "changes/*.md")


def CASES_BY_ID():
    return {c["id"]: c for c in text_cases()}


def sample_chunks():
    """``[(label, text)]``: paragraphs of this repo's QA reports and change
    notes (real task text written by agents), at most 4,000 characters
    each."""
    out = []
    for pat in SAMPLE_GLOBS:
        for path in sorted(glob.glob(os.path.join(ROOT, pat))):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            rel = os.path.relpath(path, ROOT)
            for i, para in enumerate(re.split(r"\n\s*\n", text)):
                para = para.strip()
                if para:
                    out.append(("%s#%d" % (rel, i), para[:4000]))
    return out


def changed_chunks():
    """Sample chunks ``mask_text`` changes: ``[(label, before, after)]``."""
    out = []
    for label, t in sample_chunks():
        got = text_mask.mask_text(t)
        if got != t:
            out.append((label, t, got))
    return out


# ------------------------------------------------------------ identifiers

def identifier_cases():
    """``[(id, value, expect)]`` for text_mask.check_identifier /
    check_session_id: "refused" or "accepted"."""
    akia = K("akia", "ident-akia")[0]
    low = akia.lower()
    ghp = K("ghp", "ident-ghp")[0]
    ant = K("sk-ant", "ident-ant")[0]
    proj = K("sk-proj", "ident-proj")[0]
    return [
        ("akia-lower", low, "refused"),
        ("akia-lower-dash-prefix", "rotate-" + low, "refused"),
        ("akia-lower-dot-prefix", "team." + low, "refused"),
        ("akia-lower-underscore-prefix", "rotate_" + low, "refused"),
        ("akia-lower-digit-suffix", low + "2", "refused"),
        ("akia-lower-letter-prefix", "x" + low, "refused"),
        ("akia-mixed-case", low[:8] + akia[8:], "refused"),
        ("ghp-lower", ghp.lower(), "refused"),
        ("ghp-as-is", ghp, "refused"),
        ("sk-ant", ant, "refused"),
        ("sk-ant-lower", ant.lower(), "refused"),
        ("sk-proj-lower", proj.lower(), "refused"),
        ("sk-ant-dot-split", ant[:30] + "." + ant[30:], "refused"),
        ("whsec", "wh" + "sec_" + rand("s13/id-whsec", 32), "refused"),
        ("glrt", "glr" + "t-" + rand("s13/id-glrt", 20, URLSAFE), "refused"),
        ("uuid", "3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b", "accepted"),
        ("plain-slug", "qa-s13-security", "accepted"),
        ("word-akia", "akiak-is-a-word", "accepted"),
    ]


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "text"
    if which == "samples":
        for label, before, after in changed_chunks():
            print("CHANGED", label)
            print("  before:", before[:600].replace("\n", "\\n"))
            print("  after: ", after[:600].replace("\n", "\\n"))
        sys.exit(0)
    if which == "ident":
        for cid, v, exp in identifier_cases():
            print("%-32s %-9s ident=%s" % (
                cid, exp, ",".join(text_mask.identifier_kinds(v)) or "-"))
        sys.exit(0)
    rows = matrix(which)
    for r in rows:
        print("%-5s %-7s %-40s %s %s" % ("ok" if r["ok"] else "FAIL",
                                         r["expect"], r["id"], r["note"],
                                         repr(r["got"][:160])
                                         if r["got"] else ""))
    print(json.dumps({"fail": [r["id"] for r in rows if not r["ok"]]}))
