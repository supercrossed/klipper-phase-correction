# KlipperScreen

The plugin has no KlipperScreen panel of its own; two things make it usable
from a touch screen:

* a **menu** (More → Phase correction) with the measurements and the
  correction switch, and
* the **result pop-up** after a calibration or verification, which
  KlipperScreen shows like Mainsail and Fluidd do.

Charts and reports stay in the [web panel](web_panel.md) (a phone works).

## Menu

Add one line to `~/printer_data/config/KlipperScreen.conf` (create the file
if it does not exist) and restart KlipperScreen:

```ini
[include /home/pi/klipper-phase-correction/klipperscreen/phase_correction.conf]
```

Use your own path to the plugin checkout. An absolute path to the file in
the checkout keeps the menu up to date with the plugin. The menu appears only
on printers with a `[phase_correction]` section.

| Item | Does |
|---|---|
| First calibration guide | `PHASE_CORRECTION_GUIDE`: five pop-ups (what the correction does, what the calibration will do, readiness, how to read the result); Home and Calibrate in it ask once more |
| Home all | `G28` (the measurements need homed axes) |
| Verify (on vs off) | `PHASE_CORRECTION_VERIFY`, after a confirmation |
| Calibrate | `PHASE_CORRECTION_CALIBRATE`, after a confirmation |
| Stop measurement | the same as the web panel's stop button (works while a measurement holds the G-code queue) |
| Console | KlipperScreen's console: progress and the full result |
| Status | `PHASE_CORRECTION_STATUS` into the console |
| Correction on / off | `PHASE_CORRECTION_ENABLE` / `PHASE_CORRECTION_DISABLE` |

While a measurement runs, its button shows as busy; the progress lines are
in the console.

## Result pop-up

At the end of a calibration or verification the plugin sends Klipper's
`action:prompt` dialog: the result per motor (estimated or measured change
of the motor vibration), warnings, the report name and a button for the next
step (*Verify* after a calibration, *Disable correction* after a
verification). Mainsail, Fluidd and KlipperScreen show it; other front ends
ignore it. `end_prompt: False` in `[phase_correction]` turns it off
(console messages only).

KlipperScreen (checked up to its December 2026 version) shows only the
last text line of such a dialog and no title. The plugin therefore sends
each dialog's text as one block: in the result pop-up the results of all
motors (or the error) come last, after the report name; each step of the
first calibration guide is one paragraph. Mainsail and Fluidd show the
same text.

### The pop-up does not close

If neither *Close* nor the × closes a pop-up (the plugin's or any other)
and KlipperScreen's log shows `prompt_end` without a following
`Removing Dialog`, restart KlipperScreen (Mainsail: Power menu → Service
Control → KlipperScreen → Restart).

The cause is in KlipperScreen, not in the plugin. An update through
Moonraker's update manager that restarts Klipper (a plugin update does)
can close KlipperScreen's *Updating* dialog before its *Finish* button is
pressed. KlipperScreen then stays in its "updating" state, and in that
state it does not remove any dialog. After an update shown on
KlipperScreen, press *Finish*, or restart KlipperScreen if the dialog
has already gone.
