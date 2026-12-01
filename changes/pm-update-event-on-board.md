section: Fixed
- Activity: an update of SkillPM (`pm update`, by hand or automatic) now shows in
  every project's feed as it happens, not only after a reload; the feed kept only
  the open project's events and dropped the update, which is logged under no
  project (`static/feed.js`).
