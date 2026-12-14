"""GPU viewport for the v2.0.10 simulator.

Qt/OpenGL is used only for drawing.  All machine and path calculations remain
in the existing Python model and are passed to this widget as millimetres.
"""
import os
import time

if os.environ.get('QT_QPA_PLATFORM', '').lower() in {'offscreen', 'minimal'}:
    raise ImportError('OpenGL viewport disabled in headless Qt mode')

import numpy as np
import pyqtgraph as pg
import pyqtgraph.opengl as gl
from PySide6 import QtGui
from PySide6.QtWidgets import QSizePolicy
from core.ui.path_cut import (KIND_INFILL, KIND_PERIMETER, KIND_SUPPORT,
                              KIND_TRAVEL, build_pair_data, printed_pairs)
from core.ui.render_geometry import (aabb_line_segments, scene_local_bounds,
                                     transform_path_pairs)


class MachineViewer(gl.GLViewWidget):
    """OpenGL renderer with persistent GPU scene objects."""

    DISPLAY_LIMITS = ((-90.0, 330.0), (-90.0, 330.0), (-45.0, 55.0))
    VIEW_PRESETS = {
        'Munkatér': (25.0, -60.0, 130.0),
        'Fej közelről': (20.0, -55.0, 65.0),
        'Teljes gép': (25.0, -60.0, 300.0),
    }

    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.view_name = 'Teljes gép'
        self.display_limits = self.DISPLAY_LIMITS
        self.lightweight = True
        self.render_mode = 'Gyors megjelenítés'
        self._mesh_cache = {}
        self._path_cache = {}
        self._fit_key = None
        # Re-submit GPU data only when its actual dependency changes.
        self._last_bed_key = None
        self._last_head_key = None
        self._last_mesh_key = None
        self._last_paths_key = None
        self._last_active_key = None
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
        self._create_scene()
        self.set_view_preset('Teljes gép')

    def _create_scene(self):
        self.grid = gl.GLGridItem()
        self.grid.setSize(220, 220, 1)
        self.grid.setSpacing(10, 10, 1)
        self.addItem(self.grid)
        self.axis_lines = gl.GLLinePlotItem(
            pos=np.array([[-90, 0, 0], [330, 0, 0], [0, -90, 0],
                          [0, 330, 0], [0, 0, -45], [0, 0, 55]], dtype=float),
            color=(.6, .6, .6, 1), width=2, mode='lines')
        self.addItem(self.axis_lines)
        self.bed_item = gl.GLMeshItem(color=(.21, .64, .40, .65),
                                      smooth=False, drawEdges=True)
        self.addItem(self.bed_item)
        self.legs_item = gl.GLLinePlotItem(color=(.96, .77, .26, 1),
                                           width=5, mode='lines')
        self.addItem(self.legs_item)
        self.leg_points_item = gl.GLScatterPlotItem(color=(.44, .30, .0, 1),
                                                   size=8, pxMode=True)
        self.addItem(self.leg_points_item)
        self.center_item = gl.GLScatterPlotItem(color=(.89, .10, .11, 1),
                                                size=10, pxMode=True)
        self.addItem(self.center_item)
        self.guide_item = gl.GLLinePlotItem(color=(.42, .35, .80, 1),
                                            width=2, mode='line_strip')
        self.addItem(self.guide_item)
        self.slope_item = gl.GLLinePlotItem(color=(.42, .10, .60, 1),
                                            width=3, mode='lines')
        self.addItem(self.slope_item)
        self.slope_point_item = gl.GLScatterPlotItem(color=(.42, .10, .60, 1),
                                                     size=9, pxMode=True)
        self.addItem(self.slope_point_item)
        self.head_item = gl.GLMeshItem(color=(.28, .53, .77, .85),
                                       smooth=False, drawEdges=True)
        self.addItem(self.head_item)
        self.nozzle_axis_item = gl.GLLinePlotItem(color=(.78, .15, .31, 1),
                                                  width=3, mode='lines')
        self.addItem(self.nozzle_axis_item)
        self.nozzle_item = gl.GLScatterPlotItem(color=(.78, .15, .31, 1),
                                                size=8, pxMode=True)
        self.addItem(self.nozzle_item)
        self.mesh_item = gl.GLMeshItem(color=(.25, .53, .77, .30),
                                       smooth=False, drawEdges=False)
        self.addItem(self.mesh_item)
        self.perimeter_item = gl.GLLinePlotItem(color=(.95, .55, .17, 1),
                                                width=2, mode='lines')
        self.infill_item = gl.GLLinePlotItem(color=(.17, .63, .17, 1),
                                             width=2, mode='lines')
        self.travel_item = gl.GLLinePlotItem(color=(.50, .50, .50, .25),
                                             width=1, mode='lines')
        self.support_path_item = gl.GLLinePlotItem(color=(.25, .50, .75, 1),
                                                   width=2, mode='lines')
        self.addItem(self.perimeter_item)
        self.addItem(self.infill_item)
        self.addItem(self.travel_item)
        self.addItem(self.support_path_item)
        self.active_item = gl.GLScatterPlotItem(color=(.89, .10, .11, 1),
                                                size=10, pxMode=True)
        self.addItem(self.active_item)
        self.active_axis_item = gl.GLLinePlotItem(color=(.89, .10, .11, 1),
                                                  width=3, mode='lines')
        self.addItem(self.active_axis_item)
        self.collision_item = gl.GLLinePlotItem(color=(.84, .08, .08, 1),
                                                width=5, mode='lines')
        self.addItem(self.collision_item)
        self.future_collision_item = gl.GLLinePlotItem(
            color=(.95, .55, .17, 1), width=4, mode='lines')
        self.addItem(self.future_collision_item)
        self.deposited_item = gl.GLScatterPlotItem(
            color=(.55, .34, .20, 1), size=7, pxMode=True)
        self.support_item = gl.GLScatterPlotItem(
            color=(.25, .50, .75, 1), size=6, pxMode=True)
        self.addItem(self.deposited_item)
        self.addItem(self.support_item)

    def _camera_state(self):
        center = self.opts['center']
        return (QtGui.QVector3D(center), float(self.opts['distance']),
                float(self.opts['elevation']), float(self.opts['azimuth']))

    def _restore_camera(self, state):
        center, distance, elevation, azimuth = state
        self.setCameraPosition(pos=center, distance=distance,
                               elevation=elevation, azimuth=azimuth)

    def set_view_preset(self, name, machine=None):
        if name not in self.VIEW_PRESETS:
            return
        self.view_name = name
        self._fit_key = None
        elevation, azimuth, distance = self.VIEW_PRESETS[name]
        if name == 'Fej közelről' and machine is not None:
            half_span = 35.0
            hx, hy = float(machine.head.x), float(machine.head.y)
            self.display_limits = ((hx - half_span, hx + half_span),
                                   (hy - half_span, hy + half_span),
                                   (-35.0, 35.0))
            center = QtGui.QVector3D(hx, hy, 0.0)
        elif name == 'Munkatér':
            self.display_limits = ((-10.0, 50.0), (-10.0, 50.0),
                                   (-45.0, 55.0))
            center = QtGui.QVector3D(20.0, 20.0, 0.0)
        else:
            self.display_limits = self.DISPLAY_LIMITS
            center = QtGui.QVector3D(20.0, 20.0, 0.0)
        self.setCameraPosition(pos=center, distance=distance,
                               elevation=elevation, azimuth=azimuth)

    def set_lightweight(self, enabled):
        self.lightweight = bool(enabled)
        self._mesh_cache.clear()
        self._path_cache.clear()

    def set_render_mode(self, mode):
        self.render_mode = mode
        self._mesh_cache.clear()
        self._path_cache.clear()

    def invalidate_geometry(self):
        self._mesh_cache.clear()
        self._path_cache.clear()
        self._last_mesh_key = None
        self._last_paths_key = None
        self._last_active_key = None

    @property
    def preview_triangle_limit(self):
        return 100 if self.lightweight or self.render_mode == 'Gyors megjelenítés' else 300

    @property
    def preview_point_limit(self):
        return 600 if self.lightweight or self.render_mode == 'Gyors megjelenítés' else 1500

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
        ordered = sorted(values)
        index = max(0, int(np.ceil(.95 * len(ordered))) - 1)
        return float(np.mean(ordered)), float(ordered[index])

    def _record_paint(self, elapsed_ms):
        self._render_samples.append(float(elapsed_ms))
        elapsed = time.perf_counter() - self._metric_started
        if elapsed < 1.0:
            return
        render_avg, render_p95 = self._average_p95(self._render_samples)
        gui_avg, gui_p95 = self._average_p95(self._gui_tick_samples)
        fps = len(self._render_samples) / elapsed
        self._last_metrics = {
            'fps': fps, 'render_avg_ms': render_avg,
            'render_p95_ms': render_p95, 'gui_avg_ms': gui_avg,
            'gui_p95_ms': gui_p95, 'skipped_frames': self._skipped_frames,
            'objects': len(self.items),
        }
        if self.profiling_enabled:
            print('[FiveAxis perf] '
                  f'fps={fps:.1f} render={render_avg:.1f}/{render_p95:.1f}ms '
                  f'gui={gui_avg:.2f}/{gui_p95:.2f}ms '
                  f'skipped={self._skipped_frames} objects={len(self.items)}',
                  flush=True)
        self._metric_started = time.perf_counter()
        self._render_samples.clear()
        self._gui_tick_samples.clear()
        self._skipped_frames = 0

    @staticmethod
    def _set_scatter(item, points):
        item.setData(pos=np.asarray(points, dtype=float).reshape(-1, 3))

    @staticmethod
    def _local_points(points, mesh, mesh_scale):
        local = np.asarray(points, dtype=float).copy()
        bounds = np.asarray(mesh.bounds, dtype=float)
        local[:, 0] -= (bounds[0, 0] + bounds[1, 0]) / 2.0
        local[:, 1] -= (bounds[0, 1] + bounds[1, 1]) / 2.0
        local[:, 2] -= bounds[0, 2]
        return local * float(mesh_scale)

    @staticmethod
    def _sample(lines, maximum):
        total = sum(len(line) for line in lines)
        if total <= maximum:
            return lines
        if not lines:
            return []
        if 2 * len(lines) > maximum:
            indexes = np.linspace(0, len(lines) - 1, maximum // 2, dtype=int)
            return [lines[index][[0, -1]] for index in indexes]
        counts = [max(2, int(round(maximum * len(line) / total))) for line in lines]
        while sum(counts) > maximum:
            index = max(range(len(counts)), key=counts.__getitem__)
            if counts[index] <= 2:
                break
            counts[index] -= 1
        return [line if len(line) <= count else
                line[np.linspace(0, len(line) - 1, count, dtype=int)]
                for line, count in zip(lines, counts)]

    def _mesh_preview(self, mesh, scale):
        if mesh is None:
            return np.empty((0, 3, 3))
        key = (id(mesh), float(scale), self.preview_triangle_limit)
        if key not in self._mesh_cache:
            vertices = self._local_points(mesh.vertices, mesh, scale)
            faces = np.asarray(mesh.faces, dtype=int)
            count = min(len(faces), self.preview_triangle_limit)
            indexes = np.linspace(0, len(faces) - 1, count, dtype=int)
            self._mesh_cache[key] = vertices[faces[indexes]]
        return self._mesh_cache[key]

    def _path_preview(self, mesh, segments, scale):
        if mesh is None or not segments:
            return [], [], [], [], np.empty((0, 3))
        key = (id(mesh), id(segments), float(scale), self.preview_point_limit)
        if key not in self._path_cache:
            perimeter, infill, travel, support, full = [], [], [], [], []
            for segment in segments:
                if not segment.points:
                    continue
                points = self._local_points(
                    [[point.x, point.y, point.z] for point in segment.points],
                    mesh, scale)
                motion_type = str(getattr(segment, 'motion_type', '')).upper()
                if motion_type == 'PERIMETER' or segment.kind == 'external_perimeter':
                    perimeter.append(points); full.append(points)
                elif motion_type == 'INFILL' or segment.kind == 'infill':
                    infill.append(points)
                elif motion_type == 'TRAVEL' or segment.kind == 'travel':
                    travel.append(points)
                elif motion_type == 'SUPPORT' or segment.kind == 'support':
                    support.append(points)
            self._path_cache[key] = (
                self._sample(perimeter, self.preview_point_limit),
                self._sample(infill, self.preview_point_limit),
                self._sample(travel, self.preview_point_limit),
                self._sample(support, self.preview_point_limit),
                np.vstack(full) if full else np.empty((0, 3)))
        return self._path_cache[key]

    @staticmethod
    def _world_lines(lines, bed):
        result = []
        for line in lines:
            world = bed.local_to_world(line)
            if len(world) > 1:
                result.append(np.vstack((world[:-1], world[1:])))
        return np.vstack(result).reshape(-1, 3) if result else np.empty((0, 3))

    @staticmethod
    def _pairs(lines):
        pairs = []
        for line in lines:
            if len(line) > 1:
                pairs.append(np.vstack((line[:-1], line[1:])).reshape(-1, 3))
        return np.vstack(pairs) if pairs else np.empty((0, 3))

    def _set_mesh(self, item, triangles, bed):
        if len(triangles) == 0:
            item.setMeshData(vertexes=np.empty((0, 3)), faces=np.empty((0, 3), dtype=np.uint32))
            return
        vertices = np.asarray(triangles, dtype=float).reshape(-1, 3)
        faces = np.arange(len(vertices), dtype=np.uint32).reshape(-1, 3)
        item.setMeshData(vertexes=vertices, faces=faces)
        if bed is None:
            item.setTransform(QtGui.QMatrix4x4())
        else:
            matrix = bed.build_plate_transform().matrix
            item.setTransform(QtGui.QMatrix4x4(
                *[float(value) for value in matrix.reshape(-1)]))

    def _fit_full_scene(self, machine, mesh, segments, mesh_scale):
        """Center and scale the full-machine camera around every sliced level."""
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
        center = (lower + upper) / 2.0
        span = max(float(np.max(upper - lower)), 40.0)
        self.setCameraPosition(
            pos=QtGui.QVector3D(*[float(value) for value in center]),
            distance=max(80.0, span * 2.2),
            elevation=self.opts['elevation'], azimuth=self.opts['azimuth'])
        self._fit_key = key

    def _update_scene(self, machine, mesh, mesh_scale, segments, path_index,
                      csv_trace, collision_report=None, deposited_points=None,
                      support_points=None, *, active_local_point=None):
        """Only update GPU items whose source geometry has changed."""
        self._fit_full_scene(machine, mesh, segments, mesh_scale)
        bed = machine.bed
        bed_key = (id(bed), *tuple(float(v) for v in bed.motors))
        head_key = (id(machine.head), float(machine.head.x),
                    float(machine.head.y), float(machine.head.z))
        if bed_key != self._last_bed_key:
            corners = bed.platform_corners()
            self.bed_item.setMeshData(
                vertexes=corners,
                faces=np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint32))
            leg_segments = bed.leg_segments()
            self.legs_item.setData(pos=np.vstack([
                np.vstack((base, top)) for base, top in leg_segments]))
            self._set_scatter(self.leg_points_item,
                              np.vstack([top for _, top in leg_segments]))
            center = np.array([*bed.center_xy, bed.z_at(*bed.center_xy)])
            self._set_scatter(self.center_item, [center])
            z_span = max(20.0, float(np.ptp(bed.motors)) * 1.5)
            guide = np.column_stack((
                np.full(40, center[0]),
                center[1] + 8.0 * np.sin(np.linspace(-np.pi / 2, np.pi / 2, 40)),
                np.linspace(center[2] - z_span, center[2] + z_span, 40)))
            self.guide_item.setData(pos=guide)
            down = bed.down_slope_direction()
            end_xy = center[:2] + down * 28.0
            end = np.array([end_xy[0], end_xy[1], bed.z_at(*end_xy)])
            self.slope_item.setData(pos=np.vstack((center, end)))
            self._set_scatter(self.slope_point_item, [end])
            self._last_bed_key = bed_key

        if head_key != self._last_head_key:
            base = np.array([machine.head.x, machine.head.y, machine.head.z])
            axis = np.asarray(machine.head.tool_axis(), dtype=float)
            axis /= max(float(np.linalg.norm(axis)), 1e-12)
            top = base + axis * 24.0
            ref = (np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < .9
                   else np.array([0.0, 1.0, 0.0]))
            u = np.cross(axis, ref)
            u /= max(float(np.linalg.norm(u)), 1e-12)
            v = np.cross(axis, u)
            ring = [top + 12.0 * (np.cos(a) * u + np.sin(a) * v)
                    for a in np.linspace(0, 2 * np.pi, 8, endpoint=False)]
            cone = np.asarray([[base, ring[i], ring[(i + 1) % 8]]
                               for i in range(8)])
            self._set_mesh(self.head_item, cone, None)
            self.nozzle_axis_item.setData(pos=np.vstack((base, top)))
            self._set_scatter(self.nozzle_item, [base])
            self._last_head_key = head_key

        mesh_key = (id(mesh), float(mesh_scale), self.preview_triangle_limit, bed_key)
        if mesh_key != self._last_mesh_key:
            self._set_mesh(self.mesh_item, self._mesh_preview(mesh, mesh_scale), bed)
            self._last_mesh_key = mesh_key

        paths_key = (id(mesh), id(segments), float(mesh_scale),
                     self.preview_point_limit, bed_key)
        # Only traversed pairs are drawn; travel is faint and transparent.
        pair_key = (id(mesh), id(segments), float(mesh_scale))
        if pair_key != getattr(self, '_pair_key', None):
            if mesh is None or not segments:
                self._pair_data = build_pair_data([], lambda pts: pts)
            else:
                self._pair_data = build_pair_data(
                    segments, lambda pts: self._local_points(pts, mesh, mesh_scale))
            self._pair_key = pair_key
            self._last_printed_key = None
        printed_key = (pair_key, path_index, bed_key)
        if printed_key != getattr(self, '_last_printed_key', None):
            shown = printed_pairs(self._pair_data, path_index, bed)
            self.perimeter_item.setData(pos=shown[KIND_PERIMETER].reshape(-1, 3))
            self.infill_item.setData(pos=shown[KIND_INFILL].reshape(-1, 3))
            self.travel_item.setData(pos=shown[KIND_TRAVEL].reshape(-1, 3))
            self.support_path_item.setData(pos=shown[KIND_SUPPORT].reshape(-1, 3))
            self._last_printed_key = printed_key

        if active_local_point is not None:
            active_local_point = tuple(active_local_point)
        active_key = (paths_key, path_index, active_local_point)
        if active_key != self._last_active_key:
            if active_local_point is None:
                _, _, _, _, full = self._path_preview(mesh, segments, mesh_scale)
                if (path_index is not None
                        and 0 <= int(path_index) < len(full)):
                    active_local_point = full[int(path_index)]
            if active_local_point is not None:
                active = bed.local_to_world(active_local_point)
                self._set_scatter(self.active_item, [active])
                self.active_axis_item.setData(
                    pos=np.vstack((active, active + [0, 0, 18])))
            else:
                self._set_scatter(self.active_item, np.empty((0, 3)))
                self.active_axis_item.setData(pos=np.empty((0, 3)))
            self._last_active_key = active_key

        collision_lines = []
        if collision_report is not None:
            for box in collision_report.collision_boxes:
                collision_lines.append(
                    aabb_line_segments(box.minimum, box.maximum))
        self.collision_item.setData(
            pos=(np.vstack(collision_lines)
                 if collision_lines else np.empty((0, 3))))
        future_collision_lines = []
        if collision_report is not None:
            for box in collision_report.future_collision_boxes:
                future_collision_lines.append(
                    aabb_line_segments(box.minimum, box.maximum))
        self.future_collision_item.setData(
            pos=(np.vstack(future_collision_lines)
                 if future_collision_lines else np.empty((0, 3))))
        deposited = (machine.bed.local_to_world(np.asarray(deposited_points,
                                                           dtype=float))
                     if deposited_points is not None and len(deposited_points)
                     else np.empty((0, 3)))
        supports = (machine.bed.local_to_world(np.asarray(support_points,
                                                          dtype=float))
                    if support_points is not None and len(support_points)
                    else np.empty((0, 3)))
        self.deposited_item.setData(pos=deposited)
        self.support_item.setData(pos=supports)


    def draw_machine(self, machine, mesh=None, mesh_scale=1.0,
                     segments=None, path_index=0, csv_trace=None,
                     collision_report=None, deposited_points=None,
                     support_points=None, *, active_local_point=None):
        """Update changed GPU buffers; leave the user-controlled camera alone."""
        started = time.perf_counter()
        self._update_scene(machine, mesh, mesh_scale, segments, path_index,
                           csv_trace, collision_report, deposited_points,
                           support_points, active_local_point=active_local_point)
        # setCameraPosition() is intentionally not called on every frame.
        self.update()
        return (time.perf_counter() - started) * 1000.0

    def render_frame(self, machine, mesh=None, mesh_scale=1.0,
                     segments=None, path_index=0, csv_trace=None,
                     collision_report=None, deposited_points=None,
                     support_points=None, *, active_local_point=None):
        """Submit one GPU frame; paintGL records the actual paint duration."""
        return self.draw_machine(machine, mesh, mesh_scale, segments,
                                 path_index, csv_trace, collision_report,
                                 deposited_points, support_points,
                                 active_local_point=active_local_point)

    def paintGL(self):
        started = time.perf_counter()
        super().paintGL()
        self._record_paint((time.perf_counter() - started) * 1000.0)

