section: Fixed
- The board no longer downloads all of its files on every load: `pm serve` sends each static file
  with a content `ETag` and `Cache-Control: no-cache` and answers a current copy with 304 Not Modified,
  so a reload of a 300-task board moves about 170 KB instead of 2.3 MB. The page itself stays
  `no-store` (it carries the write token) and names a mark of the files; after pm's code changes the
  next load gets the new files, and a Back/Forward load that would run stored copies reloads first
  (`pmtool/static_cache.py`).
