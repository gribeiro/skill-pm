"""Conformance and determinism checks on a program's synthetic sample."""
from pmtool import source_records as wire, source_run

# A fixed window keeps proposal checks reproducible. Cover common fixture dates
# without making the program use pm's clock or the live source.
SAMPLE_SINCE = "1970-01-01T00:00:00Z"
SAMPLE_UNTIL = "2100-01-01T00:00:00Z"


def check_sample(version, *, since=SAMPLE_SINCE, until=SAMPLE_UNTIL,
                 deadline=None, pm_home=None):
    protocol = version.protocol
    kwargs = {"deadline": deadline, "pm_home": pm_home}
    items = protocol.sample_items
    records = source_run.map_twice(version, items, since, until, **kwargs)
    expected = protocol.sample_records
    canonical = wire.encode(records)
    if canonical != wire.encode(expected):
        raise wire.SourceError("not_conforming",
                               locator=source_run.first_difference(expected, records))
    changed = items
    for field in protocol.left_out:
        changed = [dict(item, **{field: ("pm-changed-" + item[field]
                                        if isinstance(item[field], str) else item[field] + 1)})
                   for item in changed]
        _, output = source_run.map_once(version, changed, since, until, **kwargs)
        if canonical != wire.encode(output):
            raise wire.SourceError("uses_left_out_field", field=field)
    return {"conforms": True, "sample_identical": True}
