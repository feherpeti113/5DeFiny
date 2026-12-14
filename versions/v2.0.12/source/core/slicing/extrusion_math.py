"""TASK-MATH-06 – common, versioned extrusion cross-section kernel.

Units: lengths mm, areas mm², volumes mm³, filament E in mm of filament.

Cross-section models of one deposited strand (technological material model):

    RECTANGULAR_V1          A = w · h
    ROUNDED_RECTANGULAR_V1  A = h · (w − h) + π · h² / 4     (0 < h ≤ w, see
                            ``z_rounding_allowance``)
                            (a w × h rectangle whose two sides are replaced by
                            half-discs of diameter h: a stadium; h = w is a disc)

    A_filament = π · d² / 4,   V = A · L,   ΔE = V / A_filament.

There is no flow or extrusion multiplier anywhere in the planar generators; none is
introduced here.

Scope: this is the material quantity of the planar slicer and the STL raster
generator. It is NOT the collision envelope of deposited material
(``core.machine.collision``, ``deposition_geometry``) and NOT the PATH-BRIDGE bead
model (``deposition_process.RECTANGULAR_BEAD_V1``); those are separate objects and are
not changed. The rounded model is an idealised technological model; neither the
real strand shape nor the overlap between strands is physically qualified, and a sum
of strand volumes is not the volume of the union of the deposited material.

Historical reproducibility: RECTANGULAR_V1 evaluates ΔE = ((L · w) · h) / A_filament
with A_filament = π · (d/2)², the exact floating-point order of the code before
TASK-MATH-06, so previously generated E values are reproduced bit for bit.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from numbers import Real

KERNEL_VERSION = 'FIVEAXIS_EXTRUSION_KERNEL_V1'
RECTANGULAR_V1 = 'RECTANGULAR_V1'
ROUNDED_RECTANGULAR_V1 = 'ROUNDED_RECTANGULAR_V1'
MODELS = (RECTANGULAR_V1, ROUNDED_RECTANGULAR_V1)
# Default of the planar generators: unchanged meaning of every existing call/record.
DEFAULT_MODEL = RECTANGULAR_V1
UNITS = {'length': 'mm', 'area': 'mm2', 'volume': 'mm3', 'extrusion': 'mm_filament'}
# Rounding allowance of the rounded-model domain test h ≤ w. Actual layer
# thicknesses are differences of z coordinates (e.g. 0.40000000000000036 for a
# nominal 0.4 mm layer near z = 100 mm), so a caller states the rounding of its own
# h as ``height_allowance_mm`` (``z_rounding_allowance``); h ≤ w + allowance passes
# with h itself unchanged, anything beyond is rejected. The default allowance is 0.
Z_ROUNDING_ULPS = 4


def z_rounding_allowance(*z_values):
    """4·ulp(max |z|): the rounding of a thickness computed from these z values."""
    return Z_ROUNDING_ULPS * math.ulp(max((abs(float(z)) for z in z_values), default=0.0))


class ExtrusionModelError(ValueError):
    """Inputs outside the domain of the selected cross-section model."""

    def __init__(self, code, model, **values):
        self.code = code
        self.model = model
        self.diagnostics = {'code': code, 'model': model, **values}
        detail = ', '.join(f'{k}={v!r}' for k, v in values.items())
        super().__init__(f'Extrúziós modell {model}: {code} ({detail})')


def _finite(value):
    return (isinstance(value, Real) and not isinstance(value, bool)
            and math.isfinite(value))


def filament_area_mm2(diameter_mm):
    """π · d² / 4, evaluated as π · (d/2)² (the historical floating-point order)."""
    if not _finite(diameter_mm) or diameter_mm <= 0.0:
        raise ExtrusionModelError('INVALID_FILAMENT_DIAMETER', None, filament_diameter_mm=diameter_mm)
    return math.pi * (diameter_mm / 2.0) ** 2


def bead_area_mm2(model, width_mm, height_mm, height_allowance_mm=0.0):
    """Cross-section area of one strand; no clamping, no silent model change."""
    if model not in MODELS:
        raise ExtrusionModelError('UNKNOWN_CROSS_SECTION_MODEL', model)
    if not _finite(width_mm) or width_mm <= 0.0:
        raise ExtrusionModelError('INVALID_WIDTH', model, width_mm=width_mm)
    if not _finite(height_mm) or height_mm <= 0.0:
        raise ExtrusionModelError('INVALID_HEIGHT', model, height_mm=height_mm)
    if model == RECTANGULAR_V1:
        return width_mm * height_mm
    if (not _finite(height_allowance_mm) or height_allowance_mm < 0.0
            or height_allowance_mm > 1e-9 * width_mm):
        raise ExtrusionModelError('INVALID_HEIGHT_ALLOWANCE', model,
                                  height_allowance_mm=height_allowance_mm)
    if height_mm > width_mm + height_allowance_mm:
        raise ExtrusionModelError('ROUNDED_HEIGHT_EXCEEDS_WIDTH', model,
                                  width_mm=width_mm, height_mm=height_mm,
                                  height_allowance_mm=height_allowance_mm)
    # h is used unchanged (no clamping); within the rounding allowance h(w − h) is a
    # negative term of the order ulp(w)·h, i.e. the area of the h = w disc.
    return height_mm * (width_mm - height_mm) + math.pi * height_mm * height_mm / 4.0


@dataclass(frozen=True)
class CrossSection:
    """Validated, precomputed strand and filament areas for fixed (model, w, h, d)."""

    model: str
    width_mm: float
    height_mm: float
    filament_diameter_mm: float
    bead_area_mm2: float
    filament_area_mm2: float

    @classmethod
    def make(cls, model, width_mm, height_mm, filament_diameter_mm, height_allowance_mm=0.0):
        bead = bead_area_mm2(model, width_mm, height_mm, height_allowance_mm)
        filament = filament_area_mm2(filament_diameter_mm)
        return cls(model, float(width_mm), float(height_mm), float(filament_diameter_mm),
                   bead, filament)

    def _length(self, length_mm):
        if not _finite(length_mm) or length_mm < 0.0:
            raise ExtrusionModelError('INVALID_PATH_LENGTH', self.model, length_mm=length_mm)
        return length_mm

    def volume_mm3(self, length_mm):
        """V = A · L (mm³); 0 for L = 0."""
        return self.bead_area_mm2 * self._length(length_mm)

    def filament_mm(self, length_mm):
        """ΔE = V / A_filament (mm of filament); 0 for L = 0."""
        length = self._length(length_mm)
        if self.model == RECTANGULAR_V1:          # historical evaluation order
            return length * self.width_mm * self.height_mm / self.filament_area_mm2
        return self.bead_area_mm2 * length / self.filament_area_mm2

    def to_json(self):
        return {'kernel': KERNEL_VERSION, 'cross_section_model': self.model,
                'width_mm': self.width_mm, 'height_mm': self.height_mm,
                'filament_diameter_mm': self.filament_diameter_mm,
                'bead_area_mm2': self.bead_area_mm2,
                'filament_area_mm2': self.filament_area_mm2, 'units': dict(UNITS),
                'physical_status': 'IDEALISED_NOT_QUALIFIED'}


class CrossSectionCache:
    """Per-run cache: one CrossSection per distinct (model, w, h, d); counts calls."""

    def __init__(self, model, width_mm, filament_diameter_mm, height_allowance_mm=0.0):
        if model not in MODELS:
            raise ExtrusionModelError('UNKNOWN_CROSS_SECTION_MODEL', model)
        self.height_allowance_mm = height_allowance_mm
        self.model = model
        self.width_mm = width_mm
        self.filament_diameter_mm = filament_diameter_mm
        self._sections = {}
        self.area_evaluations = 0
        self.filament_calls = 0

    def section(self, height_mm):
        section = self._sections.get(height_mm)
        if section is None:
            section = CrossSection.make(self.model, self.width_mm, height_mm,
                                        self.filament_diameter_mm, self.height_allowance_mm)
            self._sections[height_mm] = section
            self.area_evaluations += 1
        return section

    def filament_mm(self, height_mm, length_mm):
        self.filament_calls += 1
        return self.section(height_mm).filament_mm(length_mm)

    def stats(self):
        return {'kernel': KERNEL_VERSION, 'cross_section_model': self.model,
                'height_allowance_mm': self.height_allowance_mm,
                'distinct_cross_sections': len(self._sections),
                'area_evaluations': self.area_evaluations,
                'filament_calls': self.filament_calls}
