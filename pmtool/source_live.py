"""Read a source twice in one frozen window without persisting its output."""

import time

from pmtool import source_folder, source_run
from pmtool import source_records as wire


def _program(version, since, until, secrets, *, pm_home, hash_seed):
    raw, items = source_run.fetch(version, since, until, secrets, pm_home=pm_home,
                                  hash_seed=hash_seed)
    mapped, records = source_run.map_pair(version, items, since, until,
                                          secret_values=tuple(secrets.values()), pm_home=pm_home)
    return raw, items, mapped, records, 0


def _folder(config, since, until, **kwargs):
    items, counts = source_folder.fetch(config, since, until, **kwargs)
    records = source_folder.map_items(items, since, until)
    mapped = wire.encode(records)
    if mapped != wire.encode(source_folder.map_items(items, since, until)):
        raise wire.SourceError("not_deterministic")
    return wire.encode(items), items, mapped, records, counts["clipped"]


def compare(since, until, *, version=None, config=None, secrets=None, pm_home=None):
    started = time.monotonic()

    def read(seed):
        if version is None:
            return _folder(config, since, until)
        return _program(version, since, until, secrets, pm_home=pm_home, hash_seed=seed)

    first, second = read(0), read(1)
    if first[0] != second[0]:
        if version is None:
            third, _ = source_folder.fetch(config, since, until)
            stable = wire.encode(third) == second[0]
        else:
            # Repeat the first seed so seed-dependent replies cannot look like
            # a live change that settled to the second reply.
            third, _ = source_run.fetch(version, since, until, secrets, pm_home=pm_home)
            stable = third == second[0]
        raise wire.SourceError("input_changed" if stable and first[1] != second[1]
                               else "not_deterministic",
                               locator=source_run.first_difference(first[3], second[3]))
    if first[2] != second[2]:
        raise wire.SourceError("not_deterministic",
                               locator=source_run.first_difference(first[3], second[3]))
    raw, items, mapped, records, clipped = first
    return (dict(items=len(items), records=len(records), bytes=len(raw) + len(mapped),
                 clipped=clipped, seconds=round(time.monotonic() - started, 2)),
            wire.pack(records, since, until)["records"])
