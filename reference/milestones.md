## milestones.commands

10 | `pm milestone add NAME [--goal G] [--target YYYY-MM-DD]` | add an open milestone |

20 | `pm milestone close NAME [--force]` | close it; refused while one of its sprints is open, unless `--force` |

30 | `pm milestone list [--open]` | milestones with their progress, open first |

40 | `pm milestone move NAME --before OTHER\|--after OTHER\|--top\|--bottom` | change its place in the list (Settings > Milestones has Move up and Move down); open milestones stay first |

50 | `pm milestone remove NAME` | delete it; its sprints stay, in no milestone |

60 | `pm milestone reopen NAME` | reopen a closed milestone |

70 | `pm milestone show NAME` | its goal, target, sprints (each with done/total) and progress |

80 | `pm milestone update NAME [--name NEW] [--goal G] [--target DATE\|-]` | rename it or change its goal or target (`-` clears it) |
