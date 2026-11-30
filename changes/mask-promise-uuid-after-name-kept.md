section: Security
- Masking: a UUID after a secret's name (`api_key: <uuid>`) is masked
  also when its first group is hex letters only (about 1 in 2,500 UUIDs):
  that group made it read as a lower-case slug, which a value after a
  name may be and stay. A UUID is now judged by its context, whatever its
  groups hold (`mask_rules._slug`, `plain`). The contract test that failed
  in 40 of 2,000 seeds on this now has a case of that shape on every
  seed, and prints each kept case whole.
