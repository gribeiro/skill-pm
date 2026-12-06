"""Deterministic selection for the stand-up job on a generic source."""

import re
import unicodedata

from pmtool import source_records as wire

KEY = "stand-up"
DAYS = 14
LIMIT = 5
CHOOSE_SOURCE = "Choose a notes or mail source."
ONE_SOURCE = "Choose only one notes or mail source."
TITLE = re.compile(r"\b(?:stand-up|stand up|standup)\b")


def select(records):
    """Keep up to five distinct notes from the newest matching UTC day."""
    selected = []
    seen = set()
    latest = None
    for record in wire.order_by_time(records):
        title = unicodedata.normalize("NFC", record["title"]).casefold()
        if not TITLE.search(title) or not record["text"].strip():
            continue
        day = wire.instant(record["at"]).date()
        if latest is not None and day != latest:
            break
        latest = day
        body = unicodedata.normalize("NFC", record["text"].replace("\r\n", "\n")).strip()
        signature = (" ".join(title.split()), body)
        if signature not in seen:
            selected.append(record)
            seen.add(signature)
            if len(selected) == LIMIT:
                break
    return selected
