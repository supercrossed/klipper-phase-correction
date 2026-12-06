# End-of-run dialog through Klipper's action:prompt protocol, which
# Mainsail, Fluidd and KlipperScreen show as a pop-up with buttons
# (end_prompt: False in [phase_correction] turns it off).  No numpy here.

TITLES = {"calibration": "Phase correction calibration",
          "verification": "Phase correction verification"}
COMMAND = "PHASE_CORRECTION_PROMPT"


def _clean(text):
    # one line per prompt_text; '|' separates button fields
    return " ".join(str(text).replace("|", "/").split())[:200]


def messages(run, lines, enabled):
    """The action:prompt lines (without the '// ' prefix) for a finished
    measurement, or [] for modes without a dialog.

    run: the last_run dict (mode, ok, error, stopped, report, warnings);
    lines: short result lines from the measurement; enabled: whether the
    correction is on now."""
    title = TITLES.get(run.get("mode"))
    if title is None:
        return []
    done = run.get("ok") and not run.get("stopped")
    if run.get("stopped"):
        title += " stopped"
    elif not run.get("ok"):
        title += " failed"
    else:
        title += " finished"
    text = []
    if not run.get("ok") and run.get("error"):
        text.append(str(run["error"]).strip().splitlines()[0])
    text += lines
    if done and not lines:
        text.append("Done - the details are in the console.")
    if run.get("warnings"):
        n = len(run["warnings"])
        text.append("%d warning%s - see the console." % (n, "" if n == 1
                                                         else "s"))
    if run.get("report"):
        text.append("Report: %s" % run["report"])
    out = ["action:prompt_begin " + _clean(title)]
    out += ["action:prompt_text " + _clean(t) for t in text if t]
    if done and enabled:
        if run["mode"] == "calibration":
            out.append("action:prompt_button Verify: measure on vs off"
                       "|%s ACTION=verify|primary" % COMMAND)
        else:
            out.append("action:prompt_button Disable correction"
                       "|%s ACTION=disable|warning" % COMMAND)
    out.append("action:prompt_footer_button Close|%s|secondary" % COMMAND)
    out.append("action:prompt_show")
    return out
