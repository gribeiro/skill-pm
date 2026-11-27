section: Fixed
- Insights: long times read in days from 48 hours on ("9d", "2d 12h"), not "216h", on the axes, in the findings and in the tables (`static/insights-geom.js` `durShort()`; it has no Python twin, and the Inbox and Activity feed durations already said days).
