- `pm squad say NAME TEXT --no-wake` leaves a note in a squad's thread
  without waking its lead; the lead reads it when it is next resumed.
- A squad lead stopped on purpose (`pm squad stop` or Stop on the board)
  is no longer woken by a message in its thread, from you, the PM or a
  device on your network: the message is stored, the command says "the
  lead was stopped on purpose and stays stopped until it is resumed", and
  the thread on the board shows "Stored. The lead was stopped by you and
  stays stopped. Resume it to have it read this." under your message. A
  lead that ended by itself is still woken by a message.
