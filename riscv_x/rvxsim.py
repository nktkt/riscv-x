"""Console-script wrapper for the RISCV-X simulator.

Delegates to ``simulator/rvxsim.py`` at the repo root via ``runpy``.
See ``riscv_x/rvxas.py`` for the design rationale.
"""

from __future__ import annotations

import os
import runpy
import sys
from typing import Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPT = os.path.normpath(os.path.join(_HERE, "..", "simulator", "rvxsim.py"))


def main(argv: Optional[Sequence[str]] = None) -> int:
    if not os.path.isfile(_SCRIPT):
        sys.stderr.write(
            "rvxsim: cannot locate simulator script at {!r}.\n"
            "The riscv-x package expects an editable install "
            "(pip install -e .) from the repo root so that "
            "../simulator/rvxsim.py is reachable.\n".format(_SCRIPT)
        )
        return 2

    if argv is not None:
        sys.argv = ["rvxsim", *list(argv)]
    else:
        sys.argv = ["rvxsim", *sys.argv[1:]]

    try:
        runpy.run_path(_SCRIPT, run_name="__main__")
    except SystemExit as e:
        code = e.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        sys.stderr.write(str(code) + "\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
