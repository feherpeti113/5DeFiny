"""EVOLVE-01: generational learning database (data collection only).

No machine learning, no genetic optimization and no self-modifying loop is
implemented here: this package only collects, normalizes, versions and
prepares test results for later generations.
"""
from .database import LearningDatabase, SampleWriter, SCHEMA_VERSION
from .records import SampleRecord, SAFE, COLLISION, UNREACHABLE, UNKNOWN, STATUSES
from .adapters import (RunContext, LearningBridge, model_identity, register_evaluator_config,
                       run_cube_test, run_sphere_test, run_stl_path_test,
                       run_mechanical_limit_test, mechanical_limit_requests,
                       record_meshpoint_grid)
from .importers import (import_runtime_log, import_points_csv, import_bridge_jsonl,
                        import_meshpoint_jsonl)
from .preparation import (mark_duplicates, duplicate_report, revalidate_numeric,
                          assign_splits, leakage_report, export_samples, get_sample)

from .audit import backup, inventory, safe_blockers
from .eligibility import (evaluate_eligibility, eligibility_summary, eligible_leakage,
                          readiness)
from .records import (PHYSICALLY_VALIDATED, SIMULATION_VERIFIED, UNVERIFIED, PHYSICAL_SAFE,
                      SIMULATION_SAFE)

__all__ = [name for name in dir() if not name.startswith('_')]
