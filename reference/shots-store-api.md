## git-review-test-merge-recover-gc.commands

71 | `pm image list` | the project's images on Needs-you questions and answers, newest first: where each is, size, type, date and path; `--json`: `{project, images, bytes, limit}` (a project holds at most 512 MB) |

72 | `pm image prune --older-than DAYS [--apply]` | delete the files of attached images created more than DAYS days ago and mark their rows removed; without `--apply` it lists them. The user's only: an agent is refused |

## json-api.routes

615 | `POST /api/images/<project>?key=KEY` | the image's bytes as the body (`application/octet-stream`, at most 8 MB, page token): a draft for Needs-you item KEY; 201 `{image}`; 400 type, damage, pixels, empty, `setup:` key, same image twice; 404 nothing waits as KEY; 409 six already or 512 MB; 413 |

616 | `GET /api/images/<project>?key=KEY` | `{images: [image]}`: KEY's drafts in order; `image` is `{id, url, type, width, height, bytes, missing, state, key}` |

617 | `GET /api/images/<project>/<id>` / `DELETE ...` | the image's bytes with its checked type, `nosniff`, a sandboxing CSP, `Cross-Origin-Resource-Policy: same-origin`, `private, no-cache` and an ETag (304) / remove a draft: `{deleted: ID}`, 409 for an attached image |
