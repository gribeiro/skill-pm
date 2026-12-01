section: Fixed
- A board opened to the network (`pm serve --lan`) no longer answers with
  its old code after it restarts on new code. The old server kept taking
  connections on the network listener's shared socket until its loopback
  loop had ended (half a second, much longer on a busy machine), so a page
  on another device could get the old build id, and the old code, after
  the new server was already serving. Now the old server stops accepting
  on every listener at once as soon as the new one says it is ready
  (`pmtool/serve_handover.py`). This was the cause of the flaky
  `test_lan_restart` failure ("'<old build>' != '<new build>'").
