"""RISCV-X (v2) CLI wrappers.

Thin wrappers that expose the existing ``assembler/rvxas.py``,
``simulator/rvxsim.py``, and ``scripts/rvx-run`` implementations as
installable console-script entry points.

The wrappers do not duplicate logic - they dynamically locate the
real scripts next to the repo root (editable install layout) and
invoke them via ``runpy`` or ``subprocess``.
"""

__version__ = "0.2.0"
__all__ = ["__version__"]
