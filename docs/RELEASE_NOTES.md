Fourth alpha, for testing: editing element lengths, placing elements on the boom, and a clearer direction arrow.

**Fixed**
- Some element lengths made the solver refuse the antenna ("the solver cannot take these wires..."), though the wires were fine. Stepped tubes are now stood in for by a plain tube that holds at every length; the 10 m Yagi still gives the article's 53 ohm.
- **Edit every wire** no longer changes the results of the end-fed half wave, J-pole, loop and helix: the wire table has a **Pieces** column that keeps the template's number of solver pieces.

**Changed**
- Size boxes: a bare number takes the unit the box showed ("220" in a box of "205 in" is 220 in). Units may be spelled out (inches, feet, metres...), and feet with inches work (8' 9"). A refused value turns the box red and the status bar says why.
- The two-driver Yagi's Sizes are whole element lengths, end to end. Projects saved before are converted when opened.
- After **Edit every wire**, the Sizes stay: the wire table's cells are written from them (such as -len1 / 2), so changing a size still moves the wires.
- The direction arrow is a small purple arrow, labelled "Strongest direction", set apart above and past the front of the antenna.

**New**
- Elements on a boom (Yagis and the like) can be turned, tipped, slid along the boom, or split into two halves with their own lengths and angles. The first time an angle is changed the program asks whether both halves should move alike or the whole wire should turn.

**Please try**: lengthen and shorten elements in Sizes and in the wire table, and tell us if the picture or the results do not follow.

**Still to check**: the exposure duty factors, the hardware-store sizes and the names of the phased arrays were written from memory and are marked so (see ROADMAP.md).

Results are estimates for planning. They do not show that a station is legal or that a mast is safe. Rules are those of the United States. Reports of wrong answers are very welcome.

Windows may warn that the installer is from an unknown publisher: it is not signed.
