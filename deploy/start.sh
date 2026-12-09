#!/bin/bash
set -eo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
source /opt/ros/jazzy/setup.bash
source install/camera/local_setup.bash
export ROS_LOG_DIR="$PWD/log/runtime"
exec ros2 launch "$PWD/deploy/stack.launch.py"
