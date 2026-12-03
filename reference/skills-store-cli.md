## project-and-tasks.commands

51 | `pm skill list [--deleted]` / `pm skill show SLUG` | list or show a Skill board saved job in this project |

52 | `pm skill add --file PATH` / `pm skill edit SLUG --revision N --file PATH` | save or edit a job from a UTF-8 JSON object (32 KiB at most, `-` for stdin). The user only |

53 | `pm skill copy SLUG --slug NEW [--title TITLE] [--builtin-version]` / `pm skill delete SLUG --revision N` | copy a saved job or soft-delete it and keep its history. The user only |

## json-api.routes

1810 | `GET /api/skills/<project>` | list definitions and model choices with `{project,jobs,models}`. Use `deleted=1` to include deleted definitions |

1811 | `POST /api/skills/<project>` | add a saved job from a JSON definition (201, `{job}`). Loopback only |

1812 | `GET /api/skills/<project>/jobs/<slug>` | show one saved job (`{job}`) |

1813 | `PATCH /api/skills/<project>/jobs/<slug>` | edit with `{revision,changes}` and return `{job}`. Loopback only |

1814 | `POST /api/skills/<project>/jobs/<slug>/copy` | copy with `{slug,title?,builtin_version?}` (201, `{job}`). Loopback only |

1815 | `DELETE /api/skills/<project>/jobs/<slug>` | soft-delete with `revision=N` in the query and return `{job}`. Loopback only |
