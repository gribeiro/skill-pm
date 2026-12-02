section: Fixed
- Board, phone: the floating Ask the PM button no longer covers the PM's advice card ("2 of 3 worker slots free...")
  or any other banner between the lane tabs and the lanes. It steps aside while any of them reaches into its band, as it
  already did for the Needs you strip (`static/fab-room.js`; docs/design/direction.md, Phone).
- Board, phone: in the open Filters panel the Label filter matches the Project, Squad and Sprint pickers: its name over
  it, the whole row wide, 44 px tall on touch, and the same chevron. It is still a native select
  (`css/885-phone-label-picker.css`).
