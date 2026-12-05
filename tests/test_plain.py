"""plain(): no numpy values towards klippy's webhooks.  Mainline Klipper
encodes with msgspec when installed, which refuses numpy scalars
("Encoding objects of type numpy.float64 is unsupported") and shuts the
printer down.

    python -m unittest discover tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

try:
    import numpy as np
except ImportError:
    np = None

plain = load("plain").plain


def strict(x, path="status"):
    """Only exact builtin types, like msgspec without an enc_hook."""
    t = type(x)
    if t is dict:
        for k, v in x.items():
            strict(k, path + ".key")
            strict(v, "%s.%s" % (path, k))
    elif t is list:
        for i, v in enumerate(x):
            strict(v, "%s[%d]" % (path, i))
    elif t not in (str, int, float, bool, type(None)):
        raise TypeError("%s: %s" % (path, t))


@unittest.skipIf(np is None, "numpy needed")
class Plain(unittest.TestCase):
    def test_numpy_values(self):
        status = {
            "progress": {"speed": np.float64(20.0), "eta": round(
                np.float64(12.345), 1), "index": np.int64(3)},
            "recent": [{"h": {"1": [round(np.float64(1.25), 3),
                                    np.float32(0.05), np.bool_(True)]}}],
            "live": {"spectrum": np.arange(3.0), "dirs": (1, -1)},
            np.int64(4): "numpy key",
            "plain": [1, 2.5, "x", None, False],
        }
        with self.assertRaises(TypeError):
            strict(status)
        out = plain(status)
        strict(out)
        self.assertEqual(out["progress"], {"speed": 20.0, "eta": 12.3,
                                           "index": 3})
        self.assertEqual(out["recent"][0]["h"]["1"][2], True)
        self.assertIs(type(out["recent"][0]["h"]["1"][2]), bool)
        self.assertEqual(out["live"], {"spectrum": [0.0, 1.0, 2.0],
                                       "dirs": [1, -1]})
        self.assertEqual(out[4], "numpy key")
        self.assertEqual(out["plain"], [1, 2.5, "x", None, False])

    def test_plain_passthrough(self):
        x = {"a": [1, {"b": 2.0}], "c": "s"}
        self.assertEqual(plain(x), x)


if __name__ == "__main__":
    unittest.main()
