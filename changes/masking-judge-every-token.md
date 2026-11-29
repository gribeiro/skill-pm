- Masking judges every run of key characters wherever it stands
  (`mask_rules.standing`): a provider key with a prefix no rule lists, a
  value after a header, name or separator no rule lists, a URL's password
  or path segment, a key on a line of its own is masked when it looks
  generated (letters outside words, two of lower case, upper case and
  digits). Hex strings, UUIDs, base64 data, base64 of text and ids with a
  known prefix are left to their context; the one list is of what is kept.
  Also: separators as a class (`?=`, `+=`, `||=`, `??=`, `<-`, `::`, `≔`),
  private-key body lines with any line prefix (`cat -n`, `# `, `> `), a
  secret continued on the next line, a quoted value over a line break,
  `''x...` and regex-looking generated values; a failed run's detail keeps
  pm's exit line and what comes before a key block.
