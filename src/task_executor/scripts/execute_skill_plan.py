#!/usr/bin/env python3

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import rclpy
import yaml
from action_msgs.msg import GoalStatus
from ament_index_python.packages import get_package_share_directory
from control_msgs.action import FollowJointTrajectory
from gazebo_msgs.srv import GetEntityState
from geometry_msgs.msg import Pose, Quaternion
from moveit_msgs.action import ExecuteTrajectory, MoveGroup
from moveit_msgs.msg import Constraints, JointConstraint, MotionPlanRequest, OrientationConstraint, PositionConstraint
from moveit_msgs.srv import GetCartesianPath, GetPositionIK
from rcl_interfaces.srv import SetParameters
from rclpy.action import ActionClient
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.time import Time
from sensor_msgs.msg import JointState
from shape_msgs.msg import SolidPrimitive
from std_srvs.srv import Trigger
from tf2_ros import Buffer, TransformException, TransformListener
from trajectory_msgs.msg import JointTrajectoryPoint


OBJECTS = {
    "red_block": {"class": "block", "color": "red"},
    "green_block": {"class": "block", "color": "green"},
    "blue_block": {"class": "block", "color": "blue"},
    "green_ball": {"class": "ball", "color": "green"},
}

REGIONS = {
    "left_region": {"x": 0.35, "y": 0.22},
    "center_region": {"x": 0.35, "y": 0.0},
    "right_region": {"x": 0.35, "y": -0.22},
    "front_region": {"x": 0.50, "y": 0.0},
}

ARM_JOINTS = [
    "shoulder_pan_joint",
    "shoulder_lift_joint",
    "elbow_joint",
    "wrist_1_joint",
    "wrist_2_joint",
    "wrist_3_joint",
]

READY_POSE = [
    0.0,
    -math.pi / 2.0,
    math.pi / 2.0,
    -math.pi / 2.0,
    -math.pi / 2.0,
    0.0,
]

GRIPPER_JOINTS = [
    "robotiq_85_left_knuckle_joint",
    "robotiq_85_right_knuckle_joint",
    "robotiq_85_left_inner_knuckle_joint",
    "robotiq_85_right_inner_knuckle_joint",
    "robotiq_85_left_finger_tip_joint",
    "robotiq_85_right_finger_tip_joint",
]

GRIPPER_SIGNS = [1.0, 1.0, 1.0, 1.0, -1.0, -1.0]
MIN_TCP_Z = 0.04
DEFAULT_TASK_STATE_FILE = "/tmp/ur5_task_state.json"


class PlanValidationError(RuntimeError):
    pass


class SkillPlanExecutor(Node):
    def __init__(self, task_state_file=None):
        super().__init__("skill_plan_executor")
        self.registry = self.load_skill_registry()
        self.task_state_path = Path(
            task_state_file or os.environ.get("UR5_TASK_STATE_FILE", DEFAULT_TASK_STATE_FILE)
        )
        self.task_state = self.load_task_state()
        self.arm_client = ActionClient(
            self,
            FollowJointTrajectory,
            "/ur5_arm_controller/follow_joint_trajectory",
        )
        self.gripper_client = ActionClient(
            self,
            FollowJointTrajectory,
            "/robotiq_gripper_controller/follow_joint_trajectory",
        )
        self.move_group_client = ActionClient(self, MoveGroup, "/move_action")
        self.execute_trajectory_client = ActionClient(
            self,
            ExecuteTrajectory,
            "/execute_trajectory",
        )
        self.get_entity_client = self.create_client(GetEntityState, "/gazebo/get_entity_state")
        self.cartesian_path_client = self.create_client(GetCartesianPath, "/compute_cartesian_path")
        self.compute_ik_client = self.create_client(GetPositionIK, "/compute_ik")
        self.latest_joint_state = None
        self.create_subscription(JointState, "/joint_states", self.on_joint_state, 10)
        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)

    def on_joint_state(self, msg):
        if msg.name:
            self.latest_joint_state = msg

    def load_skill_registry(self):
        share = Path(get_package_share_directory("skill_library"))
        skills_dir = share / "config" / "skills"
        registry = {}
        for skill_file in sorted(skills_dir.glob("*.yaml")):
            with skill_file.open("r", encoding="utf-8") as stream:
                skill = yaml.safe_load(stream)
            registry[skill["skill_id"]] = skill
        return registry

    def validate_plan(self, plan):
        if "plan" not in plan or not isinstance(plan["plan"], list):
            raise PlanValidationError("plan must contain a list field named 'plan'")

        expected_step = 1
        for step in plan["plan"]:
            if step.get("step") != expected_step:
                raise PlanValidationError(f"step number must be consecutive; expected {expected_step}")
            expected_step += 1

            skill_id = step.get("skill")
            if skill_id not in self.registry:
                raise PlanValidationError(f"unknown skill: {skill_id}")

            args = step.get("args", {})
            if not isinstance(args, dict):
                raise PlanValidationError(f"{skill_id}.args must be an object")

            spec = self.registry[skill_id].get("parameters") or {}
            for name, parameter in spec.items():
                if parameter.get("required", False) and name not in args:
                    raise PlanValidationError(f"{skill_id} missing required arg: {name}")
                if name in args:
                    self.validate_arg(skill_id, name, parameter, args[name])
            self.validate_skill_specific_args(skill_id, args)

        return True

    def validate_arg(self, skill_id, name, parameter, value):
        expected_type = parameter.get("type")
        if expected_type == "string" and not isinstance(value, str):
            raise PlanValidationError(f"{skill_id}.{name} must be a string")
        if expected_type == "number" and not isinstance(value, (int, float)):
            raise PlanValidationError(f"{skill_id}.{name} must be a number")
        if expected_type == "object" and not isinstance(value, dict):
            raise PlanValidationError(f"{skill_id}.{name} must be an object")

        allowed = parameter.get("enum")
        if allowed and value not in allowed:
            raise PlanValidationError(f"{skill_id}.{name} must be one of {allowed}")

    def validate_skill_specific_args(self, skill_id, args):
        if skill_id == "move":
            self.require_validation_orientation_args(skill_id, args)
            target_type = args.get("target_type")
            if target_type == "object":
                self.require_validation_arg(skill_id, args, "object")
            elif target_type == "region":
                self.require_validation_arg(skill_id, args, "region")
                if "tcp_z" in args:
                    self.require_min_tcp_z(skill_id, args["tcp_z"], "tcp_z")
            elif target_type == "pose":
                self.require_validation_pose(skill_id, args, "pose")
                self.require_min_tcp_z(skill_id, args["pose"]["z"], "pose.z")
            elif target_type == "ready":
                return
        elif skill_id == "move_cartesian_path":
            self.require_validation_orientation_args(skill_id, args)
            target_type = args.get("target_type")
            if target_type == "object":
                self.require_validation_arg(skill_id, args, "object")
            elif target_type == "pose":
                self.require_validation_pose(skill_id, args, "pose")
                self.require_min_tcp_z(skill_id, args["pose"]["z"], "pose.z")
            elif target_type == "relative":
                self.require_validation_pose(skill_id, args, "delta")

    def require_validation_arg(self, skill_id, args, name):
        if args.get(name) in (None, ""):
            raise PlanValidationError(f"{skill_id} target_type={args.get('target_type')} missing required arg: {name}")

    def require_validation_pose(self, skill_id, args, name):
        value = args.get(name)
        if not isinstance(value, dict):
            raise PlanValidationError(f"{skill_id}.{name} must be an object")
        for axis in ("x", "y", "z"):
            if axis not in value:
                raise PlanValidationError(f"{skill_id}.{name} missing required field: {axis}")
            if not isinstance(value[axis], (int, float)):
                raise PlanValidationError(f"{skill_id}.{name}.{axis} must be a number")
        if "orientation" in value:
            self.require_validation_orientation(skill_id, value["orientation"], f"{name}.orientation")

    def require_validation_orientation_args(self, skill_id, args):
        if "orientation" in args:
            self.require_validation_orientation(skill_id, args["orientation"], "orientation")
        source = args.get("orientation_source")
        if source is not None and source not in ("current", "object"):
            raise PlanValidationError(f"{skill_id}.orientation_source must be one of ['current', 'object']")
        if source == "object" and args.get("target_type") != "object":
            raise PlanValidationError(f"{skill_id}.orientation_source=object requires target_type=object")

    def require_validation_orientation(self, skill_id, value, field):
        if not isinstance(value, dict):
            raise PlanValidationError(f"{skill_id}.{field} must be an object")
        alternatives = (
            ("x", "y", "z", "w"),
            ("qx", "qy", "qz", "qw"),
            ("a", "b", "c"),
            ("roll", "pitch", "yaw"),
            ("a_deg", "b_deg", "c_deg"),
            ("roll_deg", "pitch_deg", "yaw_deg"),
        )
        if not any(all(name in value for name in names) for names in alternatives):
            raise PlanValidationError(
                f"{skill_id}.{field} requires x/y/z/w, qx/qy/qz/qw, "
                "a/b/c, roll/pitch/yaw, a_deg/b_deg/c_deg, or roll_deg/pitch_deg/yaw_deg"
            )
        for names in alternatives:
            if all(name in value for name in names):
                for name in names:
                    if not isinstance(value[name], (int, float)):
                        raise PlanValidationError(f"{skill_id}.{field}.{name} must be a number")
                return

    def require_min_tcp_z(self, skill_id, value, field):
        if not isinstance(value, (int, float)):
            raise PlanValidationError(f"{skill_id}.{field} must be a number")
        if value < MIN_TCP_Z:
            raise PlanValidationError(f"{skill_id}.{field} must be >= {MIN_TCP_Z:.2f} m")

    def execute_plan(self, plan):
        self.validate_plan(plan)
        self.get_logger().info(f"validated {len(plan['plan'])} skill step(s)")
        self.task_state["last_plan_status"] = "running"
        self.save_task_state()

        for step in plan["plan"]:
            skill_id = step["skill"]
            args = step.get("args", {})
            self.get_logger().info(f"step {step['step']}: {skill_id} {json.dumps(args)}")
            handler = getattr(self, f"skill_{skill_id}", None)
            if handler is None:
                raise RuntimeError(f"{skill_id} is registered but not implemented in this executor")
            handler(args)
            self.remember_step(step)

        self.task_state["last_plan_status"] = "succeeded"
        self.task_state["last_error"] = ""
        self.save_task_state()
        self.get_logger().info("skill plan succeeded")

    def default_task_state(self):
        return {
            "schema_version": 1,
            "source": str(self.task_state_path),
            "gripper_state": "unknown",
            "attached_object": None,
            "last_step": None,
            "last_plan_status": "unknown",
            "last_error": "",
        }

    def load_task_state(self):
        default_state = self.default_task_state()
        if not self.task_state_path.exists():
            return default_state
        try:
            with self.task_state_path.open("r", encoding="utf-8") as stream:
                state = json.load(stream)
        except (OSError, json.JSONDecodeError) as exc:
            return {**default_state, "last_error": f"failed to load task state: {exc}"}
        if not isinstance(state, dict):
            return {**default_state, "last_error": "task state file must contain a JSON object"}
        return {**default_state, **state, "source": str(self.task_state_path)}

    def save_task_state(self):
        self.task_state["updated_at_unix"] = round(time.time(), 3)
        self.task_state["source"] = str(self.task_state_path)
        self.task_state_path.parent.mkdir(parents=True, exist_ok=True)
        with self.task_state_path.open("w", encoding="utf-8") as stream:
            json.dump(self.task_state, stream, ensure_ascii=False, indent=2)
            stream.write("\n")

    def remember_step(self, step):
        self.task_state["last_step"] = {
            "step": step.get("step"),
            "skill": step.get("skill"),
            "args": step.get("args", {}),
        }
        self.task_state["last_plan_status"] = "running"
        self.try_remember_tcp_pose()
        self.save_task_state()

    def remember_plan_failure(self, error):
        self.task_state["last_plan_status"] = "failed"
        self.task_state["last_error"] = str(error)
        self.save_task_state()

    def try_remember_tcp_pose(self):
        try:
            pose = self.get_tcp_pose()
        except RuntimeError:
            return
        self.task_state["tcp_pose"] = {
            "frame_id": "world",
            "x": round(pose.position.x, 4),
            "y": round(pose.position.y, 4),
            "z": round(pose.position.z, 4),
            "qx": round(pose.orientation.x, 5),
            "qy": round(pose.orientation.y, 5),
            "qz": round(pose.orientation.z, 5),
            "qw": round(pose.orientation.w, 5),
        }

    def skill_observe_scene(self, args):
        del args
        state = {}
        for name, metadata in OBJECTS.items():
            pose = self.get_entity_pose(name)
            state[name] = {
                **metadata,
                "pose": {
                    "x": round(pose.position.x, 4),
                    "y": round(pose.position.y, 4),
                    "z": round(pose.position.z, 4),
                },
            }
        self.task_state["last_observed_objects"] = state
        self.get_logger().info(json.dumps({"objects": state}, ensure_ascii=False))

    def skill_move(self, args):
        target_type = args["target_type"]
        tolerance = float(args.get("position_tolerance", 0.015))

        if target_type == "ready":
            self.send_trajectory(
                self.arm_client,
                ARM_JOINTS,
                READY_POSE,
                duration_sec=4,
                label="move(ready)",
            )
            return

        if target_type == "object":
            object_name = self.required_arg(args, "object", "move target_type=object")
            object_pose = self.get_entity_pose(object_name)
            z_offset = float(args.get("z_offset", 0.16))
            x = object_pose.position.x
            y = object_pose.position.y
            z = object_pose.position.z + z_offset
            orientation = self.resolve_target_orientation(args, object_pose=object_pose)
            label = f"move(object={object_name})"
        elif target_type == "region":
            region = self.required_arg(args, "region", "move target_type=region")
            if region not in REGIONS:
                raise RuntimeError(f"unknown region: {region}")
            target = REGIONS[region]
            x = target["x"]
            y = target["y"]
            z = float(args.get("tcp_z", args.get("z_offset", 0.09)))
            orientation = self.resolve_target_orientation(args)
            label = f"move(region={region})"
            tolerance = float(args.get("position_tolerance", 0.02))
        elif target_type == "pose":
            pose = self.required_pose(args, "pose", "move target_type=pose")
            x = pose["x"]
            y = pose["y"]
            z = pose["z"]
            orientation = self.resolve_target_orientation(args, pose)
            label = "move(pose)"
        else:
            raise RuntimeError(f"unsupported move target_type: {target_type}")

        self.move_tcp_seeded_ik_joint_goal(
            x,
            y,
            z,
            orientation=orientation,
            label=label,
            position_tolerance=tolerance,
        )

    def skill_open_gripper(self, args):
        del args
        self.command_gripper(0.0, "open_gripper")
        self.task_state["gripper_state"] = "open"

    def skill_close_gripper(self, args):
        position = float(args.get("position", 0.8))
        self.command_gripper(position, "close_gripper")
        self.task_state["gripper_state"] = "closed"
        self.task_state["last_gripper_position"] = position

    def skill_attach_object(self, args):
        self.attach_object(args["object"])
        self.task_state["attached_object"] = args["object"]
        self.task_state["gripper_state"] = "closed"

    def skill_detach_object(self, args):
        del args
        self.trigger("/sim_grasp_adapter/detach")
        self.task_state["attached_object"] = None

    def skill_move_cartesian_path(self, args):
        target_type = args["target_type"]
        tolerance = float(args.get("position_tolerance", 0.015))

        if target_type == "object":
            object_name = self.required_arg(args, "object", "move_cartesian_path target_type=object")
            object_pose = self.get_entity_pose(object_name)
            z_offset = float(args.get("z_offset", 0.04))
            x = object_pose.position.x
            y = object_pose.position.y
            z = object_pose.position.z + z_offset
            orientation = self.resolve_target_orientation(args, object_pose=object_pose)
            label = f"move_cartesian_path(object={object_name})"
            tolerance = float(args.get("position_tolerance", 0.012))
        elif target_type == "pose":
            pose = self.required_pose(args, "pose", "move_cartesian_path target_type=pose")
            x = pose["x"]
            y = pose["y"]
            z = pose["z"]
            orientation = self.resolve_target_orientation(args, pose)
            label = "move_cartesian_path(pose)"
        elif target_type == "relative":
            delta = self.required_pose(args, "delta", "move_cartesian_path target_type=relative", default_zero=True)
            tcp_pose = self.get_tcp_pose()
            x = tcp_pose.position.x + delta["x"]
            y = tcp_pose.position.y + delta["y"]
            z = tcp_pose.position.z + delta["z"]
            orientation = self.resolve_target_orientation(args, delta)
            label = f"move_cartesian_path(relative={delta})"
        else:
            raise RuntimeError(f"unsupported move_cartesian_path target_type: {target_type}")

        self.move_tcp_cartesian_to_pose(
            x,
            y,
            z,
            orientation=orientation,
            label=label,
            position_tolerance=tolerance,
        )

    def skill_verify_relation(self, args):
        relation = args["relation"]
        pose_a = self.get_entity_pose(args["object_a"])
        pose_b = self.get_entity_pose(args["object_b"])

        tolerance = 0.075
        if relation == "on":
            ok = abs(pose_a.position.x - pose_b.position.x) < tolerance
            ok = ok and abs(pose_a.position.y - pose_b.position.y) < tolerance
            ok = ok and pose_a.position.z > pose_b.position.z + 0.035
        elif relation == "left_of":
            ok = pose_a.position.y > pose_b.position.y + tolerance
        elif relation == "right_of":
            ok = pose_a.position.y < pose_b.position.y - tolerance
        elif relation == "in_front_of":
            ok = pose_a.position.x > pose_b.position.x + tolerance
        elif relation == "behind":
            ok = pose_a.position.x < pose_b.position.x - tolerance
        else:
            raise RuntimeError(f"unsupported relation: {relation}")

        if not ok:
            raise RuntimeError(
                f"relation check failed: {args['object_a']} {relation} {args['object_b']}"
            )
        self.get_logger().info(
            f"relation verified: {args['object_a']} {relation} {args['object_b']}"
        )

    def required_arg(self, args, name, context):
        value = args.get(name)
        if value is None or value == "":
            raise RuntimeError(f"{context} requires arg: {name}")
        return value

    def required_pose(self, args, name, context, default_zero=False):
        value = args.get(name)
        if not isinstance(value, dict):
            raise RuntimeError(f"{context} requires object arg: {name}")
        pose = {}
        for axis in ("x", "y", "z"):
            if axis not in value:
                if default_zero:
                    pose[axis] = 0.0
                    continue
                raise RuntimeError(f"{context}.{name} requires number field: {axis}")
            pose[axis] = float(value[axis])
        if "orientation" in value:
            pose["orientation"] = value["orientation"]
        return pose

    def resolve_target_orientation(self, args, pose=None, object_pose=None):
        orientation = args.get("orientation")
        if orientation is None and isinstance(pose, dict):
            orientation = pose.get("orientation")
        if orientation is not None:
            return self.parse_orientation(orientation)

        source = args.get("orientation_source", "current")
        if source == "object":
            if object_pose is None:
                raise RuntimeError("orientation_source=object requires an object target")
            return object_pose.orientation
        if source not in ("current", "", None):
            raise RuntimeError(f"unsupported orientation_source: {source}")
        return self.get_tcp_pose().orientation

    def parse_orientation(self, value):
        if not isinstance(value, dict):
            raise RuntimeError("orientation must be an object")
        if all(field in value for field in ("x", "y", "z", "w")):
            return self.normalized_quaternion(value["x"], value["y"], value["z"], value["w"])
        if all(field in value for field in ("qx", "qy", "qz", "qw")):
            return self.normalized_quaternion(value["qx"], value["qy"], value["qz"], value["qw"])
        if all(field in value for field in ("a", "b", "c")):
            return self.euler_xyz_to_quaternion(value["a"], value["b"], value["c"])
        if all(field in value for field in ("roll", "pitch", "yaw")):
            return self.euler_xyz_to_quaternion(value["roll"], value["pitch"], value["yaw"])
        if all(field in value for field in ("a_deg", "b_deg", "c_deg")):
            return self.euler_xyz_to_quaternion(
                math.radians(value["a_deg"]),
                math.radians(value["b_deg"]),
                math.radians(value["c_deg"]),
            )
        if all(field in value for field in ("roll_deg", "pitch_deg", "yaw_deg")):
            return self.euler_xyz_to_quaternion(
                math.radians(value["roll_deg"]),
                math.radians(value["pitch_deg"]),
                math.radians(value["yaw_deg"]),
            )
        raise RuntimeError(
            "orientation requires quaternion x/y/z/w or qx/qy/qz/qw, "
            "or Euler a/b/c, roll/pitch/yaw, a_deg/b_deg/c_deg, or roll_deg/pitch_deg/yaw_deg"
        )

    def normalized_quaternion(self, x, y, z, w):
        qx = float(x)
        qy = float(y)
        qz = float(z)
        qw = float(w)
        norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
        if norm <= 1e-9:
            raise RuntimeError("orientation quaternion norm must be non-zero")
        q = Quaternion()
        q.x = qx / norm
        q.y = qy / norm
        q.z = qz / norm
        q.w = qw / norm
        return q

    def euler_xyz_to_quaternion(self, roll, pitch, yaw):
        cr = math.cos(float(roll) * 0.5)
        sr = math.sin(float(roll) * 0.5)
        cp = math.cos(float(pitch) * 0.5)
        sp = math.sin(float(pitch) * 0.5)
        cy = math.cos(float(yaw) * 0.5)
        sy = math.sin(float(yaw) * 0.5)
        return self.normalized_quaternion(
            sr * cp * cy - cr * sp * sy,
            cr * sp * cy + sr * cp * sy,
            cr * cp * sy - sr * sp * cy,
            cr * cp * cy + sr * sp * sy,
        )

    def move_tcp_to_pose(self, x, y, z, label, position_tolerance=0.015, orientation=None):
        self.require_runtime_tcp_z(z, label)
        target = Pose()
        target.position.x = x
        target.position.y = y
        target.position.z = z
        target.orientation = orientation or self.get_tcp_pose().orientation

        self.get_logger().info(
            f"{label}: MoveGroupInterface target gripper_tcp "
            f"x={x:.3f} y={y:.3f} z={z:.3f} "
            f"qx={target.orientation.x:.4f} qy={target.orientation.y:.4f} "
            f"qz={target.orientation.z:.4f} qw={target.orientation.w:.4f}"
        )
        self.call_move_to_pose(target, label)

    def move_tcp_cartesian_to_pose(self, x, y, z, label, position_tolerance=0.015, orientation=None):
        self.require_runtime_tcp_z(z, label)
        target = Pose()
        target.position.x = x
        target.position.y = y
        target.position.z = z
        target.orientation = orientation or self.get_tcp_pose().orientation

        self.get_logger().info(
            f"{label}: Cartesian target gripper_tcp "
            f"x={x:.3f} y={y:.3f} z={z:.3f} "
            f"qx={target.orientation.x:.4f} qy={target.orientation.y:.4f} "
            f"qz={target.orientation.z:.4f} qw={target.orientation.w:.4f}"
        )
        self.compute_and_execute_cartesian_path(target, label)

    def get_tcp_pose(self):
        deadline = time.monotonic() + 5.0
        last_error = None
        while rclpy.ok():
            try:
                transform = self.tf_buffer.lookup_transform(
                    "world",
                    "gripper_tcp",
                    Time(),
                    timeout=Duration(seconds=0.2),
                )
                break
            except TransformException as exc:
                last_error = exc
                rclpy.spin_once(self, timeout_sec=0.05)
                if time.monotonic() > deadline:
                    raise RuntimeError(f"failed to lookup world->gripper_tcp: {last_error}") from last_error

        pose = Pose()
        pose.position.x = transform.transform.translation.x
        pose.position.y = transform.transform.translation.y
        pose.position.z = transform.transform.translation.z
        pose.orientation = transform.transform.rotation
        return pose

    def require_runtime_tcp_z(self, z, label):
        if z < MIN_TCP_Z:
            raise RuntimeError(f"{label}: TCP target z={z:.3f} is below safety minimum {MIN_TCP_Z:.2f} m")

    def move_tcp_seeded_ik_joint_goal(self, x, y, z, label, position_tolerance=0.015, orientation=None):
        self.require_runtime_tcp_z(z, label)
        target = Pose()
        target.position.x = x
        target.position.y = y
        target.position.z = z
        target.orientation = orientation or self.get_tcp_pose().orientation

        self.get_logger().info(
            f"{label}: seeded IK target gripper_tcp "
            f"x={x:.3f} y={y:.3f} z={z:.3f} "
            f"qx={target.orientation.x:.4f} qy={target.orientation.y:.4f} "
            f"qz={target.orientation.z:.4f} qw={target.orientation.w:.4f}"
        )
        joint_goal = self.compute_seeded_ik(target, label)
        current_positions = self.current_arm_positions()
        self.check_joint_goal_quality(current_positions, joint_goal, label)
        self.send_joint_goal(joint_goal, label)

    def send_move_group_goal(self, target_pose, label, position_tolerance):
        if not self.move_group_client.wait_for_server(timeout_sec=10.0):
            raise RuntimeError(f"{label}: /move_action server is not available")

        goal = MoveGroup.Goal()
        goal.request = self.make_motion_plan_request(target_pose, position_tolerance)
        goal.planning_options.plan_only = False
        goal.planning_options.look_around = False
        goal.planning_options.replan = True
        goal.planning_options.replan_attempts = 2
        goal.planning_options.replan_delay = 0.2

        future = self.move_group_client.send_goal_async(goal)
        rclpy.spin_until_future_complete(self, future)
        goal_handle = future.result()
        if not goal_handle or not goal_handle.accepted:
            raise RuntimeError(f"{label}: MoveGroup goal was rejected")

        result_future = goal_handle.get_result_async()
        rclpy.spin_until_future_complete(self, result_future)
        result = result_future.result()
        if result.status != GoalStatus.STATUS_SUCCEEDED:
            raise RuntimeError(f"{label}: MoveGroup action failed with status {result.status}")
        if result.result.error_code.val != 1:
            raise RuntimeError(
                f"{label}: MoveIt failed with error_code {result.result.error_code.val}"
            )
        final_pose = self.get_tcp_pose()
        self.get_logger().info(
            f"{label}: final gripper_tcp "
            f"x={final_pose.position.x:.3f} y={final_pose.position.y:.3f} "
            f"z={final_pose.position.z:.3f} "
            f"qx={final_pose.orientation.x:.4f} qy={final_pose.orientation.y:.4f} "
            f"qz={final_pose.orientation.z:.4f} qw={final_pose.orientation.w:.4f}"
        )

    def compute_seeded_ik(self, target_pose, label):
        if not self.compute_ik_client.wait_for_service(timeout_sec=10.0):
            raise RuntimeError(f"{label}: /compute_ik service is not available")

        current_joint_state = self.get_current_joint_state()
        request = GetPositionIK.Request()
        request.ik_request.group_name = "ur_manipulator"
        request.ik_request.robot_state.joint_state = current_joint_state
        request.ik_request.avoid_collisions = False
        request.ik_request.ik_link_name = "gripper_tcp"
        request.ik_request.pose_stamped.header.frame_id = "world"
        request.ik_request.pose_stamped.pose = target_pose
        request.ik_request.timeout.sec = 1

        future = self.compute_ik_client.call_async(request)
        rclpy.spin_until_future_complete(self, future)
        response = future.result()
        if response is None:
            raise RuntimeError(f"{label}: compute_ik returned no response")
        if response.error_code.val != 1:
            raise RuntimeError(f"{label}: compute_ik failed with error_code {response.error_code.val}")

        solution = {}
        for name, position in zip(response.solution.joint_state.name, response.solution.joint_state.position):
            if name in ARM_JOINTS:
                solution[name] = position
        missing = [joint for joint in ARM_JOINTS if joint not in solution]
        if missing:
            raise RuntimeError(f"{label}: IK solution missing joints: {missing}")

        self.get_logger().info(
            f"{label}: seeded IK joint goal "
            + json.dumps({joint: round(solution[joint], 4) for joint in ARM_JOINTS})
        )
        return solution

    def get_current_joint_state(self):
        deadline = self.get_clock().now() + Duration(seconds=5.0)
        while rclpy.ok() and self.latest_joint_state is None:
            rclpy.spin_once(self, timeout_sec=0.05)
            if self.get_clock().now() > deadline:
                raise RuntimeError("timed out waiting for /joint_states")
        return self.latest_joint_state

    def current_arm_positions(self):
        joint_state = self.get_current_joint_state()
        positions = dict(zip(joint_state.name, joint_state.position))
        missing = [joint for joint in ARM_JOINTS if joint not in positions]
        if missing:
            raise RuntimeError(f"/joint_states missing arm joints: {missing}")
        return {joint: positions[joint] for joint in ARM_JOINTS}

    def check_joint_goal_quality(self, current_positions, joint_goal, label):
        deltas = {
            joint: abs(self.shortest_angular_distance(current_positions[joint], joint_goal[joint]))
            for joint in ARM_JOINTS
        }
        self.get_logger().info(
            f"{label}: joint deltas "
            + json.dumps({joint: round(deltas[joint], 4) for joint in ARM_JOINTS})
        )
        max_delta = max(deltas.values())
        if max_delta > 2.8:
            raise RuntimeError(
                f"{label}: IK goal rejected by quality gate; max joint delta {max_delta:.3f} rad"
            )

    @staticmethod
    def shortest_angular_distance(a, b):
        return math.atan2(math.sin(b - a), math.cos(b - a))

    def send_joint_goal(self, joint_goal, label):
        if not self.move_group_client.wait_for_server(timeout_sec=10.0):
            raise RuntimeError(f"{label}: /move_action server is not available")

        goal = MoveGroup.Goal()
        goal.request = self.make_joint_goal_motion_plan_request(joint_goal)
        goal.planning_options.plan_only = False
        goal.planning_options.look_around = False
        goal.planning_options.replan = True
        goal.planning_options.replan_attempts = 2
        goal.planning_options.replan_delay = 0.2

        future = self.move_group_client.send_goal_async(goal)
        rclpy.spin_until_future_complete(self, future)
        goal_handle = future.result()
        if not goal_handle or not goal_handle.accepted:
            raise RuntimeError(f"{label}: joint-goal MoveGroup goal was rejected")

        result_future = goal_handle.get_result_async()
        rclpy.spin_until_future_complete(self, result_future)
        result = result_future.result()
        if result.status != GoalStatus.STATUS_SUCCEEDED:
            raise RuntimeError(f"{label}: joint-goal MoveGroup action failed with status {result.status}")
        if result.result.error_code.val != 1:
            raise RuntimeError(
                f"{label}: joint-goal MoveIt failed with error_code {result.result.error_code.val}"
            )

        final_pose = self.get_tcp_pose()
        self.get_logger().info(
            f"{label}: final gripper_tcp "
            f"x={final_pose.position.x:.3f} y={final_pose.position.y:.3f} "
            f"z={final_pose.position.z:.3f} "
            f"qx={final_pose.orientation.x:.4f} qy={final_pose.orientation.y:.4f} "
            f"qz={final_pose.orientation.z:.4f} qw={final_pose.orientation.w:.4f}"
        )

    def make_joint_goal_motion_plan_request(self, joint_goal):
        request = MotionPlanRequest()
        request.group_name = "ur_manipulator"
        request.start_state.joint_state = self.get_current_joint_state()
        request.num_planning_attempts = 10
        request.allowed_planning_time = 5.0
        request.max_velocity_scaling_factor = 0.25
        request.max_acceleration_scaling_factor = 0.25
        request.workspace_parameters.header.frame_id = "world"
        request.workspace_parameters.min_corner.x = -1.0
        request.workspace_parameters.min_corner.y = -1.0
        request.workspace_parameters.min_corner.z = -0.1
        request.workspace_parameters.max_corner.x = 1.0
        request.workspace_parameters.max_corner.y = 1.0
        request.workspace_parameters.max_corner.z = 1.4

        constraints = Constraints()
        constraints.name = "seeded_ik_joint_goal"
        for joint in ARM_JOINTS:
            joint_constraint = JointConstraint()
            joint_constraint.joint_name = joint
            joint_constraint.position = joint_goal[joint]
            joint_constraint.tolerance_above = 0.01
            joint_constraint.tolerance_below = 0.01
            joint_constraint.weight = 1.0
            constraints.joint_constraints.append(joint_constraint)
        request.goal_constraints.append(constraints)
        return request

    def compute_and_execute_cartesian_path(self, target_pose, label):
        if not self.cartesian_path_client.wait_for_service(timeout_sec=10.0):
            raise RuntimeError(f"{label}: /compute_cartesian_path service is not available")

        request = GetCartesianPath.Request()
        request.header.frame_id = "world"
        request.start_state.is_diff = True
        request.group_name = "ur_manipulator"
        request.link_name = "gripper_tcp"
        request.waypoints = [target_pose]
        request.max_step = 0.005
        request.jump_threshold = 0.0
        request.avoid_collisions = False

        future = self.cartesian_path_client.call_async(request)
        rclpy.spin_until_future_complete(self, future)
        response = future.result()
        if response is None:
            raise RuntimeError(f"{label}: compute_cartesian_path returned no response")
        if response.error_code.val != 1:
            raise RuntimeError(
                f"{label}: compute_cartesian_path failed with error_code {response.error_code.val}"
            )
        if response.fraction < 0.95:
            raise RuntimeError(f"{label}: Cartesian path fraction only {response.fraction:.3f}")

        self.execute_trajectory(response.solution, label)
        final_pose = self.get_tcp_pose()
        self.get_logger().info(
            f"{label}: final gripper_tcp "
            f"x={final_pose.position.x:.3f} y={final_pose.position.y:.3f} "
            f"z={final_pose.position.z:.3f} "
            f"qx={final_pose.orientation.x:.4f} qy={final_pose.orientation.y:.4f} "
            f"qz={final_pose.orientation.z:.4f} qw={final_pose.orientation.w:.4f}"
        )

    def execute_trajectory(self, trajectory, label):
        if not self.execute_trajectory_client.wait_for_server(timeout_sec=10.0):
            raise RuntimeError(f"{label}: /execute_trajectory action server is not available")

        goal = ExecuteTrajectory.Goal()
        goal.trajectory = trajectory
        future = self.execute_trajectory_client.send_goal_async(goal)
        rclpy.spin_until_future_complete(self, future)
        goal_handle = future.result()
        if not goal_handle or not goal_handle.accepted:
            raise RuntimeError(f"{label}: ExecuteTrajectory goal was rejected")

        result_future = goal_handle.get_result_async()
        rclpy.spin_until_future_complete(self, result_future)
        result = result_future.result()
        if result.status != GoalStatus.STATUS_SUCCEEDED:
            raise RuntimeError(f"{label}: ExecuteTrajectory failed with status {result.status}")
        if result.result.error_code.val != 1:
            raise RuntimeError(
                f"{label}: ExecuteTrajectory failed with error_code {result.result.error_code.val}"
            )

    def make_motion_plan_request(self, target_pose, position_tolerance):
        request = MotionPlanRequest()
        request.group_name = "ur_manipulator"
        request.start_state.is_diff = True
        request.num_planning_attempts = 10
        request.allowed_planning_time = 5.0
        request.max_velocity_scaling_factor = 0.25
        request.max_acceleration_scaling_factor = 0.25
        request.workspace_parameters.header.frame_id = "world"
        request.workspace_parameters.min_corner.x = -1.0
        request.workspace_parameters.min_corner.y = -1.0
        request.workspace_parameters.min_corner.z = -0.1
        request.workspace_parameters.max_corner.x = 1.0
        request.workspace_parameters.max_corner.y = 1.0
        request.workspace_parameters.max_corner.z = 1.4
        request.goal_constraints.append(self.make_pose_constraints(target_pose, position_tolerance))
        return request

    def make_pose_constraints(self, target_pose, position_tolerance):
        constraints = Constraints()
        constraints.name = "gripper_tcp_pose_goal"

        sphere = SolidPrimitive()
        sphere.type = SolidPrimitive.SPHERE
        sphere.dimensions = [position_tolerance]

        position_constraint = PositionConstraint()
        position_constraint.header.frame_id = "world"
        position_constraint.link_name = "gripper_tcp"
        position_constraint.constraint_region.primitives.append(sphere)
        position_constraint.constraint_region.primitive_poses.append(target_pose)
        position_constraint.weight = 1.0

        orientation_constraint = self.make_orientation_constraint(
            target_pose,
            tolerance=0.03,
            weight=1.0,
        )

        constraints.position_constraints.append(position_constraint)
        constraints.orientation_constraints.append(orientation_constraint)
        return constraints

    def make_orientation_constraint(self, target_pose, tolerance, weight):
        orientation_constraint = OrientationConstraint()
        orientation_constraint.header.frame_id = "world"
        orientation_constraint.link_name = "gripper_tcp"
        orientation_constraint.orientation = target_pose.orientation
        orientation_constraint.absolute_x_axis_tolerance = tolerance
        orientation_constraint.absolute_y_axis_tolerance = tolerance
        orientation_constraint.absolute_z_axis_tolerance = tolerance
        orientation_constraint.parameterization = OrientationConstraint.ROTATION_VECTOR
        orientation_constraint.weight = weight
        return orientation_constraint

    def command_gripper(self, position, label):
        positions = [position * sign for sign in GRIPPER_SIGNS]
        self.send_trajectory(
            self.gripper_client,
            GRIPPER_JOINTS,
            positions,
            duration_sec=2,
            label=label,
        )

    def send_trajectory(self, client, joints, positions, duration_sec, label):
        if not client.wait_for_server(timeout_sec=10.0):
            raise RuntimeError(f"{label}: FollowJointTrajectory action server is not available")

        goal = FollowJointTrajectory.Goal()
        goal.trajectory.joint_names = joints
        point = JointTrajectoryPoint()
        point.positions = positions
        point.time_from_start.sec = duration_sec
        goal.trajectory.points.append(point)

        future = client.send_goal_async(goal)
        rclpy.spin_until_future_complete(self, future)
        goal_handle = future.result()
        if not goal_handle or not goal_handle.accepted:
            raise RuntimeError(f"{label}: trajectory goal was rejected")

        result_future = goal_handle.get_result_async()
        rclpy.spin_until_future_complete(self, result_future)
        result = result_future.result()
        if result.status != GoalStatus.STATUS_SUCCEEDED:
            raise RuntimeError(f"{label}: trajectory failed with action status {result.status}")

    def attach_object(self, object_name):
        if object_name not in OBJECTS:
            raise RuntimeError(f"unknown object: {object_name}")

        set_parameters = self.create_client(SetParameters, "/sim_grasp_adapter/set_parameters")
        if not set_parameters.wait_for_service(timeout_sec=5.0):
            raise RuntimeError("/sim_grasp_adapter/set_parameters service is not available")

        request = SetParameters.Request()
        request.parameters = [
            Parameter("target_object", Parameter.Type.STRING, object_name).to_parameter_msg()
        ]
        future = set_parameters.call_async(request)
        rclpy.spin_until_future_complete(self, future)
        result = future.result()
        if result is None or not result.results[0].successful:
            reason = "" if result is None else result.results[0].reason
            raise RuntimeError(f"failed to set target object: {reason}")

        self.trigger("/sim_grasp_adapter/attach_target")

    def trigger(self, service_name):
        client = self.create_client(Trigger, service_name)
        if not client.wait_for_service(timeout_sec=5.0):
            raise RuntimeError(f"{service_name} service is not available")
        future = client.call_async(Trigger.Request())
        rclpy.spin_until_future_complete(self, future)
        result = future.result()
        if result is None:
            raise RuntimeError(f"{service_name} returned no response")
        if not result.success:
            raise RuntimeError(f"{service_name} failed: {result.message}")
        self.get_logger().info(result.message)

    def get_entity_pose(self, name):
        if not self.get_entity_client.wait_for_service(timeout_sec=5.0):
            raise RuntimeError("/gazebo/get_entity_state service is not available")
        request = GetEntityState.Request()
        request.name = name
        request.reference_frame = "world"
        future = self.get_entity_client.call_async(request)
        rclpy.spin_until_future_complete(self, future)
        response = future.result()
        if response is None or not response.success:
            message = "no response" if response is None else "entity not found"
            raise RuntimeError(f"failed to read {name}: {message}")
        return response.state.pose


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("plan_json", help="Path to a JSON skill plan.")
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate the plan against skill_library without executing ROS actions/services.",
    )
    parser.add_argument(
        "--task-state-file",
        help=f"JSON task memory file. Defaults to $UR5_TASK_STATE_FILE or {DEFAULT_TASK_STATE_FILE}.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    with open(args.plan_json, "r", encoding="utf-8") as stream:
        plan = json.load(stream)

    rclpy.init()
    node = SkillPlanExecutor(task_state_file=args.task_state_file)
    try:
        if args.validate_only:
            node.validate_plan(plan)
            node.get_logger().info("plan validation succeeded")
        else:
            node.execute_plan(plan)
    except (PlanValidationError, RuntimeError) as exc:
        node.get_logger().error(str(exc))
        if not args.validate_only:
            node.remember_plan_failure(exc)
        node.destroy_node()
        rclpy.shutdown()
        sys.exit(1)

    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
