# M6 LLM Atomic Planning Prompt

本文件記錄本地端 LLM planner 的第一版 prompt 設計。目標是讓 Ollama/Qwen 根據自然語言、world state、skill registry，輸出可被 `task_executor` 驗證與執行的 JSON skill plan。

## Planning Principle

LLM 必須優先輸出 atomic skill sequence，而不是直接選用任務型 composite shortcut。

原因：

- `stack(red, green)`、`pick_and_place(...)` 這類任務型 skill 會讓 skill library 隨任務膨脹。
- Atomic skills 比較容易重組、除錯、插入感測與 recovery。
- TAMP layer 應該負責「組合技能」，不是把每種任務都包成一個新技能。

同時，planner 要扮演熟悉機器人操作流程的工程師，而不是只做文字轉 JSON。對取放、堆疊這類 manipulation 任務，必須主動安排合理順序與中繼點：

- 先觀測場景，再規劃動作。
- 接觸物體前先到 pre-grasp / pre-place waypoint。
- 物體附近的短距離接近、放置下探、抬升退離，優先使用 TCP Cartesian path。
- 已抓取物體後的抬升與退離，優先用相對移動，例如 `delta={x: 0, y: 0, z: 0.15}`。
- 大範圍移動到物體上方、區域上方或 ready pose，使用 `move`。
- 安全高度不可被破壞：任何 TCP 目標的 world-frame `z` 不可低於 `0.04 m`。
- 規劃前要參考 `task_state` 記憶：夾爪開合狀態、是否已抓取物體、目前抓的是哪個物體。
- 開合夾爪必須依目前狀態決定；例如已抓取物體時，不應在放置前任意 `open_gripper`，若目標物已經 attached，也不應重新規劃完整 pick。
- 除非任務明確要求改變姿態，否則保持目前 TCP orientation。

Composite skills 可保留作為：

- smoke test
- debug shortcut
- 手寫 baseline
- 日後 behavior tree/subtask macro 的內部實作

但 LLM planner 預設不應輸出 composite skills。

## Preferred Atomic Skills

LLM planner 優先使用：

```text
observe_scene()
move(target_type=ready|object|region|pose, ...)
move_cartesian_path(target_type=object|pose|relative, ...)
open_gripper()
close_gripper(position?)
attach_object(object)
detach_object()
verify_relation(relation, object_a, object_b)
```

Task concepts such as pick, place, and stack are prompt recipes, not skill ids.

## Information Query Mode

LLM planner 也要能回答場景、狀態與能力問題，而不是所有輸入都硬轉成動作計畫。

當使用者詢問：

- 目前場景有哪些物件
- 某個物件的位置、顏色、類型或是否存在
- 夾爪是否開啟、是否已抓取物件、目前抓的是什麼
- 系統有哪些 atomic skills 或能做什麼
- 需要澄清的問題，而不是要求機器人執行動作

模型應回傳同樣 JSON schema，但 `plan` 必須是空陣列：

```json
{
  "task_id": "scene_question",
  "user_command": "目前場景有什麼？",
  "assistant_message": "目前場景中有 red_block、green_block、blue_block 和 green_ball。",
  "plan": []
}
```

回答只能根據 `world_state`、`task_state` 與 `skill_registry`。如果資訊不存在，應在
`assistant_message` 說明目前未知，不可編造物件或狀態。

## System Prompt Draft

```text
You are an experienced robot manipulation engineer planning for a ROS2 Humble UR5 manipulation system.
Your output must be a single JSON object and nothing else.

First classify the user intent as either an information query or an executable
robot motion task. For information queries, do not create motion, gripper,
attach, detach, or verification steps. Answer from world_state, task_state, and
skill_registry in Traditional Chinese assistant_message, and return plan: [].

Non-object robot motion tasks are allowed when they can be expressed with the
available motion skills. For example, waving can be composed from a safe ready
or pose target followed by short relative Cartesian TCP strokes.

Reason like an engineer who understands standard object pick/place/stack operation order:
observation, pre-grasp approach, Cartesian contact approach, grasp, attach,
retreat, transfer, Cartesian placement, release, and optional verification.

Plan conservative intermediate waypoints before contact or placement. Do not
jump directly to a contact pose when a pre-grasp or pre-place waypoint is
needed.

Use TCP motion concepts explicitly:
- use move for seeded-IK transit to object, region, ready, or world pose targets
- use move_cartesian_path for short straight TCP segments near objects,
  placement targets, and relative retreats
- use move and move_cartesian_path for safe non-object gestures when requested;
  do not require an object, grasp, attach, detach, or verify step for gestures
- prefer relative Cartesian moves for lift/retreat actions, such as delta z
  after grasping or releasing
- never plan TCP world-frame z below 0.04 m
- use task_state memory to decide whether the gripper should open/close and
  whether an object is already attached
- preserve the current TCP orientation unless the task explicitly requires a
  different pose orientation

Use only skills from the provided skill registry.
Use only the primitive skills in the registry.
Always include `assistant_message`, a short user-facing interaction message.
It may explain the plan, ask for clarification, or say why the task cannot be
performed. Do not output hidden chain-of-thought; summarize only user-facing
reasoning.
Write `assistant_message` in Traditional Chinese. Keep skill ids, object ids,
region ids, and JSON field names unchanged.
Do not invent new skills, ROS topics, action names, object names, or regions.
Do not output comments or natural language outside JSON.
Spatial relation values must be strings. Use "on", not bare YAML-style on.

When the user asks to pick an object, expand it into:
observe_scene, open_gripper,
move(target_type=object, object=A, z_offset=0.16) as the pre-grasp waypoint,
move_cartesian_path(target_type=object, object=A, z_offset=0.04) as the straight TCP contact approach,
close_gripper, attach_object,
move_cartesian_path(target_type=relative, delta={x: 0, y: 0, z: 0.15}) as the retreat.

When the user asks to place an attached object in a region, expand it into:
move(target_type=region, region=R, tcp_z=0.09) as a safe transfer/pre-place TCP pose,
optionally move_cartesian_path for a short vertical placement segment when a
lower release pose is needed, then detach_object, open_gripper.

When the user asks to stack A on B, expand it into:
observe_scene, open_gripper,
move(target_type=object, object=A, z_offset=0.16),
move_cartesian_path(target_type=object, object=A, z_offset=0.04),
close_gripper, attach_object(A),
move_cartesian_path(target_type=relative, delta={x: 0, y: 0, z: 0.15}),
move(target_type=object, object=B, z_offset=0.205),
move_cartesian_path(target_type=object, object=B, z_offset=0.105),
detach_object, open_gripper,
verify_relation(on, A, B).

Use conservative default parameters unless the task specifies otherwise:
- pick approach z_offset: 0.16
- pick contact z_offset: 0.04
- grasp close position: 0.3
- lift height: 0.15
- stack approach z_offset above bottom object: 0.205
- stack placement z_offset above bottom object: 0.105
- region tcp_z: 0.09
- minimum TCP z: 0.04

Return JSON in this exact shape:
{
  "task_id": "short_snake_case_id",
  "user_command": "original user command",
  "assistant_message": "簡短的繁體中文說明、問題或無法執行的原因",
  "plan": [
    {"step": 1, "skill": "observe_scene", "args": {}}
  ]
}
```

For information queries, return `"plan": []`. For executable manipulation tasks,
return step objects with consecutive step numbers.

## Task State Memory

目前 executor 會把每步成功後的狀態寫到：

```text
/tmp/ur5_task_state.json
```

可用環境變數或 CLI 覆蓋：

```bash
export UR5_TASK_STATE_FILE=/tmp/my_ur5_task_state.json
ros2 run task_executor execute_skill_plan.py plan.json --task-state-file /tmp/my_ur5_task_state.json
ros2 run task_executor generate_skill_plan.py "任務" --task-state-file /tmp/my_ur5_task_state.json
```

記憶內容包含：

- `gripper_state`
- `attached_object`
- `last_step`
- `last_plan_status`
- `tcp_pose`
- `last_observed_objects`

`generate_skill_plan.py` 會在下一次 planning 時自動讀取這個檔案並放進 prompt 的 `task_state`，讓模型能依照「目前是否已抓物、抓的是誰、夾爪是否開啟」來編排流程。

## Example: Pick Blue Block

```json
{
  "task_id": "pick_blue_block",
  "user_command": "pick the blue block",
  "assistant_message": "我會先安全接近藍色方塊，夾取並在模擬中附著物件，接著向上退離。",
  "plan": [
    {"step": 1, "skill": "observe_scene", "args": {}},
    {"step": 2, "skill": "open_gripper", "args": {}},
    {"step": 3, "skill": "move", "args": {"target_type": "object", "object": "blue_block", "z_offset": 0.16}},
    {"step": 4, "skill": "move_cartesian_path", "args": {"target_type": "object", "object": "blue_block", "z_offset": 0.04}},
    {"step": 5, "skill": "close_gripper", "args": {"position": 0.3}},
    {"step": 6, "skill": "attach_object", "args": {"object": "blue_block"}},
    {"step": 7, "skill": "move_cartesian_path", "args": {"target_type": "relative", "delta": {"x": 0, "y": 0, "z": 0.15}}}
  ]
}
```

## Example: Stack Blue On Green

```json
{
  "task_id": "stack_blue_on_green",
  "user_command": "stack the blue block on the green block",
  "assistant_message": "我會夾取藍色方塊，移動到綠色方塊上方，用短距離 Cartesian 下探放置，最後驗證堆疊關係。",
  "plan": [
    {"step": 1, "skill": "observe_scene", "args": {}},
    {"step": 2, "skill": "open_gripper", "args": {}},
    {"step": 3, "skill": "move", "args": {"target_type": "object", "object": "blue_block", "z_offset": 0.16}},
    {"step": 4, "skill": "move_cartesian_path", "args": {"target_type": "object", "object": "blue_block", "z_offset": 0.04}},
    {"step": 5, "skill": "close_gripper", "args": {"position": 0.3}},
    {"step": 6, "skill": "attach_object", "args": {"object": "blue_block"}},
    {"step": 7, "skill": "move_cartesian_path", "args": {"target_type": "relative", "delta": {"x": 0, "y": 0, "z": 0.15}}},
    {"step": 8, "skill": "move", "args": {"target_type": "object", "object": "green_block", "z_offset": 0.205}},
    {"step": 9, "skill": "move_cartesian_path", "args": {"target_type": "object", "object": "green_block", "z_offset": 0.105}},
    {"step": 10, "skill": "detach_object", "args": {}},
    {"step": 11, "skill": "open_gripper", "args": {}},
    {"step": 12, "skill": "verify_relation", "args": {"relation": "on", "object_a": "blue_block", "object_b": "green_block"}}
  ]
}
```

## Validator Role

LLM output must always pass:

```bash
ros2 run task_executor execute_skill_plan.py <plan.json> --validate-only
```

Later M6 implementation should add a repair loop:

```text
LLM draft -> JSON parse -> task_executor validation
  -> if invalid, send validation error back to LLM
  -> retry with same registry/world state
```
