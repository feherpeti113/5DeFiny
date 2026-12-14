"""Cached 3D viewport for the v2.0.12 mechanical simulator."""
import numpy as np
from PySide6.QtWidgets import QSizePolicy
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from mpl_toolkits.mplot3d.art3d import Line3DCollection, Poly3DCollection
from core.machine import MachineSimulator
from core.ui.render_geometry import (UNKNOWN, aabb_line_segments, fixed_z_axis_segments,
                                     head_part_triangles, machine_kinematic_primitives,
                                     machine_part_triangles, machine_view_limits,
                                     machine_view_parts, part_status_short,
                                     transform_triangles)


class MachineViewer(FigureCanvasQTAgg):
    """Render the machine by updating persistent Matplotlib artists."""

    PREVIEW_TRIANGLE_LIMIT = 100
    VIEW_PRESETS = {
        'Munkatér': (25.0, -60.0, 0.0, 1.0),
        'Fej közelről': (20.0, -55.0, 0.0, 1.45),
        'Teljes gép': (25.0, -60.0, 0.0, 0.85),
    }

    def __init__(self, machine=None):
        self.figure = Figure(figsize=(8, 6), tight_layout=True)
        super().__init__(self.figure)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.ax = self.figure.add_subplot(111, projection='3d')
        self.view_name = 'Teljes gép'
        self.camera_elev, self.camera_azim = 25.0, -60.0
        self.camera_roll = 0.0
        self.camera_zoom = 0.85
        self._view_machine = machine if machine is not None else MachineSimulator()
        self._mesh_cache = {}
        self._path_cache = {}
        self._fit_key = None
        self._create_artists()
        self.set_view_preset('Teljes gép')

    def _create_artists(self):
        """Create every dynamic artist once; frames only update their data."""
        bed = np.zeros((4, 3), dtype=float)
        self.bed_artist = Poly3DCollection([bed], alpha=.55,
                                           facecolor='#36a269',
                                           edgecolor='#195c42', linewidth=2.0)
        self.ax.add_collection3d(self.bed_artist)
        self.z_axes_artist = Line3DCollection([], colors='#727a85',
                                               linestyles='--', linewidths=1.5)
        self.ax.add_collection3d(self.z_axes_artist)
        self.legs_artist = Line3DCollection([], colors='#f4c542', linewidths=6)
        self.ax.add_collection3d(self.legs_artist)
        self.leg_points_artist = self.ax.scatter([], [], [], color='#704d00', s=40)
        self.center_artist = self.ax.scatter([], [], [], color='#e31a1c',
                                             s=65, marker='x')
        self.guide_artist = Line3DCollection([], colors='#6a5acd',
                                             linestyles=':', linewidths=2)
        self.ax.add_collection3d(self.guide_artist)
        self.slope_artist = Line3DCollection([], colors='#6a1b9a', linewidths=3)
        self.ax.add_collection3d(self.slope_artist)
        self.slope_point_artist = self.ax.scatter([], [], [], color='#6a1b9a',
                                                  marker='>', s=55)
        # TASK-02.6.1: CoreXY beam drawn from the collision registry.
        self.machine_parts = None
        self.beam_triangles = np.empty((0, 3, 3))
        self.beam_artist = Poly3DCollection([], alpha=.45, facecolor='#8c8c8c',
                                            edgecolor='#4d4d4d')
        self.ax.add_collection3d(self.beam_artist)
        # CONFIG-SYNC-01: plate body, CoreXY envelope and part status from the profile.
        self.view_parts = {}
        self.unknown_parts = []
        self.kinematic_primitives = {}
        self.head_triangles = np.empty((0, 3, 3))
        self.plate_part_artist = Poly3DCollection([], alpha=.18, facecolor='#36a269',
                                                  edgecolor='#195c42', linewidth=.4)
        self.ax.add_collection3d(self.plate_part_artist)
        self.workspace_artist = Line3DCollection([], colors='#9aa3ad', linestyles='--',
                                                 linewidths=1.0)
        self.ax.add_collection3d(self.workspace_artist)
        self.part_status_label = self.figure.text(0.01, 0.01, '', fontsize=7,
                                                  color='#555555', ha='left', va='bottom')
        self.head_artist = Poly3DCollection([], alpha=.75,
                                            facecolor='#4786c5',
                                            edgecolor='#234b78')
        self.ax.add_collection3d(self.head_artist)
        self.nozzle_axis_artist = Line3DCollection([], colors='#c7254e',
                                                   linewidths=3)
        self.ax.add_collection3d(self.nozzle_axis_artist)
        self.nozzle_point_artist = self.ax.scatter([], [], [], color='#c7254e', s=45)
        self.mesh_artist = Poly3DCollection([], alpha=.28, facecolor='#3f88c5',
                                            edgecolor='#1f4e79', linewidth=.15)
        self.ax.add_collection3d(self.mesh_artist)
        self.perimeter_artist = Line3DCollection([], colors='#f28e2b',
                                                 linewidths=2)
        self.infill_artist = Line3DCollection([], colors='#2ca02c', linewidths=2)
        self.travel_artist = Line3DCollection([], colors=(0.5, 0.5, 0.5, 0.25),
                                              linewidths=1.5,
                                              linestyles='--')
        self.support_path_artist = Line3DCollection([], colors='#3f7fbf',
                                                    linewidths=2)
        self.ax.add_collection3d(self.perimeter_artist)
        self.ax.add_collection3d(self.infill_artist)
        self.ax.add_collection3d(self.travel_artist)
        self.ax.add_collection3d(self.support_path_artist)
        self.active_artist = self.ax.scatter([], [], [], color='#e31a1c', s=45)
        self.active_axis_artist = Line3DCollection([], colors='#e31a1c',
                                                   linewidths=3)
        self.ax.add_collection3d(self.active_axis_artist)
        self.collision_artist = Line3DCollection([], colors='#d62728',
                                                  linewidths=4)
        self.ax.add_collection3d(self.collision_artist)
        self.future_collision_artist = Line3DCollection(
            [], colors='#f28e2b', linewidths=3)
        self.ax.add_collection3d(self.future_collision_artist)
        self.deposited_artist = self.ax.scatter(
            [], [], [], color='#8c564b', s=12, label='lerakott anyag')
        self.support_artist = self.ax.scatter(
            [], [], [], color='#3f7fbf', s=10, label='támaszanyag')
        handles = [
            Line2D([], [], color='#f28e2b', linewidth=2, label='periméter'),
            Line2D([], [], color='#2ca02c', linewidth=2, label='infill'),
            Line2D([], [], color='#808080', linewidth=1.5, linestyle='--',
                   label='üresjárat'),
            Line2D([], [], color='#3f7fbf', linewidth=2, label='támaszanyag'),
            Line2D([], [], color='#e31a1c', marker='o', linestyle='None',
                   label='aktív pont'),
        ]
        self.legend = self.ax.legend(handles=handles, loc='upper left', fontsize=8)

    def _configure_axes(self):
        """Apply the fixed physical frame, never based on current motion."""
        xlim, ylim, zlim = self.display_limits
        self.ax.set(xlim=xlim, ylim=ylim, zlim=zlim,
                    xlabel='X (mm)', ylabel='Y (mm)', zlabel='Z (mm)')
        self.ax.set_autoscale_on(False)
        self.ax.set_box_aspect((xlim[1] - xlim[0], ylim[1] - ylim[0],
                                zlim[1] - zlim[0]), zoom=self.camera_zoom)

    def _camera_state(self):
        return (float(getattr(self.ax, 'elev', self.camera_elev)),
                float(getattr(self.ax, 'azim', self.camera_azim)),
                float(getattr(self.ax, 'roll', self.camera_roll)))

    def _restore_camera(self, state):
        self.camera_elev, self.camera_azim, self.camera_roll = state
        try:
            self.ax.view_init(elev=self.camera_elev, azim=self.camera_azim,
                              roll=self.camera_roll)
        except TypeError:
            self.ax.view_init(elev=self.camera_elev, azim=self.camera_azim)

    def set_view_preset(self, name, machine=None):
        """Change camera orientation/zoom only on explicit user selection."""
        if name not in self.VIEW_PRESETS:
            return
        if machine is not None:
            self._view_machine = machine
        machine = self._view_machine
        self.view_name = name
        self._fit_key = None
        self.camera_elev, self.camera_azim, self.camera_roll, self.camera_zoom = \
            self.VIEW_PRESETS[name]
        if name == 'Fej közelről':
            # A 70 mm-es frame a kiválasztáskor rögzül; mozgás közben nem
            # követi újra a fejet, így a kamera nem ugrál.
            half_span = 35.0
            self.display_limits = tuple(
                (coord - half_span, coord + half_span)
                for coord in machine.nozzle_position())
        else:
            self.display_limits = machine_view_limits(machine)
        self._configure_axes()
        self._restore_camera((self.camera_elev, self.camera_azim,
                              self.camera_roll))

    def invalidate_geometry(self):
        self._mesh_cache.clear()
        self._path_cache.clear()
        self._fit_key = None

    @staticmethod
    def _set_point_artist(artist, point):
        point = np.asarray(point, dtype=float)
        artist._offsets3d = ([float(point[0])], [float(point[1])],
                             [float(point[2])])

    @staticmethod
    def _set_points_artist(artist, points):
        points = np.asarray(points, dtype=float).reshape(-1, 3)
        artist._offsets3d = (points[:, 0], points[:, 1], points[:, 2])

    @staticmethod
    def _local_model_points(points, mesh, mesh_scale):
        local = np.asarray(points, dtype=float).copy()
        bounds = np.asarray(mesh.bounds, dtype=float)
        local[:, 0] -= (bounds[0, 0] + bounds[1, 0]) / 2.0
        local[:, 1] -= (bounds[0, 1] + bounds[1, 1]) / 2.0
        local[:, 2] -= bounds[0, 2]
        return local * float(mesh_scale)

    def _prepare_mesh(self, mesh, mesh_scale):
        if mesh is None:
            return None
        key = (id(mesh), float(mesh_scale))
        if key not in self._mesh_cache:
            local_vertices = self._local_model_points(mesh.vertices, mesh, mesh_scale)
            faces = np.asarray(mesh.faces, dtype=int)
            limit = min(len(faces), self.PREVIEW_TRIANGLE_LIMIT)
            indexes = np.linspace(0, len(faces) - 1, limit, dtype=int)
            self._mesh_cache[key] = local_vertices[faces[indexes]]
        return self._mesh_cache[key]

    def _perimeter_points(self, mesh, segments, mesh_scale):
        if mesh is None or not segments:
            return np.empty((0, 3))
        key = (id(mesh), id(segments), float(mesh_scale))
        if key in self._path_cache:
            return self._path_cache[key]
        perimeter = []
        for segment in segments:
            if not segment.points:
                continue
            motion_type = str(getattr(segment, 'motion_type', '')).upper()
            if motion_type == 'PERIMETER' or (
                    motion_type not in {'INFILL', 'TRAVEL', 'SUPPORT'}
                    and segment.kind == 'external_perimeter'):
                perimeter.append(self._local_model_points(
                    [[point.x, point.y, point.z] for point in segment.points],
                    mesh, mesh_scale))
        self._path_cache[key] = np.vstack(perimeter) if perimeter else np.empty((0, 3))
        return self._path_cache[key]

    def set_machine_parts(self, registry):
        """Registry whose parts (VIEW_PARTS) are drawn; None draws none."""
        self.machine_parts = registry

    def _update_machine_artists(self, machine):
        parts = machine_view_parts(self.machine_parts, machine)
        self.view_parts = parts
        self.unknown_parts = [c for c, p in parts.items() if p.status == UNKNOWN]
        self.kinematic_primitives = machine_kinematic_primitives(machine)
        self.beam_triangles = machine_part_triangles(self.machine_parts, machine)
        self.beam_artist.set_verts(list(self.beam_triangles))
        plate = parts.get('build_plate')
        self.plate_part_artist.set_verts(
            list(plate.triangles) if plate is not None and plate.drawn else [])
        self.workspace_artist.set_segments([self.kinematic_primitives['workspace_outline']])
        self.part_status_label.set_text(part_status_short(parts))
        bed = machine.bed
        self.bed_artist.set_verts([bed.platform_corners()])
        self.z_axes_artist.set_segments(fixed_z_axis_segments(bed))
        leg_segments = np.asarray(bed.leg_segments(), dtype=float)
        self.legs_artist.set_segments(leg_segments)
        self._set_points_artist(self.leg_points_artist, leg_segments[:, 1])
        center = bed.reference_point_world
        self._set_point_artist(self.center_artist, center)
        z_span = max(20.0, float(np.ptp(bed.motors)) * 1.5)
        guide = np.column_stack((
            np.full(40, center[0]),
            center[1] + 8.0 * np.sin(np.linspace(-np.pi / 2, np.pi / 2, 40)),
            np.linspace(center[2] - z_span, center[2] + z_span, 40)))
        self.guide_artist.set_segments([guide])
        down = bed.down_slope_direction()
        arrow_end = center[:2] + down * 28.0
        arrow = np.array([center, [arrow_end[0], arrow_end[1],
                                   bed.z_at(*arrow_end)]], dtype=float)
        self.slope_artist.set_segments([arrow])
        self._set_point_artist(self.slope_point_artist, arrow[1])

        base = np.array([machine.head.x, machine.head.y, machine.head.z], dtype=float)
        axis = np.asarray(machine.head.tool_axis(), dtype=float)
        axis /= max(float(np.linalg.norm(axis)), 1e-12)
        top = base + axis * 24.0
        self.head_triangles = head_part_triangles(parts)
        if len(self.head_triangles):
            # head cover, heater block and nozzle exactly as the collision check places them
            self.head_artist.set_verts(list(self.head_triangles))
            self.nozzle_axis_artist.set_segments([np.array([base, top])])
            self._set_point_artist(self.nozzle_point_artist, base)
            return
        reference = np.array([1.0, 0.0, 0.0])
        if abs(float(np.dot(reference, axis))) > .9:
            reference = np.array([0.0, 1.0, 0.0])
        u = np.cross(axis, reference)
        u /= max(float(np.linalg.norm(u)), 1e-12)
        v = np.cross(axis, u)
        ring = [top + 12.0 * (np.cos(angle) * u + np.sin(angle) * v)
                for angle in np.linspace(0.0, 2.0 * np.pi, 8, endpoint=False)]
        self.head_artist.set_verts([
            [base, ring[index], ring[(index + 1) % len(ring)]]
            for index in range(len(ring))])
        self.nozzle_axis_artist.set_segments([np.array([base, top])])
        self._set_point_artist(self.nozzle_point_artist, base)

    def _fit_full_scene(self, machine, mesh, segments, mesh_scale):
        """Expand the full-machine frame so every sliced level remains visible."""
        if self.view_name != 'Teljes gép':
            return
        key = (id(mesh), id(segments), float(mesh_scale))
        if key == self._fit_key:
            return
        self.display_limits = machine_view_limits(machine, mesh, segments, mesh_scale)
        self._configure_axes()
        self._fit_key = key

    def draw_machine(self, machine, mesh=None, mesh_scale=1.0,
                     segments=None, path_index=0, csv_trace=None,
                     collision_report=None, deposited_points=None,
                     support_points=None, *, active_local_point=None):
        """Update cached artists without clearing the Axes."""
        if machine is not self._view_machine:
            self.set_view_preset(self.view_name, machine)
        camera = self._camera_state()
        self._fit_full_scene(machine, mesh, segments, mesh_scale)
        self._update_machine_artists(machine)
        mesh_triangles = self._prepare_mesh(mesh, mesh_scale)
        if mesh_triangles is None:
            self.mesh_artist.set_verts([])
        else:
            transformed = transform_triangles(machine.bed, mesh_triangles)
            self.mesh_artist.set_verts(transformed)

        # Only traversed pairs are drawn; travel is faint and transparent.
        from core.ui.path_cut import (KIND_INFILL, KIND_PERIMETER,
                                      KIND_SUPPORT, KIND_TRAVEL,
                                      build_pair_data, printed_pairs)
        pair_key = (id(mesh), id(segments), float(mesh_scale))
        if pair_key != getattr(self, '_pair_key', None):
            if mesh is None or not segments:
                self._pair_data = build_pair_data([], lambda pts: pts)
            else:
                self._pair_data = build_pair_data(
                    segments,
                    lambda pts: self._local_model_points(pts, mesh, mesh_scale))
            self._pair_key = pair_key
        shown = printed_pairs(self._pair_data, path_index, machine.bed)
        self.perimeter_artist.set_segments(list(shown[KIND_PERIMETER]))
        self.infill_artist.set_segments(list(shown[KIND_INFILL]))
        self.travel_artist.set_segments(list(shown[KIND_TRAVEL]))
        self.support_path_artist.set_segments(list(shown[KIND_SUPPORT]))
        if active_local_point is None and path_index is not None:
            full_perimeter = self._perimeter_points(mesh, segments, mesh_scale)
            if 0 <= int(path_index) < len(full_perimeter):
                active_local_point = full_perimeter[int(path_index)]
        if active_local_point is not None:
            active = machine.bed.local_to_world(active_local_point)
            self._set_point_artist(self.active_artist, active)
            self.active_axis_artist.set_segments([
                np.array([active, active + np.array([0.0, 0.0, 18.0])])])
        else:
            self.active_artist._offsets3d = ([], [], [])
            self.active_axis_artist.set_segments([])

        collision_lines = []
        if collision_report is not None:
            for box in collision_report.collision_boxes:
                collision_lines.extend(
                    aabb_line_segments(box.minimum, box.maximum).reshape(-1, 2, 3))
        self.collision_artist.set_segments(collision_lines)
        future_collision_lines = []
        if collision_report is not None:
            for box in collision_report.future_collision_boxes:
                future_collision_lines.extend(
                    aabb_line_segments(box.minimum, box.maximum).reshape(-1, 2, 3))
        self.future_collision_artist.set_segments(future_collision_lines)
        deposited = (machine.bed.local_to_world(np.asarray(deposited_points,
                                                           dtype=float))
                     if deposited_points is not None and len(deposited_points)
                     else np.empty((0, 3)))
        supports = (machine.bed.local_to_world(np.asarray(support_points,
                                                          dtype=float))
                    if support_points is not None and len(support_points)
                    else np.empty((0, 3)))
        self._set_points_artist(self.deposited_artist, deposited)
        self._set_points_artist(self.support_artist, supports)

        self._restore_camera(camera)

    def render_frame(self, machine, mesh=None, mesh_scale=1.0,
                     segments=None, path_index=0, csv_trace=None,
                     collision_report=None, deposited_points=None,
                     support_points=None, *, active_local_point=None):
        """Update artists and perform one actual Matplotlib render."""
        self.draw_machine(machine, mesh, mesh_scale, segments, path_index,
                          csv_trace, collision_report, deposited_points,
                          support_points, active_local_point=active_local_point)
        self.draw()

