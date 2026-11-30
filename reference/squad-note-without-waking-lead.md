## squad-commands.commands

100.5 | `pm squad say NAME TEXT --no-wake` | store the message without waking a stopped lead: it reads it at its next resume. A lead stopped on purpose (`pm squad stop`, the board's Stop) is never woken by a message: it is stored until `pm squad resume NAME` ([docs/squad-messages.md](docs/squad-messages.md), 12.9) |
