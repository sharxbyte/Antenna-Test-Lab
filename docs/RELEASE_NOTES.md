Third alpha, for testing: QRZ.com callsign lookup.

**New**
- Help > Station settings: your QRZ.com username and password, with **Test the login**. The password is kept in Windows' credential store (Credential Manager), or only until the program closes if you untick that. It goes only to QRZ.com over HTTPS and never into a project file.
- Coverage Map: **Look up** your own callsign under Your station, or another station's under Other stations, to put it at the place QRZ.com holds for it. Only the callsign, grid and place are kept in the project, not the street address.
- A full QRZ record (place and grid) needs a QRZ XML subscription. Without one QRZ sends less, and the program shows QRZ's own message.
- Reports are no longer opened in the browser while the program's own tests and checks run.

**Please try**: if you have a QRZ XML subscription, sign in, look up a few callsigns, and tell us what worked and what QRZ said. This part has been tested only against a stand-in for QRZ's service.

**Still to check**: the exposure duty factors, the hardware-store sizes and the names of the phased arrays were written from memory and are marked so (see ROADMAP.md).

Results are estimates for planning. They do not show that a station is legal or that a mast is safe. Rules are those of the United States. Reports of wrong answers are very welcome.

Windows may warn that the installer is from an unknown publisher: it is not signed.
