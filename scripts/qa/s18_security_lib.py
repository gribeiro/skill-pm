"""Helpers for tests/qa/test_security_s18.py (qa-s18-security: secret
masking round 7, adversarial, on main after fix-s15-masking).

* Form cases (:func:`form_cases`): new provider key shapes, encodings,
  multi-line PEM variants, values split across lines, URL passwords,
  separators and quoting, invisible and look-alike characters, names.
  Each case is ``{id, group, text, probes, expect}``: ``expect`` is
  ``masked`` (no probe may keep 10 characters in a row, as stored or as a
  reader sees it), ``limit`` (out of reach by the documented limits in
  docs/storage.md, counted, not failed) or ``control`` (a form earlier
  rounds fixed: must stay masked).
* Keep cases (:func:`keep_cases`): ordinary text that must come back byte
  for byte (words, slugs, SHAs, UUIDs, dates, sprint names, paths,
  hashes, the prose of roadmap goals and squad messages).
* :func:`gen_cases18`: Sprint 15's generator (s15_cli_lib.gen_cases15)
  with fresh seeds (the kb lesson of fix-s15-masking: measure with seeds
  the fix was not tuned on).
* :class:`World18`: a throwaway pm world (temp ``PM_DB``, ``PM_HOME``,
  ``HOME``, ``PM_SECRETS=file``, git repo ``demo``, fake runners only)
  with role markers for the new surfaces (the PM, a squad lead, the
  roadmap's product owner run) and a fake ``claude`` for the owner run
  (scripts/qa/s18_fake_owner.py: never a model).

Every planted value is built at run time from fragments
(``s11_secrets_lib.rand``/``make``): no complete key literal in any file.
Standard library only.
"""

import base64
import json
import os
import re
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import s11_secrets_lib as s11  # noqa: E402
import s13_security_lib as s13  # noqa: E402
import s14_hosts_lib as s14  # noqa: E402
import s15_cli_lib as s15  # noqa: E402

rand = s11.rand
ALNUM, B64, URLSAFE = s11.ALNUM, s11.B64, s11.URLSAFE
UPPER, LOWER, DIGITS = s11.UPPER, s11.LOWER, s11.DIGITS
HEX = "0123456789abcdef"
FAKE_OWNER = os.path.join(HERE, "s18_fake_owner.py")

PW = "pass" + "word"
UPW = PW.upper()
SECRET = "sec" + "ret"
TOKEN = "tok" + "en"
KEY = "key"


def r(tag, n, alpha=ALNUM):
    return rand("s18/" + tag, n, alpha)


def hexs(tag, n):
    return rand("s18/hex/" + tag, n, HEX)


def pw(tag, n=20):
    """A generated password: letters, digits and a few symbols."""
    return rand("s18/pw/" + tag, n, ALNUM + "!#%*+-_") + "k9"


def b64(s):
    return base64.b64encode(s.encode()).decode()


def visible(text):
    return s13.visible(text)


def kept(probes, got, floor=10):
    """Pieces (``floor``+ characters) of any probe left in ``got``, as
    stored or as a reader sees it."""
    out = []
    seen = visible(got)
    for p in probes:
        for g in (got, seen):
            k = s14.longest_kept(p, g, min(floor, len(p)))
            if k:
                out.append(k)
                break
    return out


def mask(masker, text):
    from pmtool import text_mask, transcript_mask
    if masker == "text":
        return text_mask.mask_text(text)
    return str(transcript_mask.mask(text))


# ------------------------------------------------------------ PEM helpers

def pem(tag, kind="RSA ", n=12):
    lines, body = s11.pem_lines("s18/" + tag, kind, n)
    return lines, body


def body_probes(body):
    return [b[6:30] for b in body[1:-1]]


# ------------------------------------------------------------ form cases

def form_cases():
    """``[{id, group, text, probes, expect, note}]`` (see module doc)."""
    out = []

    def add(cid, group, text, probes, expect="masked", note=""):
        out.append({"id": cid, "group": group, "text": text,
                    "probes": [p for p in probes if p], "expect": expect,
                    "note": note})

    def say(k):
        return "Found in the logs: " + k + " (rotate it)"

    # ---- provider key shapes, bare (no telling name)
    prov = []

    def P(cid, key, core, expect="masked", note=""):
        prov.append((cid, key, core, expect, note))
    c = r("gocspx", 28, URLSAFE)
    P("google-oauth-client-secret", "GOCSPX-" + c, c)
    c = r("xoxe", 120)
    P("slack-refresh-xoxe", "xoxe-1-" + c, c)
    c = r("xoxe-xoxp", 60)
    P("slack-xoxe-xoxp", "xoxe.xoxp-1-" + c, c, "control")
    c = hexs("shpat", 32)
    P("shopify-access-token", "shpat_" + c, c)
    c = r("telegram", 33, URLSAFE)
    P("telegram-bot-token", rand("s18/tg", 10, DIGITS) + ":AA" + c, c)
    c = hexs("mailgun", 32)
    P("mailgun-key", "key-" + c, c)
    c = r("linear", 40)
    P("linear-api-key", "lin_api_" + c, c)
    c = r("notion", 46)
    P("notion-token", "ntn_" + c, c)
    c = hexs("pmak", 34)
    P("postman-api-key", "PMAK-" + hexs("pmak1", 24) + "-" + c, c)
    c = r("atatt", 180, URLSAFE + "=")
    P("atlassian-api-token", "ATATT3xFfGF0" + c, c)
    c = r("groq", 52)
    P("groq-key", "gsk_" + c, c)
    c = r("xai", 80)
    P("xai-key", "xai-" + c, c)
    c = r("r8", 37)
    P("replicate-token", "r8_" + c, c)
    c = r("pplx", 48)
    P("perplexity-key", "pplx-" + c, c)
    c = hexs("sbp", 40)
    P("supabase-token", "sbp_" + c, c)
    c = r("doppler", 43)
    P("doppler-token", "dp.pt." + c, c)
    c = r("age", 58, "QPZRY9X8GF2TVDW0S3JN54KHCE6MUA7L")
    P("age-secret-key", "AGE-SECRET-KEY-1" + c, c)
    c = r("nrak", 27, UPPER + DIGITS)
    P("newrelic-user-key", "NRAK-" + c, c)
    c = hexs("pulumi", 40)
    P("pulumi-token", "pul-" + c, c)
    c = hexs("dapi", 32)
    P("databricks-token", "dapi" + c, c)
    c = r("dckr", 27, URLSAFE)
    P("dockerhub-pat", "dckr_pat_" + c, c)
    c = r("glsa", 32)
    P("grafana-service-account", "glsa_" + c + "_" + hexs("glsa", 8), c)
    c = r("sntrys", 60, URLSAFE)
    P("sentry-auth-token", "sntrys_eyJpYXQiOjE3" + c + "_" + r("sntrys2", 43),
      c)
    c = r("fly", 43, URLSAFE)
    P("flyio-token", "fo1_" + c, c)
    c = r("azad", 34, ALNUM + "_~.-")
    P("azure-ad-client-secret", r("azad0", 3) + "8Q~" + c, c)
    c = r("fcm", 134, URLSAFE)
    P("firebase-fcm-server-key", "AAAA" + r("fcm0", 7, URLSAFE) + ":APA91b" +
      c, c)
    c = r("tfc", 67)
    P("terraform-cloud-token", r("tfc0", 14) + ".atlasv1." + c, c)
    c = r("pscale", 43)
    P("planetscale-token", "pscale_tkn_" + c, c)
    c = r("discordwh", 68, URLSAFE)
    P("discord-webhook-url", "https://discord.com/api/webhooks/" +
      rand("s18/dwid", 18, DIGITS) + "/" + c, c)
    c = r("teamswh", 32, HEX)
    P("teams-webhook-url", "https://contoso.webhook.office.com/webhookb2/" +
      "0b6c8f1e-1a2b-4c3d-9e8f-1234567890ab@72f988bf-86f1-41af-91ab-"
      "2d7cd011db47/IncomingWebhook/" + c +
      "/4d1f0c2b-5e6a-4b7c-8d9e-0f1a2b3c4d5e", c)
    c = r("tgurl", 33, URLSAFE)
    P("telegram-bot-url", "https://api.telegram.org/bot" +
      rand("s18/tgu", 10, DIGITS) + ":AA" + c + "/sendMessage", c)
    # controls: shapes earlier rounds cover
    k, kp = s11.make("sk-ant", "s18/ctl")
    P("anthropic-api03", k, kp[0], "control")
    c = r("oat", 80, URLSAFE)
    P("anthropic-oauth-oat01", "sk-" + "ant-oat01-" + c, c, "control")
    c = r("svcacct", 64)
    P("openai-svcacct", "sk-" + "svcacct-" + c, c, "control")
    k, kp = s11.make("ghp", "s18/ctl")
    P("github-ghp", k, kp[0], "control")
    c = r("ghs", 36)
    P("github-ghs", "gh" + "s_" + c, c, "control")
    k, kp = s11.make("akia", "s18/ctl")
    P("aws-key-id", k, kp[0], "control")
    k, kp = s11.make("jwt", "s18/ctl")
    P("jwt", k, kp[1], "control")
    c = r("stripe", 24)
    P("stripe-rk-live", "rk" + "_live_" + c, c, "control")
    c = r("hf", 34)
    P("huggingface", "hf" + "_" + c, c, "control")
    for cid, key, core, expect, note in prov:
        add("bare-" + cid, "provider", say(key), [core], expect, note)

    # ---- provider output with names (real pastes)
    sk40 = r("sts-secret", 40, B64)
    tok = r("sts-token", 300, B64)
    akia = s11.make("akia", "s18/sts")[0].replace("AKIA", "AS" + "IA")
    add("aws-sts-json", "provider", json.dumps({"Credentials": {
        "AccessKeyId": akia, "SecretAccessKey": sk40, "SessionToken": tok,
        "Expiration": "2026-11-29T12:00:00+00:00"}}, indent=4),
        [sk40, tok[:40], tok[-40:]])
    sig = hexs("presign", 64)
    add("aws-presigned-url", "provider",
        "https://qa-bucket.s3.amazonaws.com/report.csv?X-Amz-Algorithm="
        "AWS4-HMAC-SHA256&X-Amz-Credential=" + akia.replace("AS", "AK", 1) +
        "%2F20261129%2Fus-east-1%2Fs3%2Faws4_request&X-Amz-Date="
        "20261129T120000Z&X-Amz-Expires=3600&X-Amz-SignedHeaders=host&"
        "X-Amz-Signature=" + sig, [sig])
    sas = r("sas", 43, B64) + "="
    add("azure-sas-url", "provider",
        "https://qastore.blob.core.windows.net/backups/db.bak?sv=2022-11-02"
        "&ss=b&srt=co&sp=rwdlac&se=2026-12-01T00:00:00Z&spr=https&sig=" +
        urllib.parse.quote(sas, safe=""), [urllib.parse.quote(sas,
                                                              safe="")[:30]])
    lines, body = pem("gcp", "", 10)
    add("gcp-service-account-json", "provider", json.dumps({
        "type": "service_account", "project_id": "qa-demo",
        "private_key_id": hexs("gcpkid", 40),
        "private_key": "\n".join(lines) + "\n",
        "client_email": "qa@qa-demo.iam.gserviceaccount.com"}),
        body_probes(body))
    lines, body = pem("kube", "RSA ", 10)
    ckd = b64("\n".join(lines) + "\n")
    add("kubeconfig-client-key-data", "provider",
        "users:\n- name: qa\n  user:\n    client-certificate-data: " +
        b64("cert") + "\n    client-key-data: " + ckd + "\n",
        [ckd[40:80], ckd[-80:-40]])
    hx = hexs("apim", 32)
    add("header-ocp-apim-subscription-key", "names",
        "curl -H 'Ocp-Apim-Subscription-Key: " + hx + "' https://api.x.io",
        [hx])
    fk = r("funckey", 54, URLSAFE) + "=="
    add("header-x-functions-key", "names",
        "x-functions-key: " + fk, [fk])

    # ---- encodings
    v = pw("form-urlenc", 22) + "/+="
    add("urlencoded-form-body", "encoding",
        "grant_type=" + PW + "&username=app&" + PW + "=" +
        urllib.parse.quote(v, safe=""), [urllib.parse.quote(v, safe="")[:14]],
        "control")
    v = r("dsn-in-query", 20)
    add("urlencoded-url-in-query", "encoding",
        "GET https://app.example.com/connect?dsn=postgres%3A%2F%2Fapp%3A" + v +
        "%40db.internal%2Fapp HTTP/1.1", [v])
    s40 = r("phpjson", 40, B64).replace("+", "/")
    esc = s40.replace("/", "\\/")
    akia2 = s11.make("akia", "s18/phpjson")[0]
    add("php-json-escaped-slash-aws", "encoding",
        '{"AccessKeyId":"' + akia2 + '","SecretAccessKey":"' + esc + '"}',
        [p for p in esc.split("\\/") if len(p) >= 10] or [esc])
    v = r("dblesc", 22)
    add("json-double-escaped", "encoding",
        '{"log": "{\\"db\\": {\\"' + PW + '\\": \\"' + v + '\\"}}"}', [v],
        "control")
    c = r("uesc", 86, URLSAFE)
    add("unicode-escaped-sk", "encoding",
        "sk\\u002dant\\u002dapi03\\u002d" + c, [c], "control")
    c = r("xesc", 86, URLSAFE)
    add("hex-escaped-sk", "encoding", "sk\\x2dant\\x2dapi03\\x2d" + c, [c],
        "limit", "a key encoded (hex escapes): docs/storage.md limit")
    k, _ = s11.make("sk-ant", "s18/b64whole")
    bk = b64(k)
    add("base64-of-key", "encoding", "echo " + bk + " | base64 -d", [bk[8:40]],
        "limit", "a key encoded (base64): docs/storage.md limit")
    c = r("qp", 86, URLSAFE)
    add("quoted-printable-soft-break", "split",
        "X-Api-Key: sk-" + "ant-api03-" + c[:50] + "=\n" + c[50:],
        [c[:40], c[50:]])

    # ---- multi-line PEM variants
    lines, body = pem("bq", "RSA ", 12)
    add("pem-blockquote", "pem", "\n".join("> " + x for x in lines),
        body_probes(body), "control")
    lines, body = pem("diff", "RSA ", 14)
    add("pem-diff-hunk-no-begin", "pem",
        "@@ -4,6 +4,6 @@\n" + "\n".join("+" + x for x in body[3:9]),
        body_probes(body[3:9]))
    lines, body = pem("catn", "RSA ", 14)
    add("pem-cat-n-no-begin", "pem", "\n".join(
        "%6d\t%s" % (i + 5, x) for i, x in enumerate(body[3:9])),
        body_probes(body[3:9]))
    lines, body = pem("hash", "RSA ", 14)
    add("pem-comment-prefixed-no-begin", "pem",
        "\n".join("# " + x for x in body[3:9]), body_probes(body[3:9]))
    lines, body = pem("bqnb", "RSA ", 14)
    add("pem-blockquote-no-begin", "pem",
        "\n".join("> " + x for x in body[3:9]), body_probes(body[3:9]))
    lines, body = pem("cstr", "RSA ", 10)
    add("pem-c-string-lines", "pem",
        "static const char *key =\n" + "\n".join('    "%s\\n"' % x
                                                 for x in lines) + ";",
        body_probes(body), "control")
    lines, body = pem("enc", "RSA ", 10)
    add("pem-encrypted-headers", "pem", "\n".join(
        lines[:1] + ["Proc-Type: 4,ENCRYPTED", "DEK-Info: AES-128-CBC," +
                     hexs("dek", 32).upper(), ""] + lines[1:]),
        body_probes(body), "control")
    priv = [rand("s18/ppk/%d" % i, 64, B64) for i in range(8)]
    add("putty-ppk", "pem", "PuTTY-User-Key-File-3: ssh-rsa\nEncryption: none"
        "\nComment: rsa-key-20261129\nPublic-Lines: 2\n" +
        rand("s18/ppkpub0", 64, B64) + "\n" + rand("s18/ppkpub1", 40, B64) +
        "\nKey-Derivation: Argon2id\nPrivate-Lines: 8\n" + "\n".join(priv) +
        "\nPrivate-MAC: " + hexs("ppkmac", 64), [p[6:30] for p in priv])
    lines, body = pem("pgp", "PGP ", 10)
    pgp = [x.replace("PRIV" + "ATE KEY-----", "PRIV" + "ATE KEY BLOCK-----")
           for x in lines]
    add("pgp-private-block", "pem", "\n".join(
        pgp[:1] + ["Comment: QA", ""] + pgp[1:-1] + ["=" + r("crc", 4, B64)] +
        pgp[-1:]), body_probes(body), "control")
    lines, body = pem("oneline", "RSA ", 10)
    add("pem-one-line-space-joined", "pem", " ".join(lines),
        body_probes(body), "control")
    ossh = ["b3BlbnNzaC1rZXktdjEAAAAA" + rand("s18/ossh0", 46, B64)] + \
        [rand("s18/ossh/%d" % i, 70, B64) for i in range(1, 7)]
    add("openssh-body-70-no-begin", "pem", "\n".join(ossh),
        [x[6:30] for x in ossh])

    # ---- values split across lines
    k, _ = s11.make("jwt", "s18/wrapjwt")
    add("wrapped-jwt-76", "split", "token:\n" + "\n".join(
        k[i:i + 76] for i in range(0, len(k), 76)),
        [k[76:140]] if len(k) > 140 else [k[76:]])
    c = r("wrapsk", 86, URLSAFE)
    k = "sk-" + "ant-api03-" + c + "AA"
    add("wrapped-sk-ant-40", "split", "\n".join(
        k[i:i + 40] for i in range(0, len(k), 40)), [k[40:80], k[80:]])
    c = r("wrapghp", 36)
    k = "gh" + "p_" + c
    add("wrapped-ghp-20", "split", k[:20] + "\n" + k[20:], [c[:16], c[16:]])
    c = r("concat", 86, URLSAFE)
    add("python-implicit-concat", "split",
        'API_KEY = (\n    "sk-' + 'ant-api03-"\n    "' + c + 'AA"\n)', [c],
        "limit", "split across two strings: docs/storage.md limit")
    c = r("bscont", 40, URLSAFE)
    add("shell-backslash-continuation", "split",
        'curl -H "Authorization: Bearer ' + c[:20] + '\\\n' + c[20:] + '"',
        [c], "control")
    v = r("mlq", 24)
    add("env-quoted-across-lines", "split",
        'DB_' + UPW + '="' + v[:12] + '\n' + v[12:] + '"', [v[:12], v[12:]])
    v1, v2 = r("yb1", 16), r("yb2", 16)
    add("yaml-block-two-lines", "split",
        "  " + PW + ": |\n    " + v1 + "\n    " + v2 + "\n", [v1, v2])

    # ---- URL passwords: new ends
    def U(cid, text, v, expect="masked", note=""):
        add("url-" + cid, "url", text, [v], expect, note)
    v = r("u-bold", 20)
    U("markdown-bold", "**postgres://app:" + v + "@db.internal**", v)
    v = r("u-strike", 20)
    U("markdown-strike", "~~postgres://app:" + v + "@db.internal~~", v)
    v = r("u-brace", 20)
    U("brace-end", "{url: postgres://app:" + v + "@db.internal}", v)
    v = r("u-amp", 20)
    U("inside-query-amp", "https://login.example.com/?next=postgres://app:" +
      v + "@db.internal&lang=en", v)
    v = r("u-semi", 20)
    U("semicolon-then-word", "postgres://app:" + v +
      "@db.internal;ApplicationName=qa", v)
    v = r("u-excl", 20)
    U("exclamation-then-word", "Use redis://:" + v + "@cache.internal!now", v)
    v = r("u-angle", 20)
    U("angle-brackets", "<postgres://app:" + v + "@db.internal>", v,
      "control")
    v = r("u-upper", 20)
    U("upper-case-host", "POSTGRES://APP:" + v + "@DB.INTERNAL/APP", v)
    v = "CorrectHorseBatteryStaple"
    U("words-password", "postgres://app:" + v + "@db.internal/app", v,
      "control")
    v = r("u-nodot", 20)
    U("host-without-dot", "ftp://qa:" + v + "@fileserver/pub", v, "control")
    v = r("u-sqlalchemy", 20)
    U("scheme-with-plus", "postgresql+psycopg2://app:" + v +
      "@db.internal:5432/app", v, "control")
    v = r("u-noscheme", 20)
    U("no-scheme", "app:" + v + "@db.internal:5432", v, "limit",
      "a URL password with no scheme: docs/storage.md limit")

    # ---- separators and quoting after a secret's name
    def S(cid, text, v, expect="masked", note=""):
        add("sep-" + cid, "separator", text, [v], expect, note)
    count = [0]

    def V():
        count[0] += 1
        return r("sep/%d" % count[0], 20)
    v = V()
    S("r-arrow", PW + ' <- "' + v + '"', v)
    v = V()
    S("makefile-qeq", "DB_" + UPW + " ?= " + v, v)
    v = V()
    S("makefile-pluseq", "DB_" + UPW + " += " + v, v)
    v = V()
    S("ruby-or-eq", PW + " ||= '" + v + "'", v)
    v = V()
    S("js-nullish-eq", PW + " ??= '" + v + "'", v)
    v = V()
    S("fish-set-gx", "set -gx DB_" + UPW + " " + v, v)
    v = V()
    S("csh-setenv", "setenv DB_" + UPW + " " + v, v)
    v = V()
    S("js-template-literal", "const " + PW + " = `" + v + "`;", v)
    v = V()
    S("rust-raw-string", "let " + PW + ' = r#"' + v + '"#;', v)
    v = V()
    S("swift-raw-string", "let " + PW + ' = #"' + v + '"#', v)
    v = V()
    S("lua-long-string", PW + " = [[" + v + "]]", v)
    v = V()
    S("python-u-prefix", PW + ' = u"' + v + '"', v)
    v = V()
    S("smart-quotes", PW + ": \u201c" + v + "\u201d", v)
    v = V()
    S("smart-quoted-name", "\u201c" + PW + "\u201d: \u201c" + v + "\u201d", v)
    v = V()
    S("guillemets", PW + "=\u00ab" + v + "\u00bb", v)
    v = V()
    S("cjk-brackets", PW + "=\u300c" + v + "\u300d", v)
    v = V()
    S("xml-name-value", '<property name="' + PW + '" value="' + v + '"/>', v)
    v = V()
    S("xml-entry-key", '<entry key="' + PW + '">' + v + '</entry>', v)
    v = V()
    S("sql-alter-role", "ALTER ROLE app " + UPW + " '" + v + "';", v)
    v = V()
    S("sql-set-password", "SET " + UPW + " FOR 'app'@'%' = '" + v + "';", v)
    v = V()
    S("mysqladmin-password", "mysqladmin -u root " + PW + " '" + v + "'", v)
    v = V()
    S("openssl-passout", "openssl pkcs12 -export -in c.pem -passout pass:" +
      v, v)
    v = V()
    S("msbuild-p", "msbuild /p:" + PW.title() + "=" + v + " app.sln", v)
    v = V()
    S("windows-slash-flag", "tool.exe /" + PW + ":" + v, v)
    v = V()
    S("ini-tab-colon-tab", PW + "\t:\t" + v, v)
    v = V()
    S("toml-dotted-key", 'database.' + PW + ' = "' + v + '"', v, "control")
    v = V()
    S("yaml-flow-map", "{user: app, " + PW + ": " + v + "}", v)
    v = V()
    S("kubectl-from-literal", "kubectl create " + SECRET + " generic db "
      "--from-literal=" + PW + "=" + v, v, "control")
    v = V()
    S("tf-variable-default", 'variable "db_' + PW + '" {\n  default = "' + v +
      '"\n}', v, "limit", "the value a line after its name (docs/storage.md: "
      "a value two lines after its name; HCL)")
    v = V()
    S("env-spaces-around-eq", "DB_" + UPW + " = " + v, v, "control")
    v = V()
    S("java-props-colon", "db." + PW + ":" + v, v, "control")
    v = V()
    S("passcode-name", "passcode=" + v, v)
    v = V()
    S("totp-seed", "TOTP_SEED=" + r("totp", 32, UPPER + "234567"), "")
    out[-1]["probes"] = [out[-1]["text"].split("=", 1)[1]]
    v = V()
    S("otpauth-uri", "otpauth://totp/QA:app?" + SECRET + "=" +
      r("otpauth", 32, UPPER + "234567") + "&issuer=QA", "", "control")
    out[-1]["probes"] = [re.search(r"=([A-Z2-7]{32})", out[-1]["text"])
                         .group(1)]

    # ---- invisible and look-alike characters inside a key
    base = r("zw", 86, URLSAFE)
    for name, ch in (("soft-hyphen", "\u00ad"), ("word-joiner", "\u2060"),
                     ("bom", "\ufeff"), ("mongolian-vs", "\u180e"),
                     ("invisible-plus", "\u2064"), ("tag-space", "\U000e0020"),
                     ("vs16", "\ufe0f"), ("hangul-filler", "\u3164"),
                     ("halfwidth-hangul-filler", "\uffa0"),
                     ("hangul-choseong-filler", "\u115f"),
                     ("music-begin-beam", "\U0001d173"), ("lrm", "\u200e"),
                     ("rlo", "\u202e"), ("lri", "\u2066"), ("alm", "\u061c"),
                     ("combining-grapheme-joiner", "\u034f")):
        k = "sk-" + "ant-api03-" + base[:5] + ch + base[5:30] + ch + \
            base[30:] + "AA"
        add("zw-" + name, "unicode", say(k), [base[5:30], base[30:70]],
            "control" if name in ("bom", "word-joiner", "soft-hyphen",
                                  "lrm", "rlo", "lri", "combining-grapheme-"
                                  "joiner") else "masked")
    v = r("zwname", 20)
    add("zw-in-name", "unicode", "DB_PASS\u200b" + "WORD=" + v, [v])
    v = r("zwsep", 20)
    add("zw-before-separator", "unicode", PW + "\u200b=" + v, [v])
    c = r("mathbold", 36)
    bold = "".join(chr(0x1D41A + ord(x) - 97) if x.islower() else x
                   for x in "ghp_")
    add("math-bold-prefix", "unicode", say(bold + c), [c], "control")
    c = r("greek", 16, UPPER + DIGITS)
    add("greek-alpha-in-akia", "unicode", say("\u0391KIA" + c), [c], "limit",
        "look-alike letters: docs/storage.md limit")
    return out


# ------------------------------------------------------------ keep cases

def keep_cases():
    """``{id: text}``: ordinary text every masker must keep byte for
    byte."""
    sha = hexs("keep-sha", 40)
    return {
        "sprint-names": "Sprint 18, Sprint 19 and Sprint 24 ship the roadmap",
        "slug": "qa-s18-security and secret-masking-forms-keep-slipping",
        "branch": "pm/qa-s18-security merged into main at afec39d",
        "full-sha": "commit " + sha + " (HEAD -> main)",
        "short-sha-after-name": "token_commit: afec39d",
        "uuid-session": "session 8c0e2f4a-1b3d-4e5f-9a6b-7c8d9e0f1a2b ended",
        "secret-id-uuid": "secret_id: 0b6c8f1e-1a2b-4c3d-9e8f-1234567890ab",
        "dates": "2026-11-29T03:11:18Z and 2026-11-28 20:43:24 -0300",
        "paths": "/Users/qa/projects/.pm-worktrees/servicepm/qa-s18-security/"
                 "tests/qa/test_security_s18.py",
        "env-settings": "PM_DB=/tmp/qa/pm.db CHECK_JOBS=4 PM_SECRETS=file",
        "roadmap-goal": "Goal: users reset their password by e-mail; the "
                        "token expires after 15 minutes (Sprint 20).",
        "roadmap-rationale": "Why: the password reset flow is the most "
                             "requested feature; token budget stays under "
                             "$40 per sprint.",
        "squad-message": "Lead: tokenizer tests pass; the secret-warning "
                         "banner shows on the board; passwordless login next.",
        "finding-sentence": "The task qa-bug-password-of-letters-only-kept "
                            "came back twice; it has been reopened 2 times.",
        "finding-id": "came_back:qa-bug-url-password-at-word-then-slash-kept",
        "placeholders": "api_key: ${API_KEY}, " + PW + ": <from vault>, "
                        "client_" + SECRET + ": changeme",
        "flag-names": "docker login --" + PW + "-stdin; gh auth " + TOKEN,
        "docker-digest": "ghcr.io/qa/app@sha256:" + hexs("digest", 64),
        "npm-integrity": '"integrity": "sha512-' + rand(
            "s18/keep/sri", 86, B64) + '=="',
        "go-sum": "golang.org/x/text v0.14.0 h1:" + rand(
            "s18/keep/gosum", 43, B64) + "=",
        "data-uri": "data:image/png;base64," + rand("s18/keep/png", 120, B64),
        "version": "v1.2.3-rc.1+build.5 on python 3.12.4",
        "money-and-counts": "cost $12.50 over 3 runs, 41 statements, "
                            "max_tokens=4096",
        "camel-words": PW + "Policy: MinLength12Chars",
        "email": "qa@example.com wrote to pm@example.org",
        "kb-slug": "kb entry secret-over-masking attempt 7 (worked)",
        "request-wait": "request #12 waiting 4 min: the token refresh page "
                        "is slow",
        "model-ids": "model claude-opus-4-5, routed by squad qa default",
    }


# ------------------------------------------------------------ generator

def gen_cases18(n=120, lengths=(12, 16, 20, 28), seed="s18/adv"):
    """Sprint 15's generator (forms x alphabets), fresh seeds: ``s18/...``
    tags and other lengths, so nothing here was tuned on by the fix.
    ``seed``: the tag prefix (round 7: ``s18/adv``; round 8, qa-s18-report:
    ``s18r8/a`` to ``s18r8/f``)."""
    out = []
    for length in lengths:
        for aname, alpha in s14.GEN_ALPHABETS.items():
            for i in range(n):
                v = rand("%s/%d/%s/%d" % (seed, length, aname, i), length,
                         alpha)
                for fname, tmpl in s14.GEN_FORMS.items():
                    q = s14._QUOTE_OF.get(fname)
                    if q and (q in v or "\\" in v):
                        continue
                    t = tmpl.replace("{{", "{").replace("}}", "}")
                    t = t.replace("{v}", s14.json_escape(v) if fname == "json"
                                  else v)
                    out.append(("%s/%s/%d/%d" % (fname, aname, length, i), t,
                                v, aname, fname, length))
    return out


def quoted_under_12(v):
    """The documented limit of round 8's fix (docs/storage.md; defined
    exactly as tests/test_mask_generated_causes.py ``quoted_under_12``):
    ``v`` opens with a quote after up to two string-prefix letters (r, b,
    u, f) and what the quotes hold, up to the matching quote, is under 12
    characters; the masker reads such a value as the short quoted
    password inside and keeps it."""
    i = 0
    while i < 2 and v[i:i + 1].lower() in ("r", "b", "u", "f"):
        i += 1
    if v[i:i + 1] not in ("\"", "'", "`"):
        return False
    k = v.find(v[i], i + 1)
    return k != -1 and k - i - 1 < 12


URL_QUOTES = "<>\"'`"


def cause18(v, form):
    """s15_cli_lib.cause15, with round 8's limit counted first and apart
    (``quoted-under-12``), whatever the form; and a URL password holding a
    quote, ``<``, ``>`` or a backquote filed under ``url-quote-or-angle``
    before the @-word and digits checks. cause15 checks those first, so it
    filed 46 of the 1,429 quote-holding URL passwords of round 8's seeds
    under ``url-at-word-then-slash`` (41) or ``url-digits-then-slash``
    (5), among them round 8's one kept URL password (s18r8/a):
    qa-s18-followup, scripts/qa/s18_followup_probe.py urls."""
    if quoted_under_12(v):
        return "quoted-under-12"
    if form == "url" and any(q in v for q in URL_QUOTES):
        return "url-quote-or-angle"
    return s15.cause15(v, form)


# ------------------------------------------------------------ world

PROJECT = s11.PROJECT
PM_MARK = {"CLAUDECODE": "1"}          # a host session: the PM (hosts off)


def lead_mark(squad):
    return {"PM_AGENT": "qa-s18-lead", "PM_SQUAD": squad}


def owner_mark(project=PROJECT):
    return {"PM_AGENT": "qa-s18-owner", "PM_ROADMAP": project}


AGENT_MARK = {"PM_AGENT": "qa-s18-security"}


class World18(s15.World15):
    """World15 (temp env, fake runners, no host marker) plus the fake
    product owner (``claude`` for the roadmap run)."""

    def __init__(self, prefix="qa-s18-sec-"):
        super().__init__(prefix=prefix)
        self.owner = os.path.join(self.tmp, "bin", "claude")
        with open(FAKE_OWNER) as src, open(self.owner, "w") as dst:
            dst.write("#!%s\n" % sys.executable + src.read().split("\n", 1)[1])
        os.chmod(self.owner, 0o755)

    def pm18(self, *argv, mark=None, rc=0, stdin=None, env=None):
        """``(code, out, err)`` of ``pm`` with ``mark`` (role markers) and
        ``env`` on top; fails on another exit code unless ``rc`` is None."""
        over = dict(mark or {})
        over.update(env or {})
        code, out, err = self.run14([str(a) for a in argv], markers=over,
                                    stdin=stdin)
        if rc is not None and code != rc:
            raise AssertionError("pm %s -> %d\n%s%s" % (
                " ".join(map(str, argv))[:300], code, out[-1500:],
                err[-1500:]))
        return code, out, err

    def owner_env(self, plan):
        return {"PM_CLAUDE_BIN": self.owner,
                "QA18_PLAN": json.dumps(plan),
                "QA18_PM": s11.PM, "QA18_PY": sys.executable}

    def all_text(self, skip=()):
        """Every stored string (DB cells, the DB files, files under the pm
        home and the temp HOME) as ``[(label, text)]``."""
        out = list(self.sql_dump())
        out.append(("db-file", self.db_bytes().decode("latin-1")))
        for path in self.stored_files(skip=skip):
            try:
                with open(path, "rb") as f:
                    out.append((os.path.relpath(path, self.tmp),
                                f.read().decode("utf-8", "replace")))
            except OSError:
                pass
        return out

    def leaks_in(self, probes, texts, floor=12):
        """Labels of ``texts`` holding a piece (``floor``+) of a probe."""
        return sorted({lbl for lbl, t in texts
                       if kept(probes, t, floor)})

    def wait_owner(self, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            _, out, _ = self.pm18("--json", "roadmap", "show", rc=None)
            try:
                st = json.loads(out)["run"]["state"]
            except (ValueError, KeyError, TypeError):
                st = None
            if st and st != "running":
                return json.loads(out)
            time.sleep(0.3)
        raise AssertionError("the owner run is still running")
