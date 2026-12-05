# Loads phase_correction modules for the unit tests without klippy: the
# package __init__ (which needs klippy) is replaced by an empty package, so
# only the named modules and what they import from it run.
#
#   sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
#   from _pc import load
#   profiles, models = load("profiles", "models")
import importlib.util
import os
import sys
import types

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                    "phase_correction")


def _package():
    pkg = sys.modules.get("phase_correction")
    if pkg is None:
        pkg = types.ModuleType("phase_correction")
        pkg.__path__ = [ROOT]    # modules a loaded one imports load too
        sys.modules["phase_correction"] = pkg
    return pkg


def load(*names):
    """Modules in this order (dependencies first); one module or a list.
    Loaded once per process: tests share the instances."""
    pkg = _package()
    out = []
    for name in names:
        full = "phase_correction." + name
        mod = sys.modules.get(full)
        if mod is None:
            spec = importlib.util.spec_from_file_location(
                full, os.path.join(ROOT, name + ".py"))
            mod = importlib.util.module_from_spec(spec)
            sys.modules[full] = mod
            spec.loader.exec_module(mod)
            setattr(pkg, name, mod)
        out.append(mod)
    return out[0] if len(out) == 1 else out
