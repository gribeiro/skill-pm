"""Key names and the one text-box rule for every terminal screen.

Pure: no curses. `tui_terminal.read_key` is the only decoder of what the
terminal sends; it hands every screen one of three things:

- a key name, a lowercase string of two or more characters: "up", "down",
  "left", "right", "home", "end", "pgup", "pgdn", "insert", "delete",
  "backspace", "enter", "esc", "tab", "shift+tab", "shift+left",
  "shift+right", "resize", "f1" to "f12", and "ctrl+a" to "ctrl+z" for
  the control keys without a name of their own (Ctrl+I is "tab", Ctrl+J
  and Ctrl+M are "enter", Ctrl+H is "backspace"). A key curses knows but
  this list does not is "key:" and curses' own name, lowercased;
- printable text: one character, as typed ("q", "<", "界");
- a `Paste`: what the terminal pasted, kept apart from keys so pasted
  text can never act as a shortcut (bracketed paste).

`name` turns a raw character into its name, and leaves names, text and
pastes as they are, so key handlers may be called with either.
"""

from dataclasses import dataclass, replace
import unicodedata


_NAMED = {"\n": "enter", "\r": "enter", "\x1b": "esc", "\t": "tab",
          "\x7f": "backspace", "\b": "backspace", "\x00": "ctrl+space",
          "\x1c": "ctrl+\\", "\x1d": "ctrl+]", "\x1e": "ctrl+^",
          "\x1f": "ctrl+_"}


@dataclass(frozen=True)
class Paste:
    """Pasted text. None when the paste was longer than a request may be."""

    text: str | None


def name(key):
    """Return the name of a raw control character; anything else as is."""
    if isinstance(key, str) and len(key) == 1:
        if key in _NAMED:
            return _NAMED[key]
        if key < " ":
            return "ctrl+" + chr(ord(key) + 96)
    return key


_DRAWN = {"←": ("left",), "→": ("right",), "↑": ("up",), "↓": ("down",),
          "←→": ("left", "right"), "↑↓": ("up", "down"), "enter": ("enter",),
          "esc": ("esc",), "tab": ("tab",), "shift+tab": ("shift+tab",),
          "pgup": ("pgup",), "pgdn": ("pgdn",), "home": ("home",), "end": ("end",)}


def names(drawn):
    """The key names a key bar or keys page entry stands for.

    "←→ ↑↓" is left, right, up and down; "1-4 o" is 1 to 4 and o; "[ ]"
    is [ and ]; "Ctrl+O" is ctrl+o. A word ending in ":" ("Typing:") is
    a heading, not a key.
    """
    out = []
    for word in drawn.split():
        low = word.lower()
        if len(low) > 1 and low.endswith(":"):
            continue
        if low in _DRAWN:
            out.extend(_DRAWN[low])
        elif low.startswith("ctrl+"):
            out.append(low)
        elif len(word) == 3 and word[1] == "-" and word[0] < word[2]:
            out.extend(chr(c) for c in range(ord(word[0]), ord(word[2]) + 1))
        elif len(word) == 1:
            out.append(word)
        else:
            raise ValueError(f"not a key: {word!r} in {drawn!r}")
    return tuple(out)


def is_text(key):
    """True for one typed character a text box may insert."""
    return (isinstance(key, str) and len(key) == 1
            and (key.isprintable() or unicodedata.category(key) == "Cf"))


@dataclass(frozen=True)
class Draft:
    """The text in a text box and the cursor's place in it."""

    text: str = ""
    cursor: int = 0

    def edit(self, key, multiline, limit=None):
        """Apply a key that edits; return self for any other key."""
        before, after = self.text[:self.cursor], self.text[self.cursor:]
        start = before.rfind("\n") + 1
        end = self.cursor + len(after.partition("\n")[0])
        if key == "left":
            return replace(self, cursor=max(0, self.cursor - 1))
        if key == "right":
            return replace(self, cursor=min(len(self.text), self.cursor + 1))
        if key == "home":
            return replace(self, cursor=start)
        if key == "end":
            return replace(self, cursor=end)
        if key == "up" and start:
            previous = self.text.rfind("\n", 0, start - 1) + 1
            return replace(self, cursor=min(start - 1, previous + self.cursor - start))
        if key == "down" and end < len(self.text):
            next_start = end + 1
            next_end = self.text.find("\n", next_start)
            if next_end < 0:
                next_end = len(self.text)
            return replace(self, cursor=min(next_end, next_start + self.cursor - start))
        if key == "backspace" and before:
            return Draft(before[:-1] + after, self.cursor - 1)
        if key == "delete":
            return Draft(before + after[1:], self.cursor)
        if key == "ctrl+u":
            return Draft()
        if isinstance(key, Paste):
            value = (key.text or "").replace("\r\n", "\n").replace("\r", "\n")
            if not multiline:
                value = value.replace("\n", " ")
        elif key == "ctrl+o" and multiline:
            value = "\n"
        elif key == "tab" and multiline:
            value = "\t"
        elif is_text(key):
            value = key
        else:
            return self
        # Keep Unicode formatting in the stored draft. The renderer strips
        # it for display. Pasted terminal controls never reach the box.
        value = "".join(ch for ch in value if ch in "\t\n"
                        or unicodedata.category(ch) not in ("Cc", "Cs"))
        if limit is not None:
            value = value[:max(0, limit - len(self.text))]
        return Draft(before + value + after, self.cursor + len(value))


def box_key(draft, key, multiline=True, limit=None):
    """The one text-box rule. Return (draft, outcome).

    Enter sends: outcome "send", the draft unchanged (the caller sends it
    and clears it). Esc leaves the box and keeps the draft: outcome
    "close". Ctrl+O starts a new line (in a box of one line, nothing).
    Ctrl+U empties the box. A paste keeps its line breaks (spaces in a box
    of one line). Arrows, Home, End, Backspace and Delete edit. Anything
    else is outcome "" and leaves the draft as it was.
    """
    if key == "enter":
        return draft, "send"
    if key == "esc":
        return draft, "close"
    return draft.edit(key, multiline, limit), ""
