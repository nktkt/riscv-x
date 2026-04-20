"""Console-script wrapper for the RISCV-X assembler.

Delegates to ``assembler/rvxas.py`` at the repo root via ``runpy`` so
the existing script stays the single source of truth. Designed for the
editable install workflow (``pip install -e .``), where this package
lives at ``<repo>/riscv_x/`` and the real script lives at
``<repo>/assembler/rvxas.py``.
"""

from __future__ import annotations

import os
import runpy
import sys
from typing import Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPT = os.path.normpath(os.path.join(_HERE, "..", "assembler", "rvxas.py"))


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Invoke the real ``assembler/rvxas.py`` with the given argv.

    If ``argv`` is ``None``, the current ``sys.argv`` is used (the normal
    console-script case). Otherwise ``sys.argv`` is rewritten before
    handing control to the script.
    """
    if not os.path.isfile(_SCRIPT):
        sys.stderr.write(
            "rvxas: cannot locate assembler script at {!r}.\n"
            "The riscv-x package expects an editable install "
            "(pip install -e .) from the repo root so that "
            "../assembler/rvxas.py is reachable.\n".format(_SCRIPT)
        )
        return 2

    if argv is not None:
        sys.argv = ["rvxas", *list(argv)]
    else:
        sys.argv = ["rvxas", *sys.argv[1:]]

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
