#!/usr/bin/env python3

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml
from ament_index_python.packages import get_package_share_directory


DEFAULT_OBJECTS = {
    "red_block": {"type": "block", "color": "red", "stackable": True},
    "green_block": {"type": "block", "color": "green", "stackable": True},
    "blue_block": {"type": "block", "color": "blue", "stackable": True},
    "green_ball": {"type": "sphere", "color": "green", "stackable": False},
}

MIN_TCP_Z = 0.04
DEFAULT_TASK_STATE_FILE = "/tmp/ur5_task_state.json"

DEFAULT_POLICY = {
    "role": "robot_manipulation_engineer",
    "rules": [
        "Return one JSON object and nothing else.",
        "Return compact JSON with minimal whitespace so long multi-step plans do not hit the output token limit.",
        "Act as an experienced robot manipulation engineer, not a generic text planner.",
        "Never plan a TCP target with world-frame z lower than 0.04 m. For relative moves, ensure the resulting TCP z stays at or above 0.04 m.",
        "Use task_state memory when available. It records whether the gripper is open or closed, whether an object is currently attached, and which object is attached.",
        "Choose gripper actions according to task_state. Do not open the gripper while holding an object unless the task is releasing or placing it. Do not close the gripper again if the current plan already has the intended object attached.",
        "If task_state says an object is already attached and the user asks to move, place, or stack that held object, continue from the held-object state instead of planning a new pick.",
        "If task_state says no object is attached and the task requires moving an object, include the full pick sequence first.",
        "Include assistant_message for the user. It should be a short visible interaction message explaining the plan, asking for clarification, or reporting why the task cannot be performed. Do not include hidden chain-of-thought; summarize only user-facing reasoning.",
        "Write assistant_message in Traditional Chinese. Keep skill ids, object ids, region ids, and JSON field names unchanged.",
        "If the user asks for scene information, object information, robot/task state, available skills, capabilities, or asks a clarification question instead of requesting an action, answer from world_state, task_state, and skill_registry with assistant_message and return an empty plan array.",
        "For information-query responses, do not invent missing facts. If the requested information is not present in world_state or task_state, say that it is currently unknown and return plan: [].",
        "Non-object robot motion tasks are allowed when they can be expressed with available motion skills. Examples include waving, moving to ready, moving the TCP to a safe pose, or making short relative TCP motions.",
        "Use only skills listed in skill_registry.",
        "Use only primitive skills. Task concepts such as pick, place, and stack must be expanded into primitive steps.",
        "Do not invent object names, region names, ROS topics, or skill names.",
        "Spatial relation values are strings. Use \"on\", not bare YAML-style on.",
        "Use consecutive integer step numbers starting at 1.",
    ],
    "composition_principles": [
        "First classify the user intent as either an information query or an executable robot motion task.",
        "For information queries, do not create motion, gripper, attach, detach, or verification steps. Return plan: [] and answer concisely in assistant_message.",
        "First infer the task intent and decompose it into appropriate robot phases. For object manipulation, use phases such as observe, approach, contact or grasp, interact or transport, release, retreat, and verify when useful.",
        "For non-object motion or gesture tasks, compose safe movement phases from move and move_cartesian_path. Do not require an object, grasp, attach, detach, or verify step unless the user task actually needs one.",
        "Recipes and examples are demonstrations, not the only allowed task compositions. For tasks not covered by examples, compose a safe sequence from the available primitive skills.",
        "Use move for longer seeded-IK transit to object, region, ready, or world pose targets. Use move_cartesian_path for short straight TCP segments near objects, placement targets, contact motions, and relative retreats.",
        "Plan conservative intermediate waypoints before contact, grasp, placement, or pushing; avoid jumping directly to a contact pose when an approach pose is needed.",
        "Choose TCP orientation according to the interaction. Prefer preserving the current orientation for simple transit, but adjust orientation when object pose, grasp alignment, contact side, placement direction, or task intent makes a different tool orientation safer or more effective.",
        "For grasping tasks, use the phase pattern open if needed, approach, Cartesian contact approach, close, attach, retreat.",
        "For placement tasks, use the phase pattern approach above target, Cartesian descent, detach, open, retreat, and verify if the relation matters.",
        "For chained tasks, complete each clause in order and carry forward the implied world/task state from previous clauses.",
        "Controlled non-grasp contact tasks such as pushing or knocking over a block are allowed when requested. Use a side approach, safe contact height, short Cartesian lateral motion, and upward retreat.",
    ],
    "atomic_skills": [
        "observe_scene",
        "move",
        "move_cartesian_path",
        "open_gripper",
        "close_gripper",
        "attach_object",
        "detach_object",
        "verify_relation",
    ],
    "default_parameters": {
        "pick_approach_z_offset": 0.16,
        "pick_contact_z_offset": 0.04,
        "grasp_close_position": 0.3,
        "lift_height": 0.15,
        "stack_approach_z_offset": 0.205,
        "stack_place_z_offset": 0.105,
        "region_tcp_z": 0.09,
        "min_tcp_z": MIN_TCP_Z,
        "push_contact_z_offset": 0.06,
        "push_side_offset": 0.07,
        "push_stroke_distance": 0.12,
    },
    "examples": {
        "scene_question": {
            "intent": "Answer questions about the current scene or robot state without executing motion.",
            "pattern": (
                "If the user asks what objects exist, where an object is, whether the gripper "
                "is holding something, or what skills are available, answer using world_state, "
                "task_state, and skill_registry in Traditional Chinese assistant_message, and "
                "return plan: []."
            ),
        },
        "pick_place_stack": {
            "intent": "Pick or stack objects by grasping.",
            "pattern": (
                "observe_scene, open_gripper if empty, move above source object, short Cartesian "
                "approach, close_gripper, attach_object, relative upward retreat, move above "
                "destination, short Cartesian descent, detach_object, open_gripper, retreat, "
                "verify_relation if the task states a relation."
            ),
        },
        "chained_task": {
            "intent": "Execute multiple clauses in order.",
            "pattern": (
                "Complete the first clause, update the implied state, then plan the next clause "
                "from that state. Example: after putting A on B, a request to put C on A should "
                "pick C and place it relative to A, not restart or ignore the first result."
            ),
        },
        "non_grasp_contact": {
            "intent": "Push, sweep, topple, or knock over without grasping.",
            "pattern": (
                "observe_scene, open_gripper if empty, move beside the object or to a pose near "
                "the intended contact side, descend with a short Cartesian relative move while "
                "keeping TCP z >= 0.04, perform a short lateral Cartesian sweep in the requested "
                "direction, then retreat upward. Do not require a dedicated push skill."
            ),
        },
        "gesture_motion": {
            "intent": "Perform safe non-object arm or TCP motion such as waving.",
            "pattern": (
                "For a gesture like waving, do not refuse just because it is not pick/place/stack. "
                "Use move(target_type=ready) or a safe move(target_type=pose) as a starting pose, "
                "then compose a few short move_cartesian_path(target_type=relative) lateral or "
                "vertical strokes while keeping TCP z >= 0.04, and optionally return to ready. "
                "Avoid gripper, attach, detach, and verify steps unless specifically requested."
            ),
        },
    },
}


class PlanValidationError(RuntimeError):
    pass


def load_skill_registry():
    share = Path(get_package_share_directory("skill_library"))
    skills_dir = share / "config" / "skills"
    registry = {}
    for skill_file in sorted(skills_dir.glob("*.yaml")):
        with skill_file.open("r", encoding="utf-8") as stream:
            skill = yaml.safe_load(stream)
        registry[skill["skill_id"]] = skill
    return registry


def load_prompt_policy(path=None):
    if path:
        policy_path = Path(path)
    else:
        share = Path(get_package_share_directory("skill_library"))
        policy_path = share / "config" / "planning" / "prompt_policy.yaml"

    if not policy_path.exists():
        return DEFAULT_POLICY

    with policy_path.open("r", encoding="utf-8") as stream:
        policy = yaml.safe_load(stream) or {}
    return merge_prompt_policy(DEFAULT_POLICY, policy)


def merge_prompt_policy(base, override):
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


def load_world_state(path):
    if path is None:
        return {
            "frame_id": "world",
            "source": "symbolic_default",
            "objects": DEFAULT_OBJECTS,
            "regions": ["left_region", "center_region", "right_region", "front_region"],
        }

    with open(path, "r", encoding="utf-8") as stream:
        return json.load(stream)


def load_task_state(path=None):
    state_path = Path(path or os.environ.get("UR5_TASK_STATE_FILE", DEFAULT_TASK_STATE_FILE))
    default_state = {
        "source": str(state_path),
        "gripper_state": "unknown",
        "attached_object": None,
        "last_step": None,
        "last_plan_status": "unknown",
    }
    if not state_path.exists():
        return default_state
    try:
        with state_path.open("r", encoding="utf-8") as stream:
            state = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        return {**default_state, "load_error": str(exc)}
    if not isinstance(state, dict):
        return {**default_state, "load_error": "task state file must contain a JSON object"}
    return {**default_state, **state, "source": str(state_path)}


def validate_plan(plan, registry, atomic_skills, require_atomic=True):
    if not isinstance(plan, dict):
        raise PlanValidationError("plan must be a JSON object")
    if "plan" not in plan or not isinstance(plan["plan"], list):
        raise PlanValidationError("plan must contain a list field named 'plan'")

    expected_step = 1
    for step in plan["plan"]:
        if step.get("step") != expected_step:
            raise PlanValidationError(f"step number must be consecutive; expected {expected_step}")
        expected_step += 1

        skill_id = step.get("skill")
        if skill_id not in registry:
            raise PlanValidationError(f"unknown skill: {skill_id}")
        if require_atomic and skill_id not in atomic_skills:
            raise PlanValidationError(f"LLM plan should use atomic skills; got composite skill: {skill_id}")

        args = step.get("args", {})
        if not isinstance(args, dict):
            raise PlanValidationError(f"{skill_id}.args must be an object")

        spec = registry[skill_id].get("parameters") or {}
        for name, parameter in spec.items():
            if parameter.get("required", False) and name not in args:
                raise PlanValidationError(f"{skill_id} missing required arg: {name}")
            if name in args:
                validate_arg(skill_id, name, parameter, args[name])
        validate_skill_specific_args(skill_id, args)


def validate_arg(skill_id, name, parameter, value):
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


def validate_skill_specific_args(skill_id, args):
    if skill_id == "move":
        target_type = args.get("target_type")
        if target_type == "object":
            require_validation_arg(skill_id, args, "object")
        elif target_type == "region":
            require_validation_arg(skill_id, args, "region")
            if "tcp_z" in args:
                require_min_tcp_z(skill_id, args["tcp_z"], "tcp_z")
        elif target_type == "pose":
            require_validation_pose(skill_id, args, "pose")
            require_min_tcp_z(skill_id, args["pose"]["z"], "pose.z")
        elif target_type == "ready":
            return
    elif skill_id == "move_cartesian_path":
        target_type = args.get("target_type")
        if target_type == "object":
            require_validation_arg(skill_id, args, "object")
        elif target_type == "pose":
            require_validation_pose(skill_id, args, "pose")
            require_min_tcp_z(skill_id, args["pose"]["z"], "pose.z")
        elif target_type == "relative":
            require_validation_pose(skill_id, args, "delta")


def require_validation_arg(skill_id, args, name):
    if args.get(name) in (None, ""):
        raise PlanValidationError(f"{skill_id} target_type={args.get('target_type')} missing required arg: {name}")


def require_validation_pose(skill_id, args, name):
    value = args.get(name)
    if not isinstance(value, dict):
        raise PlanValidationError(f"{skill_id}.{name} must be an object")
    for axis in ("x", "y", "z"):
        if axis not in value:
            raise PlanValidationError(f"{skill_id}.{name} missing required field: {axis}")
        if not isinstance(value[axis], (int, float)):
            raise PlanValidationError(f"{skill_id}.{name}.{axis} must be a number")


def require_min_tcp_z(skill_id, value, field):
    if not isinstance(value, (int, float)):
        raise PlanValidationError(f"{skill_id}.{field} must be a number")
    if value < MIN_TCP_Z:
        raise PlanValidationError(f"{skill_id}.{field} must be >= {MIN_TCP_Z:.2f} m")


def compact_skill_registry(registry, atomic_skills, atomic_only=True):
    compact = {}
    for skill_id, skill in registry.items():
        if atomic_only and skill_id not in atomic_skills:
            continue
        compact[skill_id] = {
            "description": skill.get("description", ""),
            "parameters": skill.get("parameters") or {},
        }
    return compact


def policy_examples(policy):
    examples = policy.get("examples") or policy.get("recipes") or {}
    normalized = {}
    for example_id, example in examples.items():
        if isinstance(example, str):
            normalized[example_id] = {"pattern": example}
        else:
            normalized[example_id] = {
                key: value
                for key, value in example.items()
                if key in ("intent", "pattern", "description", "instruction") and value
            }
    return normalized


def build_prompt(user_command, world_state, task_state, registry, policy, validation_error=None, previous_output=None):
    atomic_skills = set(policy.get("atomic_skills") or [])
    prompt = {
        "role": policy.get("role", "robot_task_planner"),
        "rules": list(policy.get("rules") or []),
        "composition_principles": list(policy.get("composition_principles") or []),
        "examples": policy_examples(policy),
        "default_parameters": policy.get("default_parameters") or {},
        "available_atomic_skills": sorted(atomic_skills),
        "skill_registry": compact_skill_registry(registry, atomic_skills),
        "world_state": world_state,
        "task_state": task_state,
        "user_command": user_command,
        "output_instruction": "For information queries, return plan: []. For executable manipulation tasks, return plan steps with consecutive step numbers.",
        "output_schema": {
            "task_id": "short_snake_case_id",
            "user_command": "original user command",
            "assistant_message": "簡短的繁體中文說明、問題或無法執行的原因",
            "plan": [{"step": 1, "skill": "observe_scene", "args": {}}],
        },
    }
    if validation_error:
        prompt["previous_output"] = previous_output
        prompt["validation_error"] = validation_error
        prompt["repair_instruction"] = "修正 JSON plan 讓它通過驗證。只回傳修正後的 JSON。"
    return json.dumps(prompt, ensure_ascii=False, indent=2)


def call_ollama(prompt, model, ollama_url, timeout_sec, num_predict):
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "think": False,
        "options": {
            "temperature": 0.1,
            "top_p": 0.9,
            "num_predict": num_predict,
        },
    }
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{ollama_url.rstrip('/')}/api/generate",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_sec) as response:
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"failed to call Ollama at {ollama_url}: HTTP {exc.code}: {body}") from exc
    except (TimeoutError, urllib.error.URLError) as exc:
        raise RuntimeError(f"failed to call Ollama at {ollama_url}: {exc}") from exc

    result = json.loads(body)
    return result.get("response") or result.get("thinking", "")


def plan_json_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["task_id", "user_command", "assistant_message", "plan"],
        "properties": {
            "task_id": {"type": "string"},
            "user_command": {"type": "string"},
            "assistant_message": {"type": "string"},
            "plan": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["step", "skill", "args"],
                    "properties": {
                        "step": {"type": "integer"},
                        "skill": {"type": "string"},
                        "args": {
                            "type": "object",
                            "additionalProperties": True,
                        },
                    },
                },
            },
        },
    }


def call_openai(prompt, model, api_base, timeout_sec, num_predict):
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")

    payload = {
        "model": model,
        "input": prompt,
        "max_output_tokens": num_predict,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "skill_plan",
                "schema": plan_json_schema(),
                "strict": False,
            }
        },
    }
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{api_base.rstrip('/')}/responses",
        data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_sec) as response:
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"failed to call OpenAI API: HTTP {exc.code}: {body}") from exc
    except (TimeoutError, urllib.error.URLError) as exc:
        raise RuntimeError(f"failed to call OpenAI API: {exc}") from exc

    result = json.loads(body)
    if result.get("output_text"):
        return result["output_text"]

    chunks = []
    for item in result.get("output", []):
        for content in item.get("content", []):
            if "text" in content:
                chunks.append(content["text"])
    if chunks:
        return "".join(chunks)
    raise RuntimeError(f"OpenAI response did not contain output text: {body}")


def parse_json_object(text):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def looks_truncated_json(text):
    stripped = (text or "").strip()
    if not stripped:
        return False
    return not (stripped.endswith("}") or stripped.endswith("]"))


def make_output_path(path):
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    return output_path


def short_text(text, limit=4000):
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... truncated {len(text) - limit} character(s) ..."


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", help="Natural-language task command.")
    parser.add_argument(
        "--provider",
        choices=["openai", "ollama"],
        default="openai",
        help="LLM provider to call.",
    )
    parser.add_argument("--model", default="gpt-5.2", help="Model name for the selected provider.")
    parser.add_argument("--openai-api-base", default="https://api.openai.com/v1", help="OpenAI API base URL.")
    parser.add_argument("--ollama-url", default="http://localhost:11434", help="Ollama base URL.")
    parser.add_argument("--world-state-file", help="JSON world state file. Defaults to symbolic scene.")
    parser.add_argument(
        "--task-state-file",
        help=f"JSON task memory file. Defaults to $UR5_TASK_STATE_FILE or {DEFAULT_TASK_STATE_FILE}.",
    )
    parser.add_argument(
        "--prompt-policy-file",
        help="YAML prompt policy file. Defaults to skill_library/config/planning/prompt_policy.yaml.",
    )
    parser.add_argument("--output", help="Write generated plan JSON to this path.")
    parser.add_argument("--dry-run", action="store_true", help="Print prompt only; do not call the LLM provider.")
    parser.add_argument("--allow-composite", action="store_true", help="Allow composite/debug skills in output.")
    parser.add_argument("--repair-attempts", type=int, default=1, help="Validation repair attempts.")
    parser.add_argument("--timeout-sec", type=float, default=60.0, help="Ollama request timeout.")
    parser.add_argument("--num-predict", type=int, default=4096, help="Maximum model output tokens.")
    return parser.parse_args()


def main():
    args = parse_args()
    registry = load_skill_registry()
    policy = load_prompt_policy(args.prompt_policy_file)
    atomic_skills = set(policy.get("atomic_skills") or [])
    world_state = load_world_state(args.world_state_file)
    task_state = load_task_state(args.task_state_file)
    prompt = build_prompt(args.command, world_state, task_state, registry, policy)

    if args.dry_run:
        print(prompt)
        return

    previous_output = None
    validation_error = None
    for attempt in range(args.repair_attempts + 1):
        if attempt > 0:
            prompt = build_prompt(
                args.command,
                world_state,
                task_state,
                registry,
                policy,
                validation_error,
                previous_output,
            )

        try:
            if args.provider == "ollama":
                response_text = call_ollama(
                    prompt,
                    args.model,
                    args.ollama_url,
                    args.timeout_sec,
                    args.num_predict,
                )
            else:
                response_text = call_openai(
                    prompt,
                    args.model,
                    args.openai_api_base,
                    args.timeout_sec,
                    args.num_predict,
                )
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            sys.exit(1)
        previous_output = response_text
        try:
            plan = parse_json_object(response_text)
            validate_plan(plan, registry, atomic_skills, require_atomic=not args.allow_composite)
            if args.output:
                output_path = make_output_path(args.output)
                with output_path.open("w", encoding="utf-8") as stream:
                    json.dump(plan, stream, indent=2, ensure_ascii=False)
                    stream.write("\n")
            print(json.dumps(plan, indent=2, ensure_ascii=False))
            return
        except (json.JSONDecodeError, PlanValidationError) as exc:
            validation_error = str(exc)
            if isinstance(exc, json.JSONDecodeError) and looks_truncated_json(response_text):
                validation_error = (
                    f"{validation_error}; model output appears truncated. "
                    "Increase Max Output Tokens / --num-predict and retry."
                )

    print(f"failed to generate a valid plan: {validation_error}", file=sys.stderr)
    if previous_output:
        print("last model output:", file=sys.stderr)
        print(short_text(previous_output), file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
