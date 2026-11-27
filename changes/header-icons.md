- Board header: Inbox, Triage and Requests get their own icons (a tray with
  an arrow in, a check and a cross beside two lines, a speech bubble with
  dots), drawn as one family in `static/header-icons.js`, so they can be told
  apart at every width; Requests gets a "Requests to the PM" tooltip.
- Board dialogs and inline confirms put the primary button last: Cancel comes
  before Create task in the New task dialog, "Write the task myself" before
  Send and Undo before Retry in the Ask box, and Cancel before the confirming
  button in the Triage forms, Saved views (Save, Delete), the bulk-edit
  confirm, comment editing and deleting a sprint update.
