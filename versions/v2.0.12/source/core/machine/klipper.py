"""Export of a deliberately review-required Klipper configuration scaffold."""
from .kinematics import MachineSimulator


def render_klipper_scaffold(machine=None):
    machine = machine or MachineSimulator()
    motors = machine.bed.motors
    return f"""# FiveAxis Slicer v2.0.11 — REVIEW BEFORE USE
# CoreXY XY motion plus three independently driven bed points.
# Replace every placeholder pin and verify rotation_distance/direction.

[printer]
kinematics: corexy
max_velocity: 300
max_accel: 3000

[stepper_x]
step_pin: <X_STEP_PIN>
dir_pin: <X_DIR_PIN>
enable_pin: !<X_ENABLE_PIN>
rotation_distance: 40
endstop_pin: <X_ENDSTOP_PIN>
position_endstop: 0
position_max: 200

[stepper_y]
step_pin: <Y_STEP_PIN>
dir_pin: <Y_DIR_PIN>
enable_pin: !<Y_ENABLE_PIN>
rotation_distance: 40
endstop_pin: <Y_ENDSTOP_PIN>
position_endstop: 0
position_max: 200

[stepper_z]
step_pin: <BED_FRONT_LEFT_STEP_PIN>
dir_pin: <BED_FRONT_LEFT_DIR_PIN>
enable_pin: !<BED_FRONT_LEFT_ENABLE_PIN>
rotation_distance: 8

[stepper_z1]
step_pin: <BED_FRONT_RIGHT_STEP_PIN>
dir_pin: <BED_FRONT_RIGHT_DIR_PIN>
enable_pin: !<BED_FRONT_RIGHT_ENABLE_PIN>
rotation_distance: 8

[stepper_z2]
step_pin: <BED_REAR_STEP_PIN>
dir_pin: <BED_REAR_DIR_PIN>
enable_pin: !<BED_REAR_ENABLE_PIN>
rotation_distance: 8

# Simulator bed motor state: FL={motors[0]:.3f}, FR={motors[1]:.3f}, REAR={motors[2]:.3f}
# The three-point plane is a machine concept; add safe probing/leveling macros here.
"""
