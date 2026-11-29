- Spike results no longer overwrite another spike's page. A merged spike's
  write-up went to "the spike page linked to the task", so a task the request
  assistant had linked to an older spike's page (related reading) replaced
  that page's title, summary and body. Each save now records its task in its
  knowledge base event, and a write-up goes to the page holding that task's
  write-up, else to the task's slug; a link never makes a page the target. An
  existing entry that isn't this task's page is never overwritten: `pm merge`
  and `pm task move ... done` warn (the merge stands) and `pm kb spike` fails,
  both with the `pm kb spike SLUG --entry SLUG-result` to run; the new
  `pm kb spike --replace` overwrites a page anyway and says what it held and
  how to get it back. A merge train now prints each spike's "saved page" line
  (`pmtool/kb_spike.py`).
