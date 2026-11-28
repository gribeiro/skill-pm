- Roadmap product owner run: `pm roadmap propose [MESSAGE]` and the board's
  `POST /api/roadmap/<project>/run` start an AI product owner that reads
  your vision and the project and proposes a goal per future sprint (each
  marked as from your vision or as its own suggestion), or asks you
  questions, in the roadmap dialogue. Your next message resumes it; a
  message sent while it works queues its next turn. It writes only with
  `pm roadmap say|ask|item add|item update` and never approves, plans or
  files sprints and tasks. One run at a time; a failed run shows its
  error (`run` in `GET /api/roadmap/<project>`) and can be retried. Uses
  the request assistant's settings (no cost cap by default).
  Contract: docs/roadmap.md, section 13.
