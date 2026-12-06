"""Token counts of a Codex run, and its cost when the model's price is
known (task hosts-codex-transcripts-no-cost; docs/hosts.md, "Cost").

Codex records no cost, only tokens:

* a Codex session file (``~/.codex/sessions/.../rollout-*.jsonl``, see
  :mod:`pmtool.transcript_codex`) has ``event_msg`` lines of ``type``
  ``token_count`` whose ``info.total_token_usage`` is the thread's running
  total (``input_tokens``, ``cached_input_tokens``, ``output_tokens``,
  ...), and ``turn_context`` lines naming the ``model`` of each turn. A
  sub-agent's file starts with its parent's history, but its counts are
  its own (they start again from zero);
* ``codex exec --json`` (the ``codex`` runner's log) ends each turn with
  ``{"type": "turn.completed", "usage": {...}}``, that turn's counts, and
  names no model.

``input_tokens`` includes the cached ones. A cost is worked out only from
a price in the model registry: ``options.price`` of the registered model
whose name, model id or Codex name (``options.host_alias.codex``) is the
model the run used, in US dollars per million tokens::

    pm model update NAME --option 'price={"input": 1.0,
        "cached_input": 0.1, "output": 8.0}'

(``cached_input`` defaults to ``input``). pm ships no price: without one
the cost is "not known", never zero. Standard library only.
"""

import json

KEYS = ("input_tokens", "cached_input_tokens", "output_tokens")
PRICE_KEYS = ("input", "cached_input", "output")
SCAN_BYTES = 64 << 20     # read at most this much of a file
MAX_LINE = 8 << 20


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 \
        else None


def counts(raw):
    """``{input_tokens, cached_input_tokens, output_tokens}`` from a usage
    object, or None when it has no input or output count."""
    if not isinstance(raw, dict):
        return None
    out = {k: _int(raw.get(k)) for k in KEYS}
    if out["input_tokens"] is None and out["output_tokens"] is None:
        return None
    return {k: v or 0 for k, v in out.items()}


def thread_total(payload):
    """A rollout ``token_count`` payload's running total, or None."""
    info = payload.get("info") if isinstance(payload, dict) else None
    return counts(info.get("total_token_usage")) \
        if isinstance(info, dict) else None


class Tally:
    """Usage of one file, fed one parsed line at a time."""

    def __init__(self):
        self.total = None     # rollout: the last running total
        self.turns = None     # codex exec --json: sum of turn.completed
        self.model = None

    def feed(self, obj):
        if not isinstance(obj, dict):
            return
        t, p = obj.get("type"), obj.get("payload")
        if t == "turn.completed":
            c = counts(obj.get("usage"))
            if c:
                self.turns = {k: (self.turns or {}).get(k, 0) + c[k]
                              for k in KEYS}
        elif t == "turn_context" and isinstance(p, dict):
            if isinstance(p.get("model"), str) and p["model"].strip():
                self.model = p["model"].strip()
        elif t == "event_msg" and isinstance(p, dict) and \
                p.get("type") == "token_count":
            self.total = thread_total(p) or self.total
        elif t == "pm-item" and isinstance(obj.get("item"), dict):
            u = obj["item"].get("usage")   # an archived copy
            c = counts(u)
            if c:
                self.total = c
                if isinstance(u.get("model"), str) and u["model"]:
                    self.model = u["model"]

    def usage(self):
        c = self.total or self.turns
        if c is None:
            return None
        return dict(c, model=self.model)


def scan(path, roots=None):
    """The usage recorded in the run file ``path`` (a Codex session file,
    a ``codex exec --json`` log or pm's archived copy): ``{input_tokens,
    cached_input_tokens, output_tokens, model}`` (``model`` None when the
    file doesn't name it), or None (no counts, or the file can't be read
    from the folders pm reads)."""
    from pmtool import transcripts
    if not path:
        return None
    f, _why = transcripts.open_checked(path, roots)
    if f is None:
        return None
    tally, left = Tally(), SCAN_BYTES
    with f:
        for line in f:
            left -= len(line)
            if left < 0:
                break
            if len(line) > MAX_LINE or not (
                    b'"token_count"' in line or b'"turn.completed"' in line
                    or b'"turn_context"' in line or b'"usage"' in line):
                continue
            try:
                tally.feed(json.loads(line.decode("utf-8", "replace")))
            except ValueError:
                continue
    return tally.usage()


# ------------------------------------------------------------- price

def check_price(price):
    """``options.price`` cleaned: ``{input, cached_input?, output}``,
    US dollars per million tokens, numbers >= 0. ValueError otherwise."""
    if not isinstance(price, dict):
        raise ValueError("price must be an object such as {\"input\": 1.0, "
                         "\"cached_input\": 0.1, \"output\": 8.0} (US "
                         "dollars per million tokens)")
    extra = sorted(k for k in price if k not in PRICE_KEYS)
    if extra:
        raise ValueError("price: unknown field %s (fields: %s)"
                         % (", ".join(map(repr, extra)),
                            ", ".join(PRICE_KEYS)))
    out = {}
    for k in PRICE_KEYS:
        v = price.get(k)
        if v is None:
            if k == "cached_input":
                continue
            raise ValueError("price needs %r (US dollars per million "
                             "tokens)" % k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or \
                v < 0 or v != v or v == float("inf"):
            raise ValueError("price %r must be a number of 0 or more" % k)
        out[k] = v
    return out


def _price_of(m):
    try:
        return check_price((m.get("options") or {}).get("price"))
    except ValueError:
        return None


def find_price(conn, model, rows=None):
    """``(registry name, price)`` of the registered model that ``model``
    names (its name, model id or Codex name), or ``(None, None)``.
    ``rows`` may be the registry already read by the caller."""
    if not model:
        return None, None
    if rows is None:
        if conn is None:
            return None, None
        from pmtool import models
        rows = models.list_models(conn)
    for field in ("name", "model_id", "codex"):
        for m in rows:
            if field == "codex":
                alias = (m.get("options") or {}).get("host_alias")
                value = alias.get("codex") if isinstance(alias, dict) \
                    else None
            else:
                value = m.get(field)
            price = _price_of(m) if value == model else None
            if price:
                return m["name"], price
    return None, None


def cost(usage, price):
    """US dollars for ``usage`` at ``price``, rounded to 6 places."""
    cached = min(usage["cached_input_tokens"], usage["input_tokens"])
    fresh = usage["input_tokens"] - cached
    usd = (fresh * price["input"]
           + cached * price.get("cached_input", price["input"])
           + usage["output_tokens"] * price["output"]) / 1e6
    return round(usd, 6)


def tokens_text(usage):
    """"Used 1,422,871 input tokens (1,367,936 cached), 4,425 output
    tokens". (Not after a "Tokens:" label: the masker takes the number
    after one for a secret.)"""
    return "Used %s input tokens (%s cached), %s output tokens" % (
        "{:,}".format(usage["input_tokens"]),
        "{:,}".format(usage["cached_input_tokens"]),
        "{:,}".format(usage["output_tokens"]))


def describe(conn, usage, run_model=None, rows=None):
    """``usage`` with ``model`` (the one the run used: the file's, else
    ``run_model``), ``cost_usd`` (None when not known), ``priced_as``
    (the registry entry whose price was used) and ``text``, e.g. "Used
    12,000 input tokens (8,000 cached), 900 output tokens; cost not known
    for gpt-x" or "...; cost $0.0123 at the registry's price for gpt-x"."""
    model = usage.get("model") or run_model
    name, price = find_price(conn, model, rows)
    usd = cost(usage, price) if price else None
    text = tokens_text(usage) + "; "
    if usd is not None:
        text += "cost $%.4f at the registry's price for %s" % (usd, model)
    elif model:
        text += "cost not known for %s" % model
    else:
        text += "cost not known (the model is not recorded)"
    return dict({k: usage[k] for k in KEYS}, model=model, cost_usd=usd,
                priced_as=name, text=text)
