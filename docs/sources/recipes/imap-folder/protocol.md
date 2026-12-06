# Protocol: imap-folder

## Input

The mail folder `Standup` of the account `ana@example.com` on the IMAP server
`imap.example.com`, port 993 (all three made up; the writer puts the user's
own). Only messages in that one folder, and only their first plain-text part.

## How it is reached

IMAP over TLS on port 993, with the system's trusted certificates and the host
name checked. The ingest sends only these commands: LOGIN with the account and
the app password, EXAMINE "Standup" (which opens the folder read-only, and the
server must answer READ-ONLY), UID SEARCH SINCE and BEFORE with a day of
padding either side of the window, UID FETCH of UID, INTERNALDATE and
RFC822.SIZE, then UID FETCH of BODY.PEEK[] for each message of at most 64 KiB
in the window (PEEK leaves the message unread), and LOGOUT.

## One item

One message. `validity` is the folder's UIDVALIDITY and `uid` the message's
UID: together they name it for good. `date` is its INTERNALDATE (when the
server received it) in UTC. `subject` is its decoded Subject header, `sender`
its decoded From header, `body` its first text/plain part that is not an
attachment, decoded from its charset and clipped to 8 KiB. A message larger
than 64 KiB or without such a part is skipped.

```json
{"fields":{"validity":"integer","uid":"integer","date":"string","subject":"string",
           "sender":"string","body":"string"},
 "order":["date","uid"],
 "sample":[
  {"validity":7,"uid":4510,"date":"2026-12-01T09:20:00Z","subject":"Re:  Plan for the week",
   "sender":"Bo <bo@example.com>","body":"Bo drafts the plan.\r\n\r\n> earlier text\r\n"},
  {"validity":7,"uid":4512,"date":"2026-12-02T14:00:00Z","subject":"Stand-up 2026-12-02",
   "sender":"Cy <cy@example.com>","body":"Done: export.\r\nNext: Ana ships Friday.\r\n"}]}
```

## Records

`from` is the validity, `/` and the uid (`7/4512`). `title` is the subject on
one line with runs of spaces made one, in NFC. `at` is the date. `text` is the
body with CRLF as LF, in NFC, trailing spaces cut from each line, blank lines
at the start and end removed, control characters other than LF and TAB
removed, clipped to 4096 bytes. Quoted lines stay: the notes may quote what
was agreed. The sender is left out: a name stays only where the message's own
text wrote it.

```json
{"map":{"from":["validity","uid"],"title":["subject"],"at":["date"],"text":["body"]},
 "left_out":["sender"],
 "sample":[
  {"from":"7/4512","title":"Stand-up 2026-12-02","at":"2026-12-02T14:00:00Z",
   "text":"Done: export.\nNext: Ana ships Friday."},
  {"from":"7/4510","title":"Re: Plan for the week","at":"2026-12-01T09:20:00Z",
   "text":"Bo drafts the plan.\n\n> earlier text"}]}
```

## Selection

Messages whose INTERNALDATE is in [since, until). Fetch keeps the newest
`max_items` and prints them oldest first, by date then uid; map prints
records newest first, then by `from`, at most `max_records`.

## Never

Never sends SELECT, STORE, COPY, MOVE, EXPUNGE, APPEND or any command not
listed above, so no flag, folder or message changes. Never opens another
folder or account, never sends mail, never downloads attachments or messages
over 64 KiB. Writes no file.

## Secrets

```json
["password"]
```

## Failures

```json
{"server_unreachable":"The mail server could not be reached.",
 "tls_failed":"The mail server's certificate could not be checked.",
 "login_refused":"The server refused the account or app password.",
 "folder_missing":"The folder Standup does not exist or cannot be opened read-only.",
 "too_many_messages":"More than 1000 messages fall in the window.",
 "server_error":"The server gave an answer this ingest does not understand."}
```
