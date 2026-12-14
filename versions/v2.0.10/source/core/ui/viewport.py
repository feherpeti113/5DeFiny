"""Cached 3D viewport for the v2.0.10 mechanical simulator."""
import time

import numpy as np
from PySide6.QtWidgets import QSizePolicy
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from mpl_toolkits.mplot3d.art3d import Line3DCollection, Poly3DCollection
from core.ui.render_geometry import (aabb_line_segments, scene_local_bounds,
                                     transform_path_pairs)


class MachineViewer(FigureCanvasQTAgg):
    """Render the machine by updating persistent Matplotlib artists."""

    DISPLAY_LIMITS = ((-90.0, 330.0), (-90.0, 330.0), (-45.0, 55.0))
    VIEW_PRESETS = {
        'Munkatér': (25.0, -60.0, 0.0, 1.0),
        'Fej közelről': (20.0, -55.0, 0.0, 1.45),
        'Teljes gép': (25.0, -60.0, 0.0, 0.85),
    }

    def __init__(self):
        self.figure = Figure(figsize=(8, 6), tight_layout=True)
        super().__init__(self.figure)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.ax = self.figure.add_subplot(111, projection='3d')
        self.view_name = 'Teljes gép'
        self.camera_elev, self.camera_azim = 25.0, -60.0
        self.camera_roll = 0.0
        self.camera_zoom = 0.85
        self.display_limits = self.DISPLAY_LIMITS
        self.lightweight = True
        self.render_mode = 'Gyors megjelenítés'
        self._mesh_cache = {}
        self._path_cache = {}
        self._fit_key = None
        self._render_started = time.perf_counter()
        self._render_count = 0
        self.fps = 0.0
        self.profiling_enabled = False
        self._metric_started = time.perf_counter()
        self._render_samples = []
        self._gui_tick_samples = []
        self._skipped_frames = 0
        self._last_metrics = {
            'fps': 0.0, 'render_avg_ms': 0.0, 'render_p95_ms': 0.0,
            'gui_avg_ms': 0.0, 'gui_p95_ms': 0.0, 'skipped_frames': 0,
            'objects': 0,
        }
        self._create_artists()
        self._configure_axes()

    def set_profiling(self, enabled):
        self.profiling_enabled = bool(enabled)

    def record_gui_tick(self, elapsed_ms):
        self._gui_tick_samples.append(float(elapsed_ms))

    def record_skipped_frame(self):
        self._skipped_frames += 1

    def performance_snapshot(self):
        return dict(self._last_metrics)

    @staticmethod
    def _average_p95(values):
        if not values:
            return 0.0, 0.0
        values = sorted(values)
        index = max(0, int(np.ceil(.95 * len(values))) - 1)
        return float(np.mean(values)), float(values[index])

    def _finish_metric_window(self):
        now = time.perf_counter()
        elapsed = now - self._metric_started
        if elapsed < 1.0:
            return
        render_avg, render_p95 = self._average_p95(self._render_samples)
        gui_avg, gui_p95 = self._average_p95(self._gui_tick_samples)
        fps = len(self._render_samples) / elapsed
        self._last_metrics = {
            'fps': fps, 'render_avg_ms': render_avg,
            'render_p95_ms': render_p95, 'gui_avg_ms': gui_avg,
            'gui_p95_ms': gui_p95, 'skipped_frames': self._skipped_frames,
            'objects': len(self.ax.collections) + len(self.ax.lines),
        }
        if self.profiling_enabled:
            print(
                '[FiveAxis perf] '
                f"fps={fps:.1f} render={render_avg:.1f}/{render_p95:.1f}ms "
                f"gui={gui_avg:.2f}/{gui_p95:.2f}ms "
                f"skipped={self._skipped_frames} objects={self._last_metrics['objects']}",
                flush=True)
        self._metric_started = now
        self._render_samples.clear()
        self._gui_tick_samples.clear()
        self._skipped_frames = 0

    def _create_artists(self):
        """Create every dynamic artist once; frames only update their data."""
        bed = np.zeros((4, 3), dtype=float)
        self.bed_artist = Poly3DCollection([bed], alpha=.55,
                                           facecolor='#36a269',
                                           edgecolor='#195c42', linewidth=2.0)
        self.ax.add_collection3d(self.bed_artist)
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
        self.view_name = name
        self._fit_key = None
        self.camera_elev, self.camera_azim, self.camera_roll, self.camera_zoom = \
            self.VIEW_PRESETS[name]
        if name == 'Fej közelről' and machine is not None:
            # A 70 mm-es frame a kiválasztáskor rögzül; mozgás közben nem
            # követi újra a fejet, így a kamera nem ugrál.
            half_span = 35.0
            hx, hy = float(machine.head.x), float(machine.head.y)
            self.display_limits = (
                (hx - half_span, hx + half_span),
                (hy - half_span, hy + half_span),
                (-35.0, 35.0),
            )
        elif name == 'Munkatér':
            self.display_limits = ((-10.0, 50.0), (-10.0, 50.0),
                                   (-45.0, 55.0))
        else:
            self.display_limits = self.DISPLAY_LIMITS
        self._configure_axes()
        self._restore_camera((self.camera_elev, self.camera_azim,
                              self.camera_roll))

    def set_lightweight(self, enabled):
        self.lightweight = bool(enabled)
        self._path_cache.clear()
        self._mesh_cache.clear()

    def set_render_mode(self, mode):
        self.render_mode = mode
        self._path_cache.clear()
        self._mesh_cache.clear()

    def invalidate_geometry(self):
        self._mesh_cache.clear()
        self._path_cache.clear()
        self._fit_key = None

    @property
    def preview_triangle_limit(self):
        return 100 if self.lightweight or self.render_mode == 'Gyors megjelenítés' else 300

    @property
    def preview_point_limit(self):
        return 600 if self.lightweight or self.render_mode == 'Gyors megjelenítés' else 1500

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

    @staticmethod
    def _sample_polylines(polylines, max_points):
        total = sum(len(line) for line in polylines)
        if total <= max_points:
            return polylines
        if not polylines:
            return []
        if 2 * len(polylines) > max_points:
            selected = np.linspace(0, len(polylines) - 1, max_points // 2,
                                   dtype=int)
            return [polylines[index][[0, -1]] for index in selected]
        counts = [max(2, int(round(max_points * len(line) / total)))
                  for line in polylines]
        while sum(counts) > max_points:
            index = max(range(len(counts)), key=lambda item: counts[item])
            if counts[index] <= 2:
                break
            counts[index] -= 1
        result = []
        for line, count in zip(polylines, counts):
            if len(line) <= count:
                result.append(line)
            else:
                indexes = np.linspace(0, len(line) - 1, count, dtype=int)
                result.append(line[indexes])
        return result

    def _prepare_mesh(self, mesh, mesh_scale):
        if mesh is None:
            return None
        key = (id(mesh), float(mesh_scale), self.preview_triangle_limit)
        if key not in self._mesh_cache:
            local_vertices = self._local_model_points(mesh.vertices, mesh, mesh_scale)
            faces = np.asarray(mesh.faces, dtype=int)
            limit = min(len(faces), self.preview_triangle_limit)
            indexes = np.linspace(0, len(faces) - 1, limit, dtype=int)
            self._mesh_cache[key] = local_vertices[faces[indexes]]
        return self._mesh_cache[key]

    def _prepare_paths(self, mesh, segments, mesh_scale):
        if mesh is None or not segments:
            return {'perimeter': [], 'infill': [], 'travel': [],
                    'support': [], 'full_perimeter': np.empty((0, 3))}
        key = (id(mesh), id(segments), float(mesh_scale),
               self.preview_point_limit)
        if key in self._path_cache:
            return self._path_cache[key]
        paths = {'perimeter': [], 'infill': [], 'travel': [],
                 'support': [], 'full_perimeter': []}
        for segment in segments:
            if not segment.points:
                continue
            points = self._local_model_points(
                [[point.x, point.y, point.z] for point in segment.points],
                mesh, mesh_scale)
            name = {
                'PERIMETER': 'perimeter',
                'INFILL': 'infill',
                'TRAVEL': 'travel',
                'SUPPORT': 'support',
            }.get(str(getattr(segment, 'motion_type', '')).upper())
            if name is None:
                name = {
                    'external_perimeter': 'perimeter',
                    'infill': 'infill',
                    'travel': 'travel',
                    'support': 'support',
                }.get(segment.kind)
            if name is None:
                continue
            paths[name].append(points)
            if name == 'perimeter':
                paths['full_perimeter'].append(points)
        paths['perimeter'] = self._sample_polylines(
            paths['perimeter'], self.preview_point_limit)
        paths['infill'] = self._sample_polylines(
            paths['infill'], self.preview_point_limit)
        paths['travel'] = self._sample_polylines(
            paths['travel'], self.preview_point_limit)
        paths['support'] = self._sample_polylines(
            paths['support'], self.preview_point_limit)
        paths['full_perimeter'] = (np.vstack(paths['full_perimeter'])
                                   if paths['full_perimeter'] else np.empty((0, 3)))
        self._path_cache[key] = paths
        return paths

    @staticmethod
    def _world_polylines(polylines, bed):
        return [bed.local_to_world(line) for line in polylines]

    def _update_machine_artists(self, machine):
        bed = machine.bed
        self.bed_artist.set_verts([bed.platform_corners()])
        leg_segments = [np.asarray([base, top], dtype=float)
                        for base, top in bed.leg_segments()]
        self.legs_artist.set_segments(leg_segments)
        self._set_points_artist(
            self.leg_points_artist,
            np.vstack([top for _, top in bed.leg_segments()]))
        center = np.array([*bed.center_xy, bed.z_at(*bed.center_xy)])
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
        if self.view_name != 'Teljes gép' or mesh is None:
            return
        key = (id(mesh), id(segments), float(mesh_scale))
        if key == self._fit_key:
            return
        bounds = scene_local_bounds(mesh, segments, mesh_scale)
        if bounds is None:
            return
        lower, upper = bounds
        corners = np.array([
            [x, y, z]
            for x in (lower[0], upper[0])
            for y in (lower[1], upper[1])
            for z in (lower[2], upper[2])
        ], dtype=float)
        world = machine.bed.local_to_world(corners)
        world = np.vstack((world, machine.bed.platform_corners(),
                           machine.nozzle_position()))
        lower = world.min(axis=0)
        upper = world.max(axis=0)
        margin = np.maximum((upper - lower) * 0.08, 5.0)
        self.display_limits = tuple(
            (float(lower[index] - margin[index]),
             float(upper[index] + margin[index]))
            for index in range(3))
        self._configure_axes()
        self._fit_key = key

    def draw_machine(self, machine, mesh=None, mesh_scale=1.0,
                     segments=None, path_index=0, csv_trace=None,
                     collision_report=None, deposited_points=None,
                     support_points=None, *, active_local_point=None):
        """Update cached artists without clearing the Axes."""
        camera = self._camera_state()
        self._fit_full_scene(machine, mesh, segments, mesh_scale)
        self._update_machine_artists(machine)
        mesh_triangles = self._prepare_mesh(mesh, mesh_scale)
        if mesh_triangles is None:
            self.mesh_artist.set_verts([])
        else:
            transformed = np.asarray([
                machine.bed.local_to_world(triangle)
                for triangle in mesh_triangles], dtype=float)
            self.mesh_artist.set_verts(transformed)

        paths = self._prepare_paths(mesh, segments, mesh_scale)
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
        full_perimeter = paths['full_perimeter']
        if (active_local_point is None and path_index is not None
                and 0 <= int(path_index) < len(full_perimeter)):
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
        started = time.perf_counter()
        self.draw_machine(machine, mesh, mesh_scale, segments, path_index,
                          csv_trace, collision_report, deposited_points,
                          support_points, active_local_point=active_local_point)
        self.draw()
        elapsed = max(time.perf_counter() - started, 1e-9)
        self._render_count += 1
        self._render_samples.append(elapsed * 1000.0)
        total = time.perf_counter() - self._render_started
        if total >= .5:
            self.fps = self._render_count / total
            self._render_started = time.perf_counter()
            self._render_count = 0
        self._finish_metric_window()
        return elapsed * 1000.0

