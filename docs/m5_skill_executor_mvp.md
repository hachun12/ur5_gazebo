# M5 Skill Executor MVP

本文件記錄第一版 skill layer。目標是讓後續 LLM/TAMP 只輸出結構化 skill plan，不直接輸出 ROS topic、action 或 joint command。

## Packages

新增兩個 package：

```text
src/skill_library/
  config/skills/*.yaml

src/task_executor/
  scripts/execute_skill_plan.py
  examples/*.json
```

`skill_library` 是 registry。每個 skill YAML 固定包含：

```yaml
skill_id:
description:
category:
parameters:
preconditions:
effects:
motion_requirements:
ros_interfaces:
failure_modes:
recovery_policy:
```

`task_executor` 目前提供 CLI executor：

```bash
ros2 run task_executor execute_skill_plan.py <plan.json>
ros2 run task_executor execute_skill_plan.py <plan.json> --validate-only
```

## MVP Skill Support

目前可執行：

```text
observe_scene()
move(target_type=ready|object|region|pose, ...)
move_cartesian_path(target_type=object|pose|relative, ...)
open_gripper()
close_gripper()
attach_object(object)
detach_object()
verify_relation(relation, object_a, object_b)
```

## Important MVP Assumption

`pick`、`place`、`stack` 目前不是 skill id，而是由 planner recipe 展開成 primitive sequence。

Pick 流程：

```text
open_gripper
move(target_type=object, object=object, z_offset=0.16)
move_cartesian_path(target_type=object, object=object, z_offset=0.04)
close_gripper(position=0.3)
attach_object(object)
move_cartesian_path(target_type=relative, delta={x: 0, y: 0, z: 0.15})
```

`move` 對 object/region/pose 目標採用 seeded IK + joint-space OMPL：先用目前 `/joint_states` 當 IK seed 求 `gripper_tcp` 目標 pose 的 IK 解，再將這組明確 joint goal 交給 MoveIt `/move_action` 規劃。這保留避障規劃能力，同時避免純 pose-goal sampler 抽到 wrist flip / elbow branch 的怪解。`move(target_type=ready)` 則直接送 ready joint trajectory。

`move_cartesian_path` 透過 `/compute_cartesian_path` 產生直線段，再用 `/execute_trajectory` 執行。這樣接近物件、放置下探與抬升時不讓 OMPL 自由繞路。

為了保守，executor 會保留目前 `gripper_tcp` 姿態，只改 TCP 位置。這避免第一版就硬編一個可能與 URDF TCP 軸向不一致的 grasp quaternion。

注意：物件在手指中間時，不應命令 Robotiq trajectory controller 全閉到 `0.8`。Gazebo 中手指接觸方塊後 joint 無法到達全閉目標，`joint_trajectory_controller` 會回報 `PATH_TOLERANCE_VIOLATED`。MVP pick recipe 目前使用 `position=0.3` 作為抓取閉合量。

`place(...)` 目前仍是假設使用者已透過 RViz/MoveIt 或其他 skill 將已附著物件移到目標上方：

```text
detach_object
open_gripper
```

Stack recipe 內部流程：

```text
pick primitive sequence for top_object
move(target_type=object, object=bottom_object, z_offset=0.205)
move_cartesian_path(target_type=object, object=bottom_object, z_offset=0.105)
detach_object
open_gripper
verify_relation(on, top_object, bottom_object)
```

可調參數：

```text
approach_clearance:   放置點上方保留高度，預設 0.10 m
place_tcp_z_offset:   bottom_object center 到 gripper_tcp 放置高度的 z offset，預設 0.105 m
```

`place_tcp_z_offset` 和目前 sim grasp adapter 的 object-to-TCP offset 有關。若方塊放開後高度略高或碰撞下方方塊，可先從 JSON plan 微調這個值，而不是改 skill 程式。

正式 LLM/TAMP 流程不要直接輸出 `stack(...)`，而是輸出：

```text
observe_scene
open_gripper
move(target_type=object, object=top_object, z_offset=0.16)
move_cartesian_path(target_type=object, object=top_object, z_offset=0.04)
close_gripper
attach_object(top_object)
move_cartesian_path(target_type=relative, delta={x: 0, y: 0, z: 0.15})
move(target_type=object, object=bottom_object, z_offset=0.205)
move_cartesian_path(target_type=object, object=bottom_object, z_offset=0.105)
detach_object
open_gripper
verify_relation(on, top_object, bottom_object)
```

## Example

Terminal 1：啟動 Gazebo。

```bash
cd ~/workspace/ur5_gazebo
source /opt/ros/humble/setup.bash
source install/setup.bash
ros2 launch ur5_gazebo sim.launch.py
```

Terminal 2：啟動 MoveIt/RViz 或只啟動 MoveIt。Executor 會呼叫 MoveIt 的 Cartesian path 與 trajectory execution 介面。

```bash
cd ~/workspace/ur5_gazebo
source /opt/ros/humble/setup.bash
source install/setup.bash
ros2 launch ur5_moveit_config moveit_rviz.launch.py
```

Terminal 3：執行 plan。

```bash
cd ~/workspace/ur5_gazebo
source /opt/ros/humble/setup.bash
source install/setup.bash

ros2 run task_executor execute_skill_plan.py \
  install/task_executor/share/task_executor/examples/auto_pick_blue_mvp.json
```

只驗證 JSON 與 skill schema：

```bash
ros2 run task_executor execute_skill_plan.py \
  install/task_executor/share/task_executor/examples/auto_pick_blue_mvp.json \
  --validate-only
```

## Plan JSON Schema

第一版 plan 至少需要：

```json
{
  "task_id": "manual_pick_blue_mvp",
  "user_command": "pick blue block from current gripper pose",
  "plan": [
    {
      "step": 1,
      "skill": "open_gripper",
      "args": {}
    },
    {
      "step": 2,
      "skill": "pick",
      "args": {
        "object": "blue_block"
      }
    }
  ]
}
```

Validator 會檢查：

- `plan` 必須是 list。
- `step` 必須從 1 連續遞增。
- `skill` 必須存在於 `skill_library/config/skills`。
- 必填 args 必須存在。
- arg type 與 enum 必須符合 YAML schema。

## Next Step

已新增 seeded IK transit skill：

```text
move(target_type=object, object=..., z_offset=...)
move(target_type=region, region=..., tcp_z=...)
move(target_type=pose, pose={x, y, z})
move(target_type=ready)
```

已新增 Cartesian segment skills：

```text
move_cartesian_path(target_type=object, object=..., z_offset=...)
move_cartesian_path(target_type=pose, pose={x, y, z})
move_cartesian_path(target_type=relative, delta={x, y, z})
```

## Named Regions

目前 `move(target_type=region, region=..., tcp_z=...)` 先使用固定桌面區域：

```text
left_region:   x=0.35, y= 0.22
center_region: x=0.35, y= 0.00
right_region:  x=0.35, y=-0.22
front_region:  x=0.50, y= 0.00
```

`tcp_z` 預設是 `0.09`。這個值和目前抓取時 object-to-TCP offset 有關，若放置高度不準，可以在 JSON plan 裡調整。

範例：

```bash
ros2 run task_executor execute_skill_plan.py \
  install/task_executor/share/task_executor/examples/auto_pick_place_blue_left_mvp.json
```

堆疊範例目前使用 atomic sequence，不使用 `stack` shortcut：

```bash
ros2 run task_executor execute_skill_plan.py \
  install/task_executor/share/task_executor/examples/auto_stack_blue_on_green_mvp.json
```
