## project-and-tasks.commands

54 | `pm source list` | list live folder and program sources |

55 | `pm source status NAME` / `pm source show NAME [--proposed]` | read source status and secret presence, or the protocol, checks, listing, digest and code |

56 | `pm source add-folder NAME PATH --content TYPE` | add a folder as the PM or user, with content `mail`, `notes`, `calendar` or `other` |

57 | `pm source pause NAME` / `pm source resume NAME` | pause or resume a source as the PM or user |

58 | `pm source remove NAME` | revoke a source and remove its secrets as the PM or user |

## json-api.routes

1830 | `GET /api/sources` | list live sources as `{sources}`. Loopback only |

1831 | `POST /api/sources` | add a folder with `{name,path,content}` (201, `{source}`). Loopback only |

1832 | `GET /api/sources/<name>` | read source status, approval and secret presence. Loopback only |

1833 | `GET /api/sources/<name>/show?proposed=` | read `{protocol,checks,listing,digest,code}`. Loopback only |

1834 | `POST /api/sources/<name>/pause` / `POST /api/sources/<name>/resume` | send `{}` and get `{source,stops_requested}`. Loopback only |

1835 | `DELETE /api/sources/<name>` | remove a source and revoke its open runs, returning `{source,stops_requested}`. Loopback only |

1836 | `POST /api/sources/<name>/approve` | approve using `{digest,acks}`. Returns `{source,counts}`. Loopback only |

## settings.list

75 - **Sources:** add a folder or write a program with the PM. Read the protocol, see approval details, pause or remove a source. Select sources per saved job in the Skill board editor. Source management stays on this computer.
