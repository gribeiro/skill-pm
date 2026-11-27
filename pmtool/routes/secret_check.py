"""``/api/secret-check``: does text the user is typing look like it holds a
secret? The board's warning before saving (``static/secret-warning.js``);
nothing is stored. The rule: agent text is masked when it is written,
the user's own text is stored as typed, with this warning first
(:mod:`pmtool.text_mask`)."""

from pmtool import text_mask
from pmtool.routes import HTTPError, route

MAX_TEXT = 64 << 10


@route("POST", "secret-check", doc="""{text}: {kinds: [kind], warning:
       text or null} for text that looks like it holds a secret (a
       private key, an API key, a JWT, an authorization header, a stored
       model key); nothing is stored""")
def secret_check(req):
    text = req.body.get("text")
    if not isinstance(text, str):
        raise HTTPError(400, "field 'text' must be a string", field="text")
    text = text[:MAX_TEXT]
    found = text_mask.kinds(text, text_mask.model_keys(req.conn))
    return {"kinds": found,
            "warning": text_mask.WARNING % ", ".join(found) if found
            else None}
