section: Fixed
- A project set up from the board alone: its knowledge base setup page
  said "Repository: not known yet" until `pm project set` ran inside the
  repository. Now the first `pm kb brief` run inside the repository (every
  worker reads one) records it too, and Settings > Project has a
  read-only Repository line under the conventions: the repository the
  page names, or "Not known yet" with the commands that record it
  (`pmtool/static/settings-kb-setup.js`, `GET /api/projects/<name>/kb-setup`,
  `kb_setup.record_root`).
