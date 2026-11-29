"""The masking gaps QA found in Sprint 11 (mask-gaps-s11), closed:

* identifier-like fields (slugs, labels, branch names, sprint, view and
  squad names, squad scopes, view definitions, model fields, pref keys)
  refuse a secret; pref values are masked; commit subjects read from git
  are masked when read (pmtool/secret_columns.py, text_mask.check_identifier);
* more formats: AWS secret access keys, URL passwords, ``?token=`` values,
  ``password=`` assignments with a random-looking value, more provider
  keys, two private-key body lines alone (pmtool/mask_rules.py);
* splitting: zero-width and other format characters, full-width forms,
  backslash-newline, ``\\uXXXX`` and ``%XX`` escapes (mask_rules.normalised).

Every fake key is built from parts at run time, so no file holds one.
Ordinary text stays as written (negative cases per rule), and masking
stays linear on a 300 KB single-token input.
"""
import hashlib
import json
import os
import sqlite3
import time
import unittest
from unittest import mock

from pmtool import (db, doctor_cli, gitlinks, gitops, mask_rules, models,
                    prefs, squads, text_mask, transcript_mask as tm, views)
from tests.test_cli import CLITestCase
from tests.test_gitops import commit, git, init_repo

ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
B64 = ALNUM + "+/"
UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
HEX = "0123456789abcdef"


def rand(tag, n, alphabet=ALNUM):
    """``n`` characters of ``alphabet``, fixed per ``tag``, mixing classes
    like a real key."""
    out, i = [], 0
    while len(out) < n:
        for b in hashlib.sha256(("%s/%d" % (tag, i)).encode()).digest():
            if len(out) < n:
                out.append(alphabet[b % len(alphabet)])
        i += 1
    s = "".join(out)
    if alphabet in (ALNUM, B64) and n >= 8:
        s = "Q7" + s[2:-2] + "z9"
    return s


def akia(tag):
    return "AK" + "IA" + "Q7" + rand(tag, 14, UPPER)


def aws_secret(tag):
    return "Ab/" + rand(tag, 37, B64)


def provider_keys():
    """{kind: a fake key of that kind}."""
    return {
        "Stripe key": "sk" + "_live_" + rand("stripe", 24),
        "Stripe restricted key": "rk" + "_live_" + rand("rk", 24),
        "Stripe test key": "sk" + "_test_" + rand("sktest", 24),
        "GitLab token": "gl" + "pat-" + rand("glpat", 20),
        "GitLab deploy token": "gl" + "dt-" + rand("gldt", 20),
        "GitLab runner token": "gl" + "rt-" + rand("glrt", 20),
        "Stripe webhook secret": "wh" + "sec_" + rand("whsec", 32),
        "GitHub OAuth": "gh" + "o_" + rand("gho", 36),
        "GitHub server": "gh" + "s_" + rand("ghs", 36),
        "Slack app token": "xa" + "pp-1-" + rand("xapp", 30, UPPER + "-"),
        "Slack webhook": "https://hooks.slack" + ".com/services/T" +
                         rand("t", 8, UPPER) + "/B" + rand("b", 8, UPPER) +
                         "/" + rand("hook", 24),
        "Google OAuth": "ya" + "29." + rand("ya29", 40),
        "OpenAI project key": "sk-" + "proj-" + rand("proj", 48),
        "Anthropic key": "sk-" + "ant-api03-" + rand("ant", 80),
        "npm token": "np" + "m_" + rand("npm", 36),
        "PyPI token": "py" + "pi-AgEIcHlwaS5vcmc" + rand("pypi", 60),
        "SendGrid key": "S" + "G." + rand("sg1", 22) + "." + rand("sg2", 43),
        "Twilio key": "S" + "K" + rand("twilio", 32, HEX),
        "DigitalOcean token": "do" + "p_v1_" + rand("do", 64, HEX),
        "Hugging Face token": "h" + "f_" + rand("hf", 34),
    }


def pem_body(tag, n):
    return [rand("%s/%d" % (tag, i), 64, B64) for i in range(n)]


MASKERS = (("task text", text_mask.mask_text), ("transcript", tm.mask))


class Formats(unittest.TestCase):
    def check(self, text, secret, want=None):
        for name, mask in MASKERS:
            with self.subTest(masker=name, text=text[:50]):
                out = mask(text)
                self.assertNotIn(secret, out)
                if want is not None:
                    self.assertEqual(out, want)

    def test_aws_credentials_file(self):
        s = aws_secret("ini")
        ini = ("[default]\naws_access_key_id = %s\naws_secret_access_" +
               "key = %s\nregion = eu-west-1") % (akia("ini"), s)
        self.check(ini, s, "[default]\naws_access_key_id = [masked]\n"
                           "aws_secret_access_key = [masked]\n"
                           "region = eu-west-1")
        self.assertIn("AWS secret key", text_mask.kinds(ini))
        # env style, JSON, and a CSV row next to the key id
        self.check("AWS_SECRET_ACCESS_" + "KEY=" + s, s)
        self.check(json.dumps({"SecretAccessKey": s,
                               "AccessKeyId": akia("j")}), s)
        self.check("%s,%s" % (akia("csv"), s), s)

    def test_url_password(self):
        pw = rand("dburl", 20)
        url = "DATABASE_URL=postgres://qa_admin:%s@db.example.com:5432/app"
        self.check(url % pw, pw, url % "[masked]")
        self.assertEqual(text_mask.kinds(url % pw), ["URL password"])
        # an unencoded '/' or '@' in the password (as pasted): all of it
        for p in (pw[:10] + "/" + pw[10:], pw[:10] + "@" + pw[10:],
                  pw[:6] + "/" + pw[6:12] + "@" + pw[12:]):
            with self.subTest(p=p):
                self.check(url % p, pw[10:], url % "[masked]")
                self.check(url % p, pw[:6], url % "[masked]")
        self.check("mongodb+srv://app:%s@cluster.example.net:27017/db"
                   % (pw[:10] + "@" + pw[10:]), pw[10:],
                   "mongodb+srv://app:[masked]@cluster.example.net:27017/db")

    def test_url_password_hash_empty_user_ipv6(self):
        # qa-bug-url-password-hash-empty-user-ipv6
        pw = rand("dburl2", 20)
        for ch in "#?]:[":
            p = pw[:10] + ch + pw[10:]
            with self.subTest(ch=ch):
                self.check("postgres://app:%s@db.example.com/app" % p,
                           pw[10:], "postgres://app:[masked]@db.example.com"
                                    "/app")
        for url, want in (
                ("redis://:%s@cache.example.com:6379/0",
                 "redis://:[masked]@cache.example.com:6379/0"),
                ("rediss://:%s@cache.example.com:6380",
                 "rediss://:[masked]@cache.example.com:6380"),
                ("smtp://alerts@example.com:%s@smtp.example.com:587",
                 "smtp://alerts@example.com:[masked]@smtp.example.com:587"),
                ("postgres://app:%s@[2001:db8::10]:5432/app",
                 "postgres://app:[masked]@[2001:db8::10]:5432/app"),
                ("redis://app:%s@[::1]:6379", "redis://app:[masked]@[::1]:6379"),
                ("redis://app:%s@[fe80::1%%25en0]/", None),
                ("postgresqlasyncpg://app:%s@db.example.com/app", None)):
            with self.subTest(url=url):
                self.check(url % pw, pw, want)
        # no password: kept
        for t in ("http://localhost:8080?next=bob@example.com",
                  "http://localhost:8080#me@example.com",
                  "http://[::1]:8080/@alice and https://user@[2001:db8::1]/x",
                  "ssh://git@github.com:22/org/repo.git@v1"):
            self.assertEqual(text_mask.mask_text(t), t)

    def test_url_query_token(self):
        tok = rand("query", 32)
        self.check("https://api.example.com/v1/items?tok" + "en=" + tok +
                   "&page=2", tok, "https://api.example.com/v1/items?token="
                   "[masked]&page=2")

    def test_password_assignments(self):
        pw = rand("envpw", 24)
        self.check("DB_PASS" + "WORD=" + pw, pw, "DB_PASSWORD=[masked]")
        self.check("db_password = " + pw, pw)
        self.check("password: " + pw, pw)
        body = json.dumps({"db": {"user": "app", "pass" + "word": pw}})
        out = text_mask.mask_text(body)
        self.assertNotIn(pw, out)
        self.assertEqual(json.loads(out)["db"],
                         {"user": "app", "password": "[masked]"})

    def test_provider_keys(self):
        for kind, key in provider_keys().items():
            with self.subTest(kind=kind):
                self.check("use " + key + " now", key, "use [masked] now")
                self.assertTrue(text_mask.kinds(key))

    def test_whsec_base64(self):
        # qa-bug-whsec-base64-secret-partly-kept: Svix-format webhook
        # secrets are base64 (+ / and = padding), masked whole
        s = rand("svix", 32, B64)
        for sec in ("wh" + "sec_" + s[:3] + "/" + s[3:],
                    "wh" + "sec_" + s[:5] + "+" + s[5:20] + "/" + s[20:],
                    "wh" + "sec_+" + s[:30] + "=",
                    "wh" + "sec_" + s[:39] + "=="):
            with self.subTest(sec=sec):
                self.check("SIGNING " + sec + " end", sec,
                           "SIGNING [masked] end")
        # a path after the prefix is not a secret
        for t in ("whsec_/docs/webhooks/verifying-payloads-with-svix",
                  "whsec_rotation_policy_doc/v2"):
            self.assertEqual(text_mask.mask_text(t), t)

    def test_two_key_lines_alone(self):
        a, b = pem_body("pair", 2)
        for text in ("%s\n%s" % (a, b), "%s\n%s\n" % (a, b),
                     "sed -n 4,5p key.pem\n%s\n%s\n$ " % (a, b)):
            self.check(text, a[8:28])
            self.check(text, b[8:28])


class NotOverMasked(unittest.TestCase):
    """Negative cases for every new rule."""

    ORDINARY = [
        # git SHAs, UUIDs, hashes, also next to an AWS key id's name
        "aws_access_key_id is read from 973c47a1d2e3f4a5b6c7d8e9f0a1b2c3d4e"
        "5f6a7",
        "commit 41ed06408e468a7365cc628ee038a529f3baa3c6 (aws docs)",
        "session 3f2b8c1e-9a4d-4e7b-8c2a-1d5e6f7a8b9c resumed",
        # placeholders in docs
        "keys look like sk-ant-api03-… or sk-ant-api03-... (see docs)",
        "the Stripe key starts with sk" + "_live_ and is 32+ characters",
        "hf_hub_download, npm_config_cache, SK_FLAGS, glpat- prefix",
        "webhook secrets start with whsec_; gldt-, glrt- and glptt- tokens",
        "glrt-runner-for-the-docs-site and whsec_rotation_policy_doc",
        # URLs with no password, or a placeholder one
        "ssh://git@github.com/acme/app.git and https://user@host/path",
        "postgres://user:password@localhost/db",
        "postgres://app:${DB_PASS}@db:5432/app and mysql://root:<pw>@h/x",
        "https://example.com/docs?page=2&sort=desc#tokens",
        # a port then a path with an '@' (not user:password@host)
        "http://localhost:8080/@alice and https://mastodon.social/@bob",
        "https://docs.example.com:443/people/@carol/posts and "
        "https://a:b@host/path/@dave",
        "GET /api/items?token=<token>&key=abc",
        # assignments whose value is not random
        "password=<yours>; password=$DB_PASSWORD; password: changeme",
        "DB_PASSWORD=/run/secrets/db_password",
        "PM_DB=/tmp/x CHECK_JOBS=4 PM_SECRETS=file KEY_RUN=16",
        "secret_key = settings.SECRET_KEY",
        "token=GH_TOKEN_NAME api_key: none secret: my-app-secret-name",
        "The token is refreshed every hour; the secret is in the vault.",
        "password_min_length: 12, token_ttl=3600",
        # a longer word that contains a secret word is not its name
        "?author=johnsmith12345&design=abcdef123456 tokenizer: "
        "bertBase12345x secretary=Q7abcdefghij9",
        # base64 that is not two lone key lines
        "\n".join(("%064x" % (i * 7919)) for i in range(1, 3)),
        "\n".join(rand("b76/%d" % i, 76, B64) for i in range(2)),
        # MIME base64 (76 per line) is not a key body (64 or 70)
        "\n".join(rand("mime/%d" % i, 76, B64) for i in range(6)),
        "-----BEGIN CERTIFICATE-----\n" + "\n".join(pem_body("cert", 2)) +
        "\n-----END CERTIFICATE-----",
        "fixture: " + rand("fix", 64, B64),
        # ordinary Unicode and escapes
        "Résumé → naïve café; 100% done; C:\\Users\\me\\",
        "export X=1 \\\n  Y=2",
    ]

    def test_ordinary_text(self):
        for t in self.ORDINARY:
            with self.subTest(text=t[:50]):
                self.assertEqual(text_mask.mask_text(t), t)
                self.assertEqual(text_mask.kinds(t), [])

    def test_random_value(self):
        self.assertTrue(mask_rules.random_value(rand("rv", 16)))
        self.assertTrue(mask_rules.random_value("hunter2hunter2"))
        for v in ("file", "/tmp/some/long/path", "settings.SECRET_KEY",
                  "MY_SECRET_NAME", "refreshed-every-hour", "<token>",
                  "${{ secrets.TOKEN }}", "$DB_PASSWORD", "changeme123456",
                  "your-password-here", "xxxxxxxxxxxxxxxx", "123456789012"):
            with self.subTest(v=v):
                self.assertFalse(mask_rules.random_value(v))


PW = "pass" + "word"


def _assign_cases():
    """(text, secret or None): one table for the password forms that
    must be masked and the ordinary values after a secret-like name that
    must be kept (qa-bug-password-forms-not-masked and
    qa-bug-overmask-values-after-secret-names together)."""
    v = rand("assign-table", 24)
    o = "weekly-report-2026-11"     # an ordinary value
    sha = rand("sha-table", 40, HEX)
    uuid = "3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b"
    masked = [
        "DB_" + PW.upper() + "=" + v, "mysql --" + PW + "=" + v + " -h db",
        "mysql --" + PW + " " + v + " -h db", "DB_PASS=" + v,
        "MYSQL_PASS=" + v, "smtp_pass: " + v,
        "<" + PW + ">" + v + "</" + PW + ">",
        "<add key=\"Db" + PW.capitalize() + "\" value=\"" + v + "\" />",
        "<input type=\"" + PW + "\" name=\"" + PW + "\" value=\"" + v +
        "\">",
        "'" + PW + "' => '" + v + "'", PW + " => " + v,
        PW + " := \"" + v + "\"", PW + "=`" + v + "`",
        PW + ":     " + v, PW + ":\t\t" + v,
        "pass" + "phrase=" + v, "signing_key=" + v, "encryption_key=" + v,
        "master_key=" + v, "private-key=" + v, "--api-key " + v,
        "client_" + "secret: " + v, "tok" + "en: " + sha,
        "api_key: " + uuid, "refresh_tok" + "en=" + sha,
        "sec" + "ret_key = \"" + v + "\"",
    ]
    kept = [
        "tok" + "en_expires_at: 2026-11-27T10:37:22Z",
        "tok" + "en_issued_at=2026-11-27T10:00+01:00",
        "fix tok" + "en-refresh: " + sha[:12], "sec" + "ret_id: " + uuid,
        "tok" + "en_sha: " + sha, PW + "_hash=" + sha,
        PW + "_changed: 2026-11-27", "tok" + "en_count=1234567",
        "max_tok" + "ens: 200000", "PM_DB=/tmp/x CHECK_JOBS=4",
        PW.upper() + "=${DB_PASS}", "--" + PW + "-file /run/secrets/db",
        "--" + PW + " --verbose", "bypass=" + o, "compass: " + o,
        "Tests pass: 12/12 and the first pass: rewrote the parser",
        "<" + PW + ">${DB_PASS}</" + PW + ">",
        "<" + PW + "-policy>MinLength12</" + PW + "-policy>",
        "tok" + "en: " + sha[:12], "sec" + "retName: web-tls-cert-2026",
        PW + " => see the vault", "Reset the " + PW + " flow.",
    ]
    # qa-bug-escaped-json-password-kept: JSON inside a JSON string (a log
    # line, AWS SecretString), one and two levels of escaping
    esc = [
        '{\\"' + PW + '\\":\\"' + v + '\\"}',
        '{\\"db_' + PW + '\\": \\"' + v + '\\"}',
        '{\\\\\\"' + PW + '\\\\\\":\\\\\\"' + v + '\\\\\\"}',
        '"SecretString": "{\\"username\\":\\"app\\",\\"' + PW + '\\":\\"' +
        v + '\\"}"',
        "'{\\'" + PW + "\\': \\'" + v + "\\'}'",
    ]
    masked += esc
    kept += [
        '{\\"' + PW + '\\":\\"\\"}', '{\\"' + PW + '\\": \\"${DB_PASS}\\"}',
        '"msg": "{\\"tok' + 'en_expires_at\\":\\"2026-11-27T10:37:22Z\\"}"',
    ]
    pairs = [(t, v if v in t else (sha if sha in t else uuid))
             for t in masked] + [(t, None) for t in kept]
    # qa-bug-quoted-password-cut-at-punctuation: a quoted value runs to
    # its closing quote (escapes honoured), whatever it holds; string
    # literal prefixes and triple quotes are quotes too
    a, b = rand("punct-a", 8), rand("punct-b", 14)
    for ch in "&;,|(<[{ \"')]}>`#!":
        q = "'" if ch == '"' else '"'
        val = a + ch + b
        if ch == q:
            continue
        pairs.append((PW + ": " + q + val + q, val))
    pairs += [(PW + ': "' + a + '\\"' + b + '"', b),       # an escaped quote
              (PW + " = '" + a + "\\'" + b + "'", b)]
    for tmpl in (PW + ' = """%s"""', PW + " = '''%s'''", PW + ' = r"%s"',
                 PW + " = b'%s'", PW + ' = rb"%s"', PW + ' = f"%s"',
                 "export DB_" + PW.upper() + "=$'%s'", PW + ' = @"%s";',
                 PW + ' = ("%s")', PW + " = ( '%s' )", "--" + PW + ' "%s"',
                 "--" + PW + "='%s'"):
        pairs.append((tmpl % (a + "&" + b), b))
    pairs += [(t, None) for t in (
        PW + ': "see the vault"', "tok" + 'en: "Use the token from step 2"',
        PW + ': "correct horse battery staple"', '"' + PW + '": ""',
        PW + " = ''", PW + ' = getpass.getpass("' + PW.capitalize() + ': ")',
        "sec" + 'ret: "${{ secrets.DB_PASS }}"', PW + ' = """"""',
        PW + ': "<your password here>"', PW + ' = r"%s"' % "changeme",
        PW + ': "unclosed ' + a + '&' + b, PW + ": 'it''s fine'")]
    # qa-bug-password-name-suffix-and-flag-forms: a number or camelCase
    # word after the secret word, api.key, single-dash flags, curl -u,
    # .netrc, name<TAB>value
    for tmpl in (PW.upper() + "2=%s", "db_" + PW + "1=%s",
                 PW + "Value=%s", "db" + PW.capitalize() + "Prod=%s",
                 "sec" + "retString=%s", "tok" + "enValue=%s",
                 "apiKeyProd=%s", "api.key=%s", "stripe.api.key=%s",
                 "DB_PASS2=%s", "keytool -storepass %s",
                 "keytool -keypass %s -alias x",
                 "keytool -importkeystore -srcstorepass %s",
                 "psql -" + PW + " %s", "-" + PW + "='%s'",
                 "curl -u admin:%s https://api.example.com",
                 "curl --user 'deploy:%s' https://x", "curl --user=ci:%s",
                 "machine api.example.com login deploy " + PW + " %s",
                 "machine h\n  login deploy\n  " + PW + " %s\n",
                 PW + "\t%s", "DB_" + PW.upper() + "\t\t%s",
                 '"' + PW + '"\t"%s"'):
        pairs.append((tmpl % v, v))
    pairs += [(t, None) for t in (
        "tok" + "enExpiresAt: 2026-11-27T10:37:22Z", "sec" + "retId: " + uuid,
        "tok" + "enSha: " + sha, PW + "Hash=" + sha, PW.upper() + "S=" + o,
        "tok" + "enizer\t" + o, "passValue=" + o, "keypassx=" + o,
        "--" + PW + "-file /run/secrets/db", "docker run -u 1000:1000 img",
        "docker exec -u root:root c sh", "git push -u origin main:feature",
        "curl -u $USER:$TOKEN https://x", "the -" + PW + " flag is gone",
        "ls -la sec" + "ret_dir", "-tok" + "en TOKEN   the API token",
        "login deploy " + PW + " changeme", "Login with your " + PW + " here",
        PW + "\t" + PW.upper() + "\ttoken", "tok" + "ens\t4096",
        PW + "Value: changeme", "sec" + "retName: web-tls-cert-2026")]
    # forms tests/test_mask_grammar.py found that QA hadn't: a subscript,
    # a call's arguments, a blank before a quoted value
    for tmpl in ('os.environ["DB_' + PW.upper() + '"] = "%s"',
                 "$config['" + PW + "'] = '%s';", "[" + PW + "]=%s",
                 "define('DB_" + PW.upper() + "', '%s');",
                 'os.environ.setdefault("API_KEY", "%s")',
                 '#define API_KEY "%s"', "ENV DB_" + PW.upper() + ' "%s"',
                 "ALTER USER app WITH " + PW.upper() + " '%s';",
                 PW + ' "%s"'):
        pairs.append((tmpl % v, v))
    # and over-masks it found: an invisible character inside a value that
    # is not a secret; code or a path after an api-key name
    pairs += [(t, None) for t in (
        PW + ": 2026-​11-27T10:37:22Z", "sec" + "ret_key = settings."
        "SEC͏RET_KEY", "tok" + "en_sha: 3f2a9\x7fc1e7b4d",
        "by​pass=" + o, "by\x07pass: " + o,
        "API-KEY: 2026-11-27T10:37:22Z", "API-KEY = sec" + "rets.token_hex(16)",
        "API-KEY: projects/123/sec" + "rets/db/versions/latest",
        "the " + PW + " is " + v[:4], "tok" + "en, then sec" + "ret",
        PW + " `" + o + "`", "sec" + 'ret "sauce recipe"',
        PW + ", 2fa-codes and keys")]
    # masking-judge-every-token: a generated value is masked wherever it
    # stands (mask_rules.standing), after a name that holds no secret word
    # too; an ordinary one (o) after such a name stays (above)
    pairs += [(t % v, v) for t in (
        "bypass=%s", "compass: %s", PW.upper() + "S=%s", "tok" + "enizer\t%s",
        "passValue=%s", "keypassx=%s", "by​pass=%s", "by\x07pass: %s",
        PW + " `%s`", "host: %s", "note %s here")]
    return pairs


class AssignmentTable(unittest.TestCase):
    def test_table(self):
        for text, secret in _assign_cases():
            with self.subTest(text=text):
                out = text_mask.mask_text(text)
                if secret is None:
                    self.assertEqual(out, text)
                    self.assertEqual(text_mask.kinds(text), [])
                else:
                    self.assertNotIn(secret, out)
                    self.assertNotIn(secret[:12], out)
                    self.assertIn("[masked]", out)
                    self.assertNotIn(secret, str(tm.mask(text)))

    def test_meta_names(self):
        self.assertTrue(mask_rules.meta_name("_expires_at"))
        self.assertTrue(mask_rules.meta_name("-refresh"))
        self.assertFalse(mask_rules.meta_name(""))
        self.assertFalse(mask_rules.meta_name("_key"))
        self.assertFalse(mask_rules.random_value("2026-11-27T10:37:22Z"))
        self.assertFalse(mask_rules.random_value("3f2a9c1e7b4d"))


class Evasion(unittest.TestCase):
    """A key split by invisible characters or escapes is still masked;
    the span masked is the one in the original text."""

    KEY = "sk-" + "ant-api03-" + rand("zw", 80)

    def split(self, sep, at=19):
        return self.KEY[:at] + sep + self.KEY[at:]

    def check(self, text):
        for name, mask in MASKERS:
            with self.subTest(masker=name, text=repr(text[:30])):
                out = mask("before " + text + " after")
                self.assertEqual(out, "before [masked] after")

    def test_format_characters(self):
        for sep in ("\u200b", "\u200c", "\u200d", "\u2060", "\ufeff",
                    "\u00ad", "\u200e", "\u202e", "\u2066"):
            self.check(self.split(sep))
        self.check(self.split("\u200b\u200b", 6))   # QA's case: after 6

    def test_default_ignorable_and_marks(self):
        # Default_Ignorable_Code_Point that are not format characters:
        # combining grapheme joiner, variation selectors, Hangul fillers,
        # Khmer inherent vowels, Mongolian selector, tags; and combining
        # marks on a key character (they render on the letter).
        for sep in ("\u034f", "\ufe0f", "\ufe00", "\u3164", "\uffa0",
                    "\u115f", "\u1160", "\u17b4", "\u180b", "\u180e",
                    "\U000e0020", "\U000e0100", "\u0301", "\u20dd",
                    "\u0301\u0302", "\\u034f"):
            with self.subTest(sep=repr(sep)):
                self.check(self.split(sep))
        every6 = "".join(c + ("\u034f" if i % 6 == 5 else "")
                         for i, c in enumerate(self.KEY))
        self.check(every6)
        # a decomposed accent in ordinary text stays as written
        for t in ("Cafe\u0301 and nai\u0308ve, re\u0301sume\u0301",
                  "emoji \u2764\ufe0f and flags \U0001f3f4\U000e0067"
                  "\U000e0062\U000e007f", "\u3164\u3164 blank name"):
            self.assertEqual(text_mask.mask_text(t), t)
            self.assertEqual(text_mask.kinds(t), [])
        # a visible space still splits a key into two words
        self.assertTrue(mask_rules.invisible("\u034f"))
        for c in ("\u00a0", "\u3000", "\u2800", "e", "\u00e9"):
            self.assertFalse(mask_rules.invisible(c, "a"), repr(c))
        self.assertFalse(mask_rules.invisible("\u0301", " "))

    def test_control_characters(self):
        # qa-bug-control-chars-split-key: C0 controls, DEL and C1 controls
        # show as nothing, so they are read past (also in plain-ASCII
        # text, which the second look used to skip)
        for sep in ("\x7f", "\x07", "\x1b", "\x00", "\x01", "\x1f", "\x80",
                    "\x85", "\x9b", "\x9f", "\x1b\x1b\x7f"):
            with self.subTest(sep=repr(sep)):
                self.check(self.split(sep))
        for c in ("\x00", "\x08", "\x0e", "\x1c", "\x7f", "\x80", "\x85",
                  "\x9f"):
            self.assertTrue(mask_rules.invisible(c), repr(c))
        # tab, LF, VT, FF and CR show as a blank or a line break: they
        # still split a key (and ordinary text with them is kept)
        for c in ("\t", "\n", "\x0b", "\x0c", "\r"):
            self.assertFalse(mask_rules.invisible(c), repr(c))
        for t in ("col1\tcol2\r\nnext\x0cpage", "\x1b[31mred\x1b[0m done",
                  "bell\x07 ok"):
            self.assertEqual(text_mask.mask_text(t), t)

    def test_full_width_and_escapes(self):
        fw = "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c
                     for c in self.KEY[:10]) + self.KEY[10:]
        self.check(fw)
        self.check(self.split("\\\n"))
        self.check(self.KEY.replace("-", "\\u002d"))
        self.check(self.KEY.replace("-", "%2D"))
        self.check(self.split("\\u200b"))

    def test_lookalikes_are_out_of_reach(self):
        # A Cyrillic letter in the prefix: not a usable key, kept as
        # written (docs/storage.md lists what masking can't catch) when
        # the rest is short or reads as words...
        look = "AK" + "I\u0410" + "EXAMPLEKEYS"
        self.assertEqual(text_mask.mask_text(look), look)
        # ...and masked when the rest looks generated, as any such run
        # (masking-judge-every-token)
        look = "AK" + "I\u0410" + rand("look", 16, UPPER)
        self.assertEqual(text_mask.mask_text(look), "AKI\u0410[masked]")

    def test_mapping_keeps_the_rest(self):
        text = "caf\u00e9 \u200b" + self.split("\u200b") + " na\u00efve \u2192"
        self.assertEqual(text_mask.mask_text(text),
                         "caf\u00e9 \u200b[masked] na\u00efve \u2192")


class EventDataKeys(unittest.TestCase):
    def test_dict_keys_are_masked(self):
        aws = akia("evkey")
        ghp = "gh" + "p_" + rand("evkey", 36)
        out = text_mask.mask_value({"changes": {"options": {
            aws: 1, ghp: 2, "temperature": 0.2}}})
        self.assertEqual(out, {"changes": {"options": {
            "[masked]": 1, "[masked]2": 2, "temperature": 0.2}}})


class Performance(unittest.TestCase):
    """Masking runs on every write and transcript page: linear, also on
    a 300 KB single token (the earlier quadratic regex)."""

    RUNS = 3

    def timed(self, fn, text, good_enough=None):
        """The best CPU time (this process only, so a loaded machine or a
        parallel test run does not count) of a few runs. With
        ``good_enough(best)``, stops as soon as it holds: more runs can
        only lower the best, so the verdict is the same as after all of
        them (the big input's runs are most of this test's time)."""
        best = None
        for _ in range(self.RUNS):
            t = time.process_time()
            fn(text)
            d = time.process_time() - t
            best = d if best is None else min(best, d)
            if good_enough is not None and good_enough(best):
                break
        return best

    def test_large_single_tokens(self):
        for name, mk in (("url-safe", lambda n: rand("perf", n, ALNUM + "-_")),
                         ("base64", lambda n: rand("perf", n, B64)),
                         ("key=", lambda n: "password=" * (n // 9)),
                         ("--flag", lambda n: "--password " * (n // 11)),
                         ("xml", lambda n: "<password>" * (n // 10)),
                         ("zero-width", lambda n: "a\u200b" * (n // 2)),
                         ("marks", lambda n: "a\u034f\u0301" * (n // 3)),
                         ("escapes", lambda n: "%41" * (n // 3)),
                         # the closing-quote reader, the blank before a
                         # quote, the second look on ASCII controls
                         ("esc-json", lambda n: '{\\"password\\":\\"' *
                          (n // 16)),
                         ("blank-quote", lambda n: 'password "' * (n // 10)),
                         ("control", lambda n: "a\x7f" * (n // 2))):
            small, big = mk(75_000), mk(300_000)
            for mname, mask in MASKERS:
                with self.subTest(input=name, masker=mname):
                    a = self.timed(mask, small)
                    # Both checks below hold for the best of the runs iff
                    # they hold for some run: stop at the first that passes.
                    b = self.timed(mask, big, lambda best: best < min(
                        2.0, max(a, 0.02) * 10))
                    self.assertLess(b, 2.0)
                    # 4x the input: about 4x the time; quadratic is 16x.
                    # The floor keeps timer noise on a fast run from
                    # failing it.
                    self.assertLess(b, max(a, 0.02) * 10)


class Identifiers(CLITestCase):
    """Identifier-like fields refuse a secret (as an agent runs pm), with
    a message that never shows it; nothing is stored."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"PM_AGENT": "1", "PM_HOME":
                                           os.path.join(self.tmp, "home")})
        env.start()
        self.addCleanup(env.stop)
        self.repo = self.make_repo("demo")
        self.P = ("-p", "demo", "--repo", self.repo)
        self.ok(*self.P, "project", "set", "--goal", "g")
        self.ok(*self.P, "task", "add", "t", "T")

    def refused(self, secret, *argv):
        rc, out, err = self.run_pm(*self.P, *argv)
        self.assertNotEqual(rc, 0, out)
        self.assertIn("looks like it contains a secret", err)
        self.assertNotIn(secret, out + err)
        conn = sqlite3.connect(self.dbfile)
        dump = "\n".join(conn.iterdump())
        conn.close()
        self.assertNotIn(secret, dump)
        self.assertNotIn(secret.lower(), dump)

    def test_qa_steps(self):
        ghp = "gh" + "p_" + rand("ghp", 36)
        proj = "sk-" + "proj-" + rand("proj", 48)
        aws = akia("slug")
        self.refused(ghp, "task", "move", "t", "in_progress", "--branch",
                     "pm/s11-" + ghp)
        self.refused(proj, "sprint", "add", "Sprint " + proj)
        self.refused(ghp, "view", "add", "by search", "--definition",
                     json.dumps({"q": ghp}))
        self.refused(ghp, "view", "add", "v " + ghp, "--definition", "{}")
        self.refused(aws, "squad", "add", "ops", "--scope",
                     "keys/" + aws + "/**")
        self.refused(proj, "model", "add", "m1", "--provider",
                     "openai-compatible", "--model-id", "m-" + proj)
        goog = "AI" + "za" + rand("aiza", 35)
        self.refused(goog, "model", "add", "m2", "--provider",
                     "openai-compatible", "--model-id", "m2", "--base-url",
                     "https://llm.example.com/v1?key=" + goog)
        ant = "sk-" + "ant-api03-" + rand("ant", 80)
        self.refused(ant, "model", "add", "m3", "--provider",
                     "openai-compatible", "--model-id", "m3", "--option",
                     "note=" + ant)
        self.refused(aws, "model", "add", "m4", "--provider",
                     "openai-compatible", "--model-id", "m4", "--option",
                     aws + "=1")
        low = aws.lower()
        self.refused(aws, "task", "add", low, "x")
        self.refused(aws, "task", "add", "t2", "x", "--label", low)
        # triage accept derives the slug from the title: free text, where
        # the lowercased id looks generated, so it is masked there
        # (masking-judge-every-token) and the slug holds no key
        item = self.j(*self.P, "triage", "add", "Rotate " + low, "--detail",
                      "d")
        self.assertNotIn(low, json.dumps(item))
        self.ok(*self.P, "triage", "accept", str(item["id"]))
        conn = db.connect()
        slugs = [t["slug"] for t in db.list_tasks(conn, "demo")]
        conn.close()
        self.assertEqual(len(slugs), 2)
        self.assertFalse(any(low in x for x in slugs), slugs)
        # ordinary identifiers still work
        self.ok(*self.P, "task", "move", "t", "in_progress", "--branch",
                "pm/t")
        self.ok(*self.P, "task", "add", "asia-pacific-rollout", "x",
                "--label", "aws")

    def test_project_rename(self):
        # qa-bug-project-rename-skips-secret-check: checked like a new
        # project's name, before the character-set check (which repeats
        # the name), whatever its case.
        aws = akia("rename")
        for new in (aws.lower(), aws, "app-" + aws.lower(),
                    aws.lower()[:8] + "\u034f" + aws.lower()[8:]):
            with self.subTest(new=new):
                self.refused(aws[4:].lower(), "project", "rename", "demo",
                             new, "--db-only", "--force")
                self.refused(aws[4:].lower(), "project", "rename", "demo",
                             new, "--dry-run")
        conn = sqlite3.connect(self.dbfile)
        names = [r[0] for r in conn.execute("SELECT name FROM projects")]
        conn.close()
        self.assertEqual(names, ["demo"])

    def test_session_ids(self):
        # qa-bug-squad-lead-session-unchecked: a session id is an
        # identifier with a shape; a key (or anything else) is refused.
        key = "sk-" + "ant-api03-" + rand("lead", 80)
        self.ok(*self.P, "squad", "add", "s", "--scope", "web/**")
        self.refused(key, "squad", "update", "s", "--lead-session", key)
        for bad in ("../../etc/x", "a b", "x" * 129, "id\u034f" + key):
            rc, out, err = self.run_pm(*self.P, "squad", "update", "s",
                                       "--lead-session", bad)
            self.assertNotEqual(rc, 0, bad)
            self.assertIn("must be a session id", err + out)
            self.assertNotIn(bad, err)
        for ok in ("s1", "3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b"):
            self.ok(*self.P, "squad", "update", "s", "--lead-session", ok)
        with self.assertRaises(text_mask.SecretLike):
            text_mask.check_session_id("session_id", key)
        self.assertIsNone(text_mask.check_session_id("session_id", " "))

    def test_aws_id_joined(self):
        # qa-bug-aws-id-joined-in-identifier: an AWS key id joined to other
        # characters by '_', a letter or a digit, in either case
        aws = akia("joined")
        for v in ("team_" + aws.lower(), "x" + aws.lower(), aws.lower() + "2",
                  "rotate_" + aws, "sess_" + aws.lower(), "Q" + aws + "Q",
                  "pm/fix_" + aws.lower() + "_now",
                  "x" + aws.lower()[:9] + "​" + aws.lower()[9:]):
            with self.subTest(v=v):
                with self.assertRaises(text_mask.SecretLike):
                    text_mask.check_identifier("slug", v)
                with self.assertRaises(ValueError):
                    text_mask.check_session_id("lead_session", v)
        new = "team_" + akia("joined-rn").lower()
        self.refused(new[5:], "project", "rename", "demo", new, "--db-only",
                     "--force")
        self.ok(*self.P, "squad", "add", "s2", "--scope", "x/**")
        self.refused(new[5:], "squad", "update", "s2", "--lead-session",
                     "sess_" + new[5:])
        self.refused(new[5:], "task", "add", "x" + new[5:], "x")
        self.refused(new[5:], "task", "add", "t3", "x", "--label",
                     "key_" + new[5:])
        # ordinary identifiers: no digit among the 16, or no 16 in a row
        for ok in ("asiapacificrolloutplan", "fix_asia_pacific_2026",
                   "asia-pacific-rollout-2026", "kakiak-asian-2026-q4-12345",
                   "squad-asia2026", "3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b"):
            with self.subTest(ok=ok):
                self.assertEqual(text_mask.check_identifier("slug", ok), ok)

    def test_storage_functions(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        aws = akia("fn")
        for fn in (lambda: db.add_task(conn, "demo", aws.lower(), "x",
                                       writer=text_mask.USER),
                   lambda: db.clean_label(aws.lower()),
                   lambda: db.upsert_project(conn, "demo", base="pm/" + aws),
                   lambda: views.check_view_name("v " + aws),
                   lambda: views.clean_definition({"q": aws}),
                   lambda: squads.add_squad(conn, "demo", "s", scope=[aws]),
                   lambda: models.check_name("m-" + aws),
                   lambda: models.add_model(conn, "mm", "command",
                                            runner="r", model_id=aws),
                   lambda: prefs.check_key("k." + aws.lower())):
            with self.assertRaises(text_mask.SecretLike) as cm:
                fn()
            self.assertNotIn(aws.lower(), str(cm.exception).lower())

    def test_board_api_refuses_with_a_message(self):
        import http.client
        import threading
        from pmtool import server
        srv = server.BoardServer("127.0.0.1", 0)
        srv.quiet = True
        th = threading.Thread(target=srv.serve_forever, args=(0.05,),
                              daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(),
                                 th.join(5)))
        low = akia("board").lower()
        for path, body in (("/api/tasks/demo/t", {"labels": [low]}),
                           ("/api/tasks", {"project": "demo", "slug": low,
                                           "title": "x"})):
            c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
            c.request("POST", path, json.dumps(body), {
                "Host": "127.0.0.1:%d" % srv.port,
                "X-PM-Token": srv.write_token,
                "Content-Type": "application/json"})
            r = c.getresponse()
            data = r.read().decode()
            c.close()
            with self.subTest(path=path):
                self.assertEqual(r.status, 400, data)
                self.assertIn("looks like it contains a secret", data)
                self.assertNotIn(low, data.lower())

    def test_pref_values_are_masked(self):
        proj = "sk-" + "proj-" + rand("pref", 48)
        out = self.ok(*self.P, "prefs", "set", "board.note", "pref " + proj)
        self.assertNotIn(proj, out)
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertEqual(prefs.get_pref(conn, "board.note", "demo"),
                         "pref [masked]")


class GitData(unittest.TestCase):
    """Commit subjects are read from git (history can't be rewritten):
    masked when read, in the git links and in pm review."""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(tmp, "pm.db"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        gitlinks.clear_cache()
        self.addCleanup(gitlinks.clear_cache)
        self.repo = init_repo(os.path.join(tmp, "demo"))
        commit(self.repo, "README", "hi\n", "init")
        git(self.repo, "checkout", "-q", "-b", "pm/leak")
        self.key = "sk-" + "proj-" + rand("commit", 48)
        commit(self.repo, "a.txt", "a\n", "Add config with " + self.key)
        git(self.repo, "checkout", "-q", "main")

    def test_git_links_and_review(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo", base="main")
        db.add_task(conn, "demo", "leak", "Leak")
        d = gitlinks.task_code(conn, "demo", "leak", self.repo)
        self.assertEqual([c["subject"] for c in d["commits"]],
                         ["Add config with [masked]"])
        ghp = "gh" + "p_" + rand("branchname", 36)
        git(self.repo, "branch", "pm/s11-" + ghp)
        o = gitops.orient(self.repo)
        self.assertNotIn(ghp, json.dumps(o))
        self.assertIn("pm/s11-[masked]", [b["name"] for b in o["pm_branches"]])
        r = gitops.review(self.repo, "main", "pm/leak")
        self.assertNotIn(self.key, json.dumps(r))
        self.assertTrue(r["log"][0].endswith("Add config with [masked]"))


class TemplateFiles(CLITestCase):
    """A task template file (an agent can write one in the repo) is
    masked when read."""

    def test_template_masked_on_read(self):
        from pmtool import task_templates
        ghp = "gh" + "p_" + rand("tpl", 36)
        a, b = pem_body("tplpem", 2)
        t = task_templates.parse(
            "---\ndescription: Leaky " + ghp + "\n---\n## Context\n\n" +
            a + "\n" + b + "\n\n## Done when\n\n- [[the check]]\n",
            "leaky")
        dump = json.dumps(task_templates.summary(t, body=True))
        for s in (ghp, a[8:28], b[8:28]):
            self.assertNotIn(s, dump)
        self.assertEqual(t["description"], "Leaky [masked]")


class Doctor(CLITestCase):
    """pm doctor secrets scans the newly covered columns; --fix masks
    text and leaves identifiers (it says to rename them)."""

    def test_new_columns(self):
        conn = db.connect()
        db.upsert_project(conn, "demo")
        db.add_task(conn, "demo", "t", "T")
        aws = akia("doc")
        ghp = "gh" + "p_" + rand("docghp", 36)
        # stored before the checks existed: written straight into the DB
        conn.execute("UPDATE tasks SET labels = ? WHERE slug = 't'",
                     (json.dumps([aws.lower()]),))
        conn.execute("INSERT INTO sprints (project, name, status, position,"
                     " created, updated) VALUES ('demo', ?, 'planned', 1,"
                     " 'x', 'x')", ("Sprint " + ghp,))
        ghp2 = "gh" + "p_" + rand("docpref", 36)
        conn.execute("INSERT INTO prefs (scope, project, key, value, "
                     "updated) VALUES ('project', 'demo', 'board.note', ?,"
                     " 'x')", (json.dumps("note " + ghp2),))
        from pmtool import comments
        body = pem_body("docpem", 26)
        pem = "\n".join(["-----BEGIN RSA " + "PRIVATE KEY-----"] + body +
                         ["-----END RSA " + "PRIVATE KEY-----"])
        comments.add_comment(conn, "demo", "t", "pasted " + pem,
                             writer=text_mask.USER)
        ant = "sk-" + "ant-api03-" + rand("docant", 80)
        conn.execute("UPDATE tasks SET detail = ? WHERE slug = 't'",
                     ("old text " + ant,))
        conn.commit()
        conn.close()
        rc, out, err = self.run_pm("doctor", "secrets")
        self.assertEqual(rc, 1, err)
        self.assertNotIn(ghp, out)
        self.assertIn("sprints #1 (demo) name: GitHub token (an identifier",
                      out)
        self.assertIn("tasks #1 (demo) labels: AWS key id", out)
        self.assertIn("prefs #1 (demo) value: GitHub token", out)
        rc, out, err = self.run_pm("--json", "doctor", "secrets", "--fix")
        doc = json.loads(out)
        self.assertEqual((rc, doc["fixed"], doc["identifiers"]), (1, 3, 2))
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertEqual(prefs.get_pref(conn, "board.note", "demo"),
                         "note [masked]")
        # no old copy in free pages or the WAL
        raw = b""
        for suffix in ("", "-wal"):
            if os.path.exists(self.dbfile + suffix):
                with open(self.dbfile + suffix, "rb") as f:
                    raw += f.read()
        self.assertNotIn(ghp2.encode(), raw)
        self.assertNotIn(ant[20:60].encode(), raw)
        self.assertFalse([x for x in body if x[8:28].encode() in raw])

    def test_every_covered_column_is_scanned(self):
        from pmtool import secret_columns as sc
        scanned = {(t, c) for t, texts, jsons, idents in doctor_cli.TABLES
                   for c in texts + jsons + idents}
        want = {(t, c) for t, cols in sc.COLUMNS.items()
                for c, (k, _) in cols.items() if k in (sc.TEXT, sc.IDENT)}
        self.assertEqual(scanned, want)


if __name__ == "__main__":
    unittest.main()
