- Roadmap: after you move a planned goal, the Planned group says whether the
  PM has seen the new run order: "The PM hasn't seen the new order yet (since
  21:31)", with how long it has waited, when the PM last checked and whether a
  PM session is running, then "The PM saw the new order at 21:40: <its
  note>" once the PM runs `pm roadmap ack --order`, without a reload; a later
  move makes it wait again. The Activity feed says "The PM saw the roadmap's
  new order" for that acknowledgement (`static/roadmap-pm-order.js`).
- `pm sprint start` refuses a sprint that is not next in the run order only
  when a roadmap goal's order is at stake (the sprint, or one that runs
  before it, was planned from a goal). Sprints no goal was planned into,
  such as every sprint of a project with no roadmap, start in any order
  without `--out-of-order`, as before the run order rule.
