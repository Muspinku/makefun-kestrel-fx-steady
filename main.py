"""kestrel-fx-steady — entrypoint for the Predicted Forex Week 01 bot.

Strategy sketch (the real engine lives in ``python/main.py`` next to this
file; this module only loads it and hands over control):

* Trend filter: a fast 20-period EMA is compared against a slower
  72-period EMA on each major pair, so trades only lean with the
  prevailing direction instead of fighting it.
* Momentum check: the 24-hour rate of change must agree with that trend
  before a pair can score at all. Both signals feed one combined score.
* Selection: at most the three strongest-scoring majors are held at any
  time, and only when their score clears a 1.0 threshold — weak or
  ambiguous setups are simply skipped and the cash stays idle.
* Sizing: total gross exposure is capped at 65% of account equity, so a
  single bad session cannot put the whole balance at risk.
* Cadence: the book is rebalanced every 4 hours. A 3.5% deadband means
  positions are left untouched when the target weight barely moved,
  which keeps turnover (and spread costs) low.
* Risk guards: a drawdown guard trims exposure when equity slips, open
  positions are cut roughly in half heading into the weekend gap, and
  everything is flattened 45 minutes before the competition closes so
  no trade is left dangling at settlement.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_ENGINE_RELATIVE_PATH = Path("python") / "main.py"
_ENGINE_MODULE_NAME = "kestrel_fx_engine"


def _engine_path() -> Path:
    """Return the absolute path of the engine module beside this file."""
    return Path(__file__).resolve().parent / _ENGINE_RELATIVE_PATH


def _load_engine() -> ModuleType:
    """Load ``python/main.py`` as a module without touching sys.path.

    Raises:
        FileNotFoundError: if the engine file is missing, with the exact
            path that was expected so the problem is obvious at a glance.
        ImportError: if the module spec cannot be created or executed.
    """
    path = _engine_path()
    if not path.is_file():
        raise FileNotFoundError(
            f"kestrel-fx-steady: engine module not found at {path} "
            f"(expected {_ENGINE_RELATIVE_PATH} beside this entrypoint)"
        )
    spec = importlib.util.spec_from_file_location(_ENGINE_MODULE_NAME, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"kestrel-fx-steady: cannot build import spec for {path}")
    module = importlib.util.module_from_spec(spec)
    # Register before executing so the engine can resolve its own name
    # (e.g. for dataclasses or pickling) while it initialises.
    sys.modules[_ENGINE_MODULE_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(_ENGINE_MODULE_NAME, None)
        raise
    return module


def main() -> None:
    """Entry point: load the engine and run its ``main()``."""
    engine = _load_engine()
    engine_main = getattr(engine, "main", None)
    if not callable(engine_main):
        raise AttributeError(
            f"kestrel-fx-steady: {_engine_path()} does not define a callable main()"
        )
    engine_main()


if __name__ == "__main__":
    main()
