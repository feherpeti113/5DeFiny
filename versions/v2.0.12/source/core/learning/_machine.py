"""Import the active machine modules in package and direct-test layouts.

``core.learning`` is used both as ``core.learning`` (application) and as
top-level modules (``unittest discover -s core/learning``). In the second
layout the sibling ``core/machine`` directory is added to ``sys.path`` so the
machine modules are imported exactly the way their own tests import them.
"""
from pathlib import Path
import sys

try:
    from ..machine import path_point_evaluator as ppe
    from ..machine import kinematics
    from ..machine import collision
    from ..machine import meshpoint_limits
    from ..machine import calibration_sweep
except (ImportError, ValueError):
    _MACHINE = Path(__file__).resolve().parents[1] / 'machine'
    if str(_MACHINE) not in sys.path:
        sys.path.insert(0, str(_MACHINE))
    import path_point_evaluator as ppe  # noqa: E402
    import kinematics  # noqa: E402
    import collision  # noqa: E402
    import meshpoint_limits  # noqa: E402
    import calibration_sweep  # noqa: E402

__all__ = ['ppe', 'kinematics', 'collision', 'meshpoint_limits', 'calibration_sweep']
