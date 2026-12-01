section: Fixed
- The knowledge base import no longer creates a project by itself: `pm kb import` creates it as every other write does (in a plain folder, only after `pm project set`, as before), and the import's writer refuses a project that doesn't exist, so no future caller can bring back a stray project (`pmtool/kb_import.py`).
