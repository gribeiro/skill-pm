## git-review-test-merge-recover-gc.commands

75 | a squad's work in `pm test`, `pm review`, `pm merge` (`--into` too) and `pm squad integrate` | its type's `check` runs instead of `test_cmd`, saying which (`check` in `--json`), only for a built-in or accepted type; a type pm can't use is refused. `pm review` prints the type's checklist ([squad types](docs/squad-types.md)) |

76 | `pm merge SLUG` of a squad task whose type has `review: user` | refused, `--force` too, until the user said "Merge it" in Needs you for the branch's current head (less than 24 hours ago); a batch refuses it too |
