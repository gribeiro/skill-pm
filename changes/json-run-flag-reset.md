section: Fixed
- A `--json` command no longer leaves its "render as data" setting on after it ends: a later text command in the same process (a handler called directly, as tests do) rendered others' words unquoted for an agent. It made `test_status_line_fence` fail whenever it shared a process with `test_status_all`.
