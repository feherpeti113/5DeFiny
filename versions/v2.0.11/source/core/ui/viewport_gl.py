"""GPU viewport for the v2.0.11 simulator.

Qt/OpenGL is used only for drawing.  All machine and path calculations remain
in the existing Python model and are passed to this widget as millimetres.
"""
import os

if os.environ.get('QT_QPA_PLATFORM', '').lower() in {'offscreen', 'minimal'}:
    raise ImportError('OpenGL viewport disabled in headless Qt mode')

import numpy as np
import pyqtgraph as pg
import pyqtgraph.opengl as gl
from PySide6 import QtGui
from PySide6.QtWidgets import QSizePolicy
from core.machine import MachineSimulator
from core.ui.path_cut import (KIND_INFILL, KIND_PERIMETER, KIND_SUPPORT,
                              KIND_TRAVEL, build_pair_data, printed_pairs)
from core.ui.render_geometry import (UNKNOWN, aabb_line_segments, fixed_z_axis_segments,
                                     head_part_triangles, machine_kinematic_primitives,
                                     machine_part_triangles, machine_view_limits,
                                     machine_view_parts, part_status_text,
                                     fit_camera_distance)


class MachineViewer(gl.GLViewWidget):
    """OpenGL renderer with persistent GPU scene objects."""

    PREVIEW_TRIANGLE_LIMIT = 100
    # CONFIG-SYNC-01: the third value is the margin over a bounding-sphere fit in both
    # the horizontal and the vertical field of view (render_geometry.fit_camera_distance).
    VIEW_PRESETS = {
        'Munkatér': (25.0, -60.0, 0.85),
        'Fej közelről': (20.0, -55.0, 0.9),
        'Teljes gép': (25.0, -60.0, 1.0),
    }

    def __init__(self, machine=None):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.view_name = 'Teljes gép'
        self._view_machine = machine if machine is not None else MachineSimulator()
        self._mesh_cache = {}
        self._path_cache = {}
        self._fit_key = None
        # Re-submit GPU data only when its actual dependency changes.
        self._fixed_frame_key = None
        self._last_bed_key = None
        self._last_head_key = None
        self._last_mesh_key = None
        self._last_active_key = None
        self._create_scene()
        self.set_view_preset('Teljes gép')

    def _create_scene(self):
        self.grid = gl.GLGridItem()
        self.grid.setSpacing(10, 10, 1)
        self.addItem(self.grid)
        self.axis_lines = gl.GLLinePlotItem(
            color=(.6, .6, .6, 1), width=2, mode='lines')
        self.addItem(self.axis_lines)
        self.z_axes_item = gl.GLLinePlotItem(color=(.45, .48, .52, 1),
                                            width=2, mode='lines')
        self.addItem(self.z_axes_item)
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
        # TASK-02.6.1: CoreXY beam drawn from the collision registry.
        self.machine_parts = None
        self.beam_triangles = np.empty((0, 3, 3))
        self._last_beam_key = None
        self.beam_item = gl.GLMeshItem(color=(.55, .55, .55, .55), smooth=False)
        self.addItem(self.beam_item)
        # CONFIG-SYNC-01: plate body, CoreXY envelope and part status from the profile.
        self.view_parts = {}
        self.unknown_parts = []
        self.kinematic_primitives = {}
        self.head_triangles = np.empty((0, 3, 3))
        self.part_status = ''
        self._last_parts_key = None
        self.plate_part_item = gl.GLMeshItem(color=(.21, .64, .40, .25), smooth=False,
                                             drawEdges=True)
        self.addItem(self.plate_part_item)
        self.workspace_item = gl.GLLinePlotItem(color=(.6, .64, .68, 1), width=1,
                                                mode='line_strip')
        self.addItem(self.workspace_item)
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
        if machine is not None:
            self._view_machine = machine
        machine = self._view_machine
        self.view_name = name
        self._fit_key = None
        self._update_fixed_frame(machine)
        elevation, azimuth, scale = self.VIEW_PRESETS[name]
        if name == 'Fej közelről':
            half_span = 35.0
            limits = tuple((coord - half_span, coord + half_span)
                           for coord in machine.nozzle_position())
        else:
            limits = machine_view_limits(machine)
        self._frame_limits(limits, elevation, azimuth, scale)

    def _frame_limits(self, limits, elevation, azimuth, scale):
        self.display_limits = limits
        self._frame_margin = scale
        self._auto_frame = True          # refit on resize until the user moves the camera
        center = QtGui.QVector3D(*[(lo + hi) / 2 for lo, hi in limits])
        self.setCameraPosition(pos=center, distance=self._fit_distance(limits, scale),
                               elevation=elevation, azimuth=azimuth)

    def _fit_distance(self, limits, scale):
        return fit_camera_distance(limits, self.opts['fov'], self.width(), self.height(),
                                   scale)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, '_auto_frame', False) and getattr(self, 'display_limits', None):
            self.opts['distance'] = self._fit_distance(self.display_limits,
                                                       self._frame_margin)
            self.update()

    def mousePressEvent(self, event):
        self._auto_frame = False         # the user takes over the camera
        super().mousePressEvent(event)

    def wheelEvent(self, event):
        self._auto_frame = False
        super().wheelEvent(event)

    def _update_fixed_frame(self, machine):
        xmin, xmax = machine.workspace_x
        ymin, ymax = machine.workspace_y
        zmin, zmax = machine.bed.actuator_limits
        key = (xmin, xmax, ymin, ymax, zmin, zmax, *machine.bed.points.flat)
        if key == self._fixed_frame_key:
            return
        self.grid.setSize(xmax - xmin, ymax - ymin, 1)
        self.grid.resetTransform()
        self.grid.translate((xmin + xmax) / 2, (ymin + ymax) / 2, 0.0)
        self.axis_lines.setData(pos=np.array([
            [xmin, ymin, 0], [xmax, ymin, 0], [xmin, ymin, 0], [xmin, ymax, 0],
            [xmin, ymin, -zmax], [xmin, ymin, -zmin]], dtype=float))
        self.z_axes_item.setData(pos=fixed_z_axis_segments(machine.bed).reshape(-1, 3))
        self._fixed_frame_key = key

    def set_machine_parts(self, registry):
        """Registry whose parts (VIEW_PARTS) are drawn; None draws none."""
        self.machine_parts = registry
        self._last_beam_key = None
        self._last_parts_key = None

    def invalidate_geometry(self):
        self._mesh_cache.clear()
        self._path_cache.clear()
        self._last_mesh_key = None
        self._last_active_key = None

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

    def _mesh_preview(self, mesh, scale):
        if mesh is None:
            return np.empty((0, 3, 3))
        key = (id(mesh), float(scale))
        if key not in self._mesh_cache:
            vertices = self._local_points(mesh.vertices, mesh, scale)
            faces = np.asarray(mesh.faces, dtype=int)
            count = min(len(faces), self.PREVIEW_TRIANGLE_LIMIT)
            indexes = np.linspace(0, len(faces) - 1, count, dtype=int)
            self._mesh_cache[key] = vertices[faces[indexes]]
        return self._mesh_cache[key]

    def _perimeter_points(self, mesh, segments, scale):
        if mesh is None or not segments:
            return np.empty((0, 3))
        key = (id(mesh), id(segments), float(scale))
        if key not in self._path_cache:
            perimeter = []
            for segment in segments:
                if not segment.points:
                    continue
                motion_type = str(getattr(segment, 'motion_type', '')).upper()
                if motion_type == 'PERIMETER' or segment.kind == 'external_perimeter':
                    perimeter.append(self._local_points(
                        [[point.x, point.y, point.z] for point in segment.points],
                        mesh, scale))
            self._path_cache[key] = np.vstack(perimeter) if perimeter else np.empty((0, 3))
        return self._path_cache[key]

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
        if self.view_name != 'Teljes gép':
            return
        key = (id(mesh), id(segments), float(mesh_scale))
        if key == self._fit_key:
            return
        self._frame_limits(
            machine_view_limits(machine, mesh, segments, mesh_scale),
            self.opts['elevation'], self.opts['azimuth'], self.VIEW_PRESETS[self.view_name][2])
        self._fit_key = key

    def _update_scene(self, machine, mesh, mesh_scale, segments, path_index,
                      csv_trace, collision_report=None, deposited_points=None,
                      support_points=None, *, active_local_point=None):
        """Only update GPU items whose source geometry has changed."""
        if machine is not self._view_machine:
            self.set_view_preset(self.view_name, machine)
        self._update_fixed_frame(machine)
        self._fit_full_scene(machine, mesh, segments, mesh_scale)
        bed = machine.bed
        bed_key = (id(bed), *bed.motors, *bed.points.flat,
                   bed.platform_width, bed.platform_depth)
        head_key = (id(machine.head), float(machine.head.x),
                    float(machine.head.y), float(machine.head.z))
        if bed_key != self._last_bed_key:
            corners = bed.platform_corners()
            self.bed_item.setMeshData(
                vertexes=corners,
                faces=np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint32))
            leg_segments = np.asarray(bed.leg_segments(), dtype=float)
            self.legs_item.setData(pos=leg_segments.reshape(-1, 3))
            self._set_scatter(self.leg_points_item, leg_segments[:, 1])
            center = bed.reference_point_world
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

        beam_key = (id(self.machine_parts), head_key)
        if beam_key != self._last_beam_key:
            self.beam_triangles = machine_part_triangles(self.machine_parts, machine)
            self._set_mesh(self.beam_item, self.beam_triangles, None)
            self._last_beam_key = beam_key

        parts_key = (id(self.machine_parts), head_key, bed_key)
        if parts_key != self._last_parts_key:
            parts = machine_view_parts(self.machine_parts, machine)
            self.view_parts = parts
            self.unknown_parts = [c for c, p in parts.items() if p.status == UNKNOWN]
            self.part_status = part_status_text(parts)
            self.kinematic_primitives = machine_kinematic_primitives(machine)
            plate = parts.get('build_plate')
            self._set_mesh(self.plate_part_item,
                           plate.triangles if plate is not None and plate.drawn
                           else np.empty((0, 3, 3)), None)
            self.workspace_item.setData(pos=self.kinematic_primitives['workspace_outline'])
            self.head_triangles = head_part_triangles(parts)
            self._last_parts_key = parts_key
            self._last_head_key = None              # redraw the head from the parts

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
            # head cover, heater block and nozzle exactly as the collision check places them
            self._set_mesh(self.head_item,
                           self.head_triangles if len(self.head_triangles) else cone, None)
            self.nozzle_axis_item.setData(pos=np.vstack((base, top)))
            self._set_scatter(self.nozzle_item, [base])
            self._last_head_key = head_key

        mesh_key = (id(mesh), float(mesh_scale), bed_key)
        if mesh_key != self._last_mesh_key:
            self._set_mesh(self.mesh_item, self._mesh_preview(mesh, mesh_scale), bed)
            self._last_mesh_key = mesh_key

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
        active_key = (pair_key, bed_key, path_index, active_local_point)
        if active_key != self._last_active_key:
            if active_local_point is None and path_index is not None:
                full = self._perimeter_points(mesh, segments, mesh_scale)
                if 0 <= int(path_index) < len(full):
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
        self._update_scene(machine, mesh, mesh_scale, segments, path_index,
                           csv_trace, collision_report, deposited_points,
                           support_points, active_local_point=active_local_point)
        # setCameraPosition() is intentionally not called on every frame.
        self.update()

    def render_frame(self, machine, mesh=None, mesh_scale=1.0,
                     segments=None, path_index=0, csv_trace=None,
                     collision_report=None, deposited_points=None,
                     support_points=None, *, active_local_point=None):
        """Submit updated geometry for one GPU frame."""
        self.draw_machine(machine, mesh, mesh_scale, segments,
                          path_index, csv_trace, collision_report,
                          deposited_points, support_points,
                          active_local_point=active_local_point)

