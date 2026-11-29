- Squads page: a plugin's board panel (added by `board.onRender`) no longer
  shows above the Squads list after the board's refetch, pushing the page
  head down. /squads now hides every child of the page but the Squads list,
  as the other pages do, instead of a list of the board's parts
  (`static/css/530-squads-header.css`); a test checks every page's rule has
  that shape and, in Chrome, that only the page's own section shows after
  the slow poll on each page.
