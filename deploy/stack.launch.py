from pathlib import Path
import os

from launch import LaunchDescription
from launch.actions import EmitEvent, ExecuteProcess, RegisterEventHandler
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch_ros.actions import Node


def generate_launch_description():
    root = Path(__file__).resolve().parents[1]
    profile = root / "config/station.local.yaml"
    if not profile.is_file():
        profile = root / "config/station.yaml"
    camera = Node(package="orbbec_camera", executable="orbbec_camera_node",
                  namespace="camera", name="camera", output="screen",
                  parameters=[str(root / "config/orbbec.yaml")], respawn=True, respawn_delay=3)
    app = ExecuteProcess(cmd=["/usr/bin/python3", "-m", "dobot_vision", "serve", "--config", str(profile),
                              "--socket", os.environ["RUNTIME_DIRECTORY"] + "/control.sock"],
                         cwd=str(root), output="screen")
    providers = []
    if os.environ.get("DOBOT_VISION_INTERLOCK_GPIO"):
        providers.append(ExecuteProcess(cmd=["/usr/bin/python3", "-m", "dobot_vision.interlock"],
                                        cwd=str(root), output="screen", respawn=True, respawn_delay=2))
    return LaunchDescription([
        RegisterEventHandler(OnProcessExit(target_action=app, on_exit=[
            EmitEvent(event=Shutdown(reason="Dashboard exited"))])),
        *providers, camera, app,
    ])
