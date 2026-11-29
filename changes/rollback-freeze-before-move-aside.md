- `pm home migrate --rollback` freezes the new database in the same
  transaction as its "nothing new" check, before it moves the files aside:
  a `pm` that opened that database before the rollback and was waiting to
  write now gets a refusal instead of writing into the copy set aside and
  reporting success. A rollback stopped after that is finished by running
  it again; `pm home migrate` says so instead of copying forward.
- While a home migration is unfinished, every command gives the migration's
  refusal before its own usage error or argument checks (`pm insights
  answer` with no arguments stopped at the usage error).
