"""Conformance and determinism checks on a program's synthetic sample."""
from datetime import timedelta

from pmtool import source_records as wire, source_run

# A fixed window keeps proposal checks reproducible. Cover common fixture dates
# without making the program use pm's clock or the live source.
SAMPLE_SINCE = "1970-01-01T00:00:00Z"
SAMPLE_UNTIL = "2100-01-01T00:00:00Z"
SECOND = timedelta(seconds=1)
TICK = timedelta(microseconds=1)


def _expect(expected, output):
    if wire.encode(expected) != wire.encode(output):
        raise wire.SourceError("not_conforming",
                               locator=source_run.first_difference(expected, output))


def _variants(kind):
    if kind == "integer":
        return (lambda value: value + 1, lambda value: value - 1, lambda value: 0)
    return (lambda value: "pm-changed-" + value, lambda value: value + "-pm-changed",
            str.swapcase, lambda value: "")


def _changed_items(protocol, field, transform):
    items = []
    for item in protocol.sample_items:
        value = transform(item[field])
        candidate = dict(item, **{field: value})
        # A string probe can grow beyond the item cap. Keep the wire contract
        # and let the other probes still vary this value.
        try:
            fits = len(wire.encode(candidate)) <= wire.ITEM_BYTES
        except ValueError:
            fits = False
        items.append(candidate if fits else item)
    return sorted(items, key=lambda item: tuple(item[key] for key in protocol.order))


def _narrow_window(records, since, until):
    # Keep the earliest timestamp when other timestamps can be excluded.
    # With one timestamp, cut before it where possible to test the end boundary.
    stamps = sorted({wire.instant(row["at"]) for row in records})
    if len(stamps) > 1:
        return stamps[0], min(stamps[1], stamps[0] + SECOND)
    first = stamps[0] if stamps else until
    if first > since:
        end = min(first, until)
        return max(since, end - SECOND), end
    if until - since > TICK:
        return since + TICK, min(until, since + SECOND)
    # A one-tick caller window has no smaller nonempty subwindow.
    return since, until


def check_sample(version, *, since=SAMPLE_SINCE, until=SAMPLE_UNTIL,
                 deadline=None, pm_home=None):
    protocol = version.protocol
    kwargs = {"deadline": deadline, "pm_home": pm_home}
    items = protocol.sample_items
    expected = protocol.sample_records
    since, until = wire.window(since, until)
    records = source_run.map_twice(version, items, since, until, **kwargs)
    _expect(expected, records)

    canonical = wire.encode(records)
    for field in protocol.left_out:
        for transform in _variants(protocol.fields[field]):
            changed = _changed_items(protocol, field, transform)
            if changed != items:
                _, output = source_run.map_once(version, changed, since, until, **kwargs)
                if canonical != wire.encode(output):
                    raise wire.SourceError("uses_left_out_field", field=field)

    start, end = _narrow_window(expected, since, until)
    _, narrowed = source_run.map_once(version, items, start, end, **kwargs)
    _expect([row for row in expected if start <= wire.instant(row["at"]) < end], narrowed)
    _, limited = source_run.map_once(version, items, since, until, max_records=1, **kwargs)
    _expect(wire.order_by_time(expected)[:1], limited)
    return {"conforms": True, "sample_identical": True}
