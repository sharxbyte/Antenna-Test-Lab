# User interface: unfinished parts

Only controls and views that do not exist yet. Each belongs to an unfinished feature in [ROADMAP.md](ROADMAP.md). When one is built, remove it from here.

## Rules for new controls

1. **One home per feature.** A setting can be changed in one place only. Other tabs may show its value.
2. **Tools that cannot be used together are not shown together.**
3. **Only what applies is shown.** Rotator settings appear only when the antenna can turn.
4. **Nothing is guessed silently.** Missing data, assumptions and approximate methods are labelled where they are used.
5. **No placeholders.** A control appears only once it works.
6. **Colour is never the only clue.** Every state also has a pattern or a word.
7. **Panels grow before they scroll.** A panel limited in size grows into empty space instead of scrolling or being cut off; a panel with nothing in it takes no room. Dividers can be dragged wherever possible, and remember their place.
8. **Units are the user's choice.** Feet or metres, mph or m/s, W or dBm, set once for the whole program.

## To add

| Tab | Control |
|---|---|
| Antenna design | Several antennas in one plot of gain against frequency; band edges on every plot; a measured .s1p on the Smith chart |
| CAD | Trim, offset, sketch fillet and mirror; stepped tubes and feed points |
| Antenna Lab | Drag, turn and resize a wall in the picture; a scale for each field; signal at a probe with and without the walls |
| Coverage Map | Coverage of every station at once; a rotator control that updates the coverage; building outlines drawn as areas |
| Wind Load | Guys; sweep of the wind all the way round |
| Station | Ratings on each part; supplier results in the list |
| Band conditions | A path between two places; month and year |
