"""qa-s11-security in headless Chrome: plant the fake keys of
s11_secrets_lib.py (through bin/pm, as an agent) into the temp DB of
scripts/qa/board_pages_qa.py's Harness (used by import, not changed), then
read every board page, every planted task's detail sheet and transcript
viewer: the DOM (``outerHTML``: text, attribute values, ``title``
tooltips, ``aria-*``), input values and the accessibility tree.

``start(bpq)`` -> ``(harness, world)``; ``collect(h, w, bpq)`` ->
``{page: text}``; ``stop(h, w)``. Screenshots of a few surfaces go to
``$QA_S11_SHOTS`` when set. Standard library only.
"""

import json
import os
import pathlib
import time

import s11_secrets_lib as lib

DOM_JS = r"""(() => {
  const parts = [document.documentElement.outerHTML];
  if (document.body) parts.push(document.body.innerText);
  for (const el of document.querySelectorAll('input, textarea, select'))
    parts.push(String(el.value || ''));
  for (const el of document.querySelectorAll('*'))
    if (el.shadowRoot) parts.push(el.shadowRoot.innerHTML);
  return parts.join('\n');
})()"""

PAGES = (("board", "/"), ("settings", "/settings"),
         ("settings-project", "/settings/project"),
         ("models", "/settings/models"), ("plugins", "/settings/plugins"),
         ("settings-board", "/settings/board"), ("triage", "/triage"),
         ("squads", "/squads"), ("squad-web", "/squad/web"),
         ("squad-ops", "/squad/ops"), ("inbox", "/inbox"))


def start(bpq):
    holder = {}

    def seed(conn, tmp, repo):
        w = lib.World(prefix="qa-s11-chrome-")
        home = pathlib.Path(tmp) / "home"
        w.home, w.db, w.repo = str(home), str(home / "pm.db"), str(repo)
        w.inputs = str(home / "s11-inputs")
        os.makedirs(w.inputs, exist_ok=True)
        w.env.update({"PM_DB": w.db, "PM_HOME": w.home})
        w.lenient = True
        holder["w"] = w
        lib.plant_text_paths(w)
        lib.plant_name_paths(w)
        lib.plant_git(w)
        lib.plant_requests(w)
        lib.plant_transcripts(w)
        return {"s11": True}

    h = bpq.Harness(extra_seed=seed)
    h.__enter__()
    return h, holder["w"]


def stop(h, w):
    try:
        h.__exit__(None, None, None)
    finally:
        if w is not None:
            import shutil
            shutil.rmtree(w.tmp, True)


def _ax(h):
    out = []
    try:
        nodes = h.ax_nodes()
    except Exception as e:  # noqa: BLE001 - recorded, not fatal
        return "AX tree failed: %s" % e
    for n in nodes:
        for k in ("name", "value", "description"):
            v = (n.get(k) or {}).get("value")
            if isinstance(v, str) and v:
                out.append(v)
        for p in n.get("properties") or []:
            v = (p.get("value") or {}).get("value")
            if isinstance(v, str) and v:
                out.append(v)
    return "\n".join(out)


def _read(h, pages, name, shots=None):
    time.sleep(0.6)
    pages[name] = (h.js(DOM_JS) or "") + "\n" + _ax(h)
    if shots:
        try:
            h.out = pathlib.Path(shots)
            h.out.mkdir(parents=True, exist_ok=True)
            h.shot(name.replace(" ", "-") + "-1440-light")
        except Exception:  # noqa: BLE001 - a screenshot is optional
            pass


def collect(h, w, bpq, shots=None):
    shots = shots or os.environ.get("QA_S11_SHOTS")
    pages = {}
    h.view("1440", "light")
    for name, path in PAGES:
        try:
            h.goto(path)
        except Exception as e:  # noqa: BLE001
            pages["error " + name] = "goto failed: %s" % e
            continue
        _read(h, pages, name, shots if name in ("board", "models",
                                                "triage") else None)
    # every planted task's detail sheet (and its transcript viewer)
    h.goto("/")
    slugs = sorted(s for s in h.js(
        "[...document.querySelectorAll('article.card')].map(c => "
        "c.dataset.id)") or [] if s.startswith(lib.PROJECT + "--s11-"))
    for tid in slugs:
        slug = tid.split("--", 1)[1]
        try:
            h.open_task(slug)
            time.sleep(1.0)     # the Code section and comments load
            _read(h, pages, "detail " + slug,
                  shots if slug in ("s11-git", "s11-esc") else None)
        except Exception as e:  # noqa: BLE001
            pages["error detail " + slug] = "open failed: %s" % e
        h.close_dialogs()
    for slug in sorted(w.facts.get("tx_paths", {})) + ["s11-worker"]:
        try:
            bpq.open_transcript(h, slug)
            # long items are collapsed: expand every one before reading
            for _ in range(3):
                n = h.js("(() => { const b = [...document.querySelectorAll("
                         "'#transcript button')].filter(x => /show all|show "
                         "more|expand/i.test(x.textContent)); b.forEach(x => "
                         "x.click()); return b.length; })()")
                if not n:
                    break
                time.sleep(0.4)
            _read(h, pages, "transcript " + slug,
                  shots if slug == "s11-tx-lines" else None)
        except Exception as e:  # noqa: BLE001
            pages["error transcript " + slug] = "open failed: %s" % e
        h.close_dialogs()
    # the phone width: the board and one sheet
    h.view("390", "dark")
    h.goto("/")
    _read(h, pages, "board 390")
    return pages


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import board_pages_qa as bpq
    h, w = start(bpq)
    try:
        pages = collect(h, w, bpq, shots=sys.argv[1] if len(sys.argv) > 1
                        else None)
        leaks = {}
        for pid, pl in sorted(w.plants.items()):
            hit = [p for p, t in pages.items()
                   if pl.probes and any(x in t for x in pl.probes)]
            if hit:
                leaks[pid] = hit
        json.dump({"pages": sorted(pages),
                   "errors": {k: v for k, v in pages.items()
                              if k.startswith("error")},
                   "leaks": leaks}, sys.stdout, indent=1)
    finally:
        stop(h, w)
