"""Console-script wrapper for the RISCV-X runner.

Delegates to ``scripts/rvx-run`` (a bash script maintained separately)
via ``subprocess.run``. The script's own exit code is propagated.

The existence check is deferred to invocation time so this module can
be imported safely even if ``scripts/rvx-run`` has not been written
yet (a parallel agent owns that file).
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPT = os.path.normpath(os.path.join(_HERE, "..", "scripts", "rvx-run"))


def main(argv: Optional[Sequence[str]] = None) -> int:
    if not os.path.isfile(_SCRIPT):
        sys.stderr.write(
            "rvx-run: cannot locate runner script at {!r}.\n"
            "The riscv-x package expects an editable install "
            "(pip install -e .) from the repo root so that "
            "../scripts/rvx-run is reachable.\n".format(_SCRIPT)
        )
        return 2

    # Make sure the script is executable when possible; fall back to
    # invoking it via ``bash`` if the executable bit is not set.
    if os.access(_SCRIPT, os.X_OK):
        cmd = [_SCRIPT]
    else:
        cmd = ["bash", _SCRIPT]

    if argv is None:
        argv = sys.argv[1:]
    cmd.extend(list(argv))

    try:
        result = subprocess.run(cmd)
    except FileNotFoundError as e:
        sys.stderr.write(f"rvx-run: failed to execute {cmd[0]!r}: {e}\n")
        return 127
    except KeyboardInterrupt:
        return 130
    return int(result.returncode)


if __name__ == "__main__":
    sys.exit(main())
