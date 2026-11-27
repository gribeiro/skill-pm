section: Fixed
- Board on a phone: the page no longer scrolls into an empty band under the shown lane's last card. The five lanes sit side by side in the board's scroller, so the board was as tall as the tallest lane even while a shorter one showed; now only the lane in view sets the height (`phone.js` names it in `#board[data-phone-lane]`, `css/510-qa-fixes-s10-b.css`).
