## project-and-tasks.commands

54 | `pm source list` | list local source connections. The user only |

55 | `pm source connect --file PATH` | connect a source from 8 KiB of UTF-8 JSON at most, with `kind`, `name` and `config`. The user only |

56 | `pm source targets apple_notes` / `pm source targets apple_calendar` | list accessible Apple container IDs and names from a foreground terminal. The user only |

57 | `pm source set-password ID` | read the IMAP app password without echo in a terminal and replace its Keychain item. The user only |

58 | `pm source check ID` / `pm source disconnect ID` | check a source in the foreground or revoke access and clear its credentials. The user only |

## json-api.routes

1830 | `GET /api/sources` | list connected sources as `{sources}`. Loopback only |

1831 | `POST /api/sources` | connect with `{kind,name,config}` (201, `{source}`). Loopback only |

1832 | `POST /api/sources/<id>/check` | check access with `{}` and return `{source}`. Loopback only |

1833 | `DELETE /api/sources/<id>` | disconnect and return `{source,stops_requested,credential_removed}`. Loopback only |

## settings.list

75 - **Sources:** connect once, check access and disconnect. Select sources per saved job in the Skill board editor. IMAP app passwords are entered in a terminal and stored in Keychain. Source management stays on this computer.
