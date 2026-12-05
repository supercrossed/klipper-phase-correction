# Plain Python values for klippy's webhooks.
#
# Status and endpoint replies are encoded by klippy's webhooks: mainline
# Klipper uses msgspec when it is installed, which refuses numpy scalars
# ("Encoding objects of type numpy.float64 is unsupported") and shuts the
# printer down; json with a fallback (Kalico) does not.  Values computed
# with numpy end up in the status (round(np.float64) stays np.float64), so
# everything that leaves through webhooks goes through plain().
#
# No numpy import: numpy is optional for the plugin.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

_PLAIN = (str, int, float, bool, type(None))


def plain(x):
    """x with numpy scalars / arrays and tuples turned into plain Python
    values and lists, recursively (dict keys too)."""
    t = type(x)
    if t in _PLAIN:
        return x
    if t is dict:
        return {plain(k): plain(v) for k, v in x.items()}
    if t in (list, tuple):
        return [plain(v) for v in x]
    if t.__module__ == "numpy" and hasattr(x, "tolist"):
        return plain(x.tolist())
    if isinstance(x, bool):
        return bool(x)
    if isinstance(x, int):
        return int(x)
    if isinstance(x, float):
        return float(x)
    if isinstance(x, str):
        return str(x)
    if isinstance(x, dict):
        return {plain(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set, frozenset)):
        return [plain(v) for v in x]
    return x
