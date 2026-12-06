# Folder source protocol

## Input

The top-level .md and .txt files in {{PATH}} (device {{DEVICE}}, inode {{INODE}}).

## How it is reached

Open read-only, using descriptor-relative opens from /. Skip hidden files,
subfolders and linked files. Do not cross mount points.

## One item

```json
{"fields":{"name":"string","mtime":"string","text":"string"},
 "order":["mtime","name"],
 "sample":[{"name":"Stand-up.md","mtime":"2026-12-02T14:00:00.000000Z",
            "text":"A synthetic note.\r\n"}]}
```

## Records

Use the filename for from, the name without its extension for title, its
mtime for at, and its contents for text. Normalize title and text to NFC
and line endings to LF. Clip UTF-8 at field limits. Skip and count invalid
UTF-8 and text containing controls other than LF and TAB after normalization.

```json
{"map":{"from":["name"],"title":["name"],"at":["mtime"],"text":["text"]},
 "left_out":[],
 "sample":[{"from":"Stand-up.md","title":"Stand-up","at":"2026-12-02T14:00:00Z",
            "text":"A synthetic note.\n"}]}
```

## Selection

Only mtime in [since, until). Choose newest first, then filename.
Fetch returns at most 200 items, with a total JSON cap of 256 KiB.
Map produces at most max_records.

## Never

Write, rename or delete files or open files in another folder.

## Secrets

```json
[]
```

## Failures

```json
{"folder_missing":"The folder is missing or could not be read.",
 "folder_moved":"The selected folder or a file changed while it was being read."}
```
