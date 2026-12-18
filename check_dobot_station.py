#!/usr/bin/env python3
"""Read-only commissioning diagnostic. Never writes configuration or sends motion."""
import argparse, json, os, subprocess
from pathlib import Path
import yaml

from dobot_vision.interlock import EXTERNAL_SETTING, SETTING, PhysicalSafetyProvider, configured_input


def report(label, state, detail=''):
    print(f'[{state}] {label}' + (f': {detail}' if detail else ''))


def load(path):
    if not path.is_file():
        return {}
    try:
        d = yaml.safe_load(path.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, yaml.YAMLError) as e:
        report(str(path), 'ERROR', str(e))
        return {}


def live_status(root):
    try:
        p = subprocess.run(['/usr/bin/python3', '-m', 'dobot_vision', 'status'], cwd=root,
                           capture_output=True, text=True, timeout=8)
        if p.returncode:
            raise ValueError(p.stderr.strip().splitlines()[-1] if p.stderr.strip() else f"status exit {p.returncode}")
        d = json.loads(p.stdout)
        if not isinstance(d, dict) or 'station_verified' not in d:
            raise ValueError(p.stderr.strip() or str(d))
        return d
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        report('Runtime status', 'UNKNOWN', str(e))
        return None


def check_feedback(m, label, environment=None):
    path = m.get('feedback_path')
    if not isinstance(path, str) or not os.path.isabs(path):
        report(label, 'MISSING', 'No absolute feedback_path configured')
        return
    try:
        state = PhysicalSafetyProvider(path).read(m.get('feedback_max_age_s'), environment=environment)
        if 'vacuum' in state and type(state['vacuum']) is not bool:
            raise ValueError('Invalid vacuum feedback')
        report(label, 'PERMIT' if state['permit'] else 'OPEN',
               f'vacuum={state.get("vacuum", "not reported")}, level={state.get("level", "not reported")}. '
               'Hardware origin and safety function NOT certified by this read')
    except (OSError, ValueError, RuntimeError) as error:
        report(label, 'BLOCKED', str(error))


def check_gpio_provider(root, motion=None):
    """Inspect service settings without opening a GPIO line or changing the environment."""
    try:
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "dobot-vision"
        env = {"RUNTIME_DIRECTORY": str(runtime)}
        settings = root / "config/dashboard.env"
        if settings.is_file():
            for line in settings.read_text().splitlines():
                key, _, value = line.partition("=")
                if key in (SETTING, EXTERNAL_SETTING):
                    env[key] = value.strip()
        if motion is not None:
            check_feedback(motion, 'Draft feedback source', env)
        gpio = configured_input(env)
        if gpio:
            chip, offset, active, path = gpio
            report('GPIO interlock mapping', 'CONFIGURED', f'{chip} offset={offset} permit={active}')
        elif env.get(EXTERNAL_SETTING):
            path = env[EXTERNAL_SETTING]
        else:
            report('Provider discovery', 'UNCONFIGURED', 'Check the approved profile for a dedicated source')
            return
        check_feedback({"feedback_path": str(path), "feedback_max_age_s": .25}, 'Provider publication', env)
    except (OSError, ValueError) as error:
        report('Physical safety provider', 'BLOCKED', str(error))


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('--root', default='/home/jetson/dobot_vision_ws')
    args = a.parse_args()
    root = Path(args.root).resolve()
    if not (root/'dobot_vision').is_dir():
        a.error(f'Project not found: {root}')
    print('=== DOBOT READ-ONLY DIAGNOSTICS ===')
    for name in ('station.yaml', 'station.local.yaml', 'station.commissioning.local.yaml'):
        p = root/'config'/name
        report(name, 'EXISTS' if p.is_file() else 'MISSING')
    draft = load(root/'config/station.commissioning.local.yaml')
    m = draft.get('motion') or {}
    if not isinstance(m, dict):
        m = {}
    fields = ('workspace_mm', 'joint_limits_deg', 'joint_2_minus_3_limits_deg',
              'kinematics_mm', 'joint_map', 'elbow_branch', 'feedback_path',
              'feedback_max_age_s', 'assembly_drop_mm', 'table_clearance_mm',
              'tool_mass_g', 'payload_limit_g', 'observe_pose_mm_deg',
              'velocity_mm_s', 'acceleration_mm_s2', 'tracking_step_mm',
              'max_segment_mm', 'jacobian_probe_mm', 'move_timeout_s', 'model_tolerance_deg')
    print('\n--- Draft values (not approvals) ---')
    for k in fields:
        report(k, 'MISSING' if m.get(k) is None else 'PRESENT', str(m.get(k)))
    table = draft.get('table_geometry') or {}
    reference = table.get('table_z_reference') or {}
    measured = m.get('measured_table_z_mm')
    verified = table.get('coordinate_frame_verified') is True and table.get('table_z_mm') is not None
    state = ('FRAME_VERIFIED' if verified else 'MEASURED_DRAFT' if measured is not None
             else 'REFERENCE_ONLY' if reference else 'MISSING')
    report('Table Z / frame', state,
           f'reference Z={reference.get("value")}; type={reference.get("source_type")}; '
           f'measured Z={measured}; calculated Z={table.get("table_z_mm")}')
    report('Payload weighing confirmation', 'RECORDED' if draft.get('payload_scale_confirmed') is True else 'PENDING')
    check_gpio_provider(root, m)
    print('\n--- Live backend (authoritative UI flags) ---')
    s = live_status(root)
    if s is not None:
        checks = s.get('station_checks') or {}
        for k in ('interlock','stop_verified','workspace','motion_limits'):
            v = checks.get(k)
            report(k, 'PASS' if v is True else 'BLOCKED' if v is False else 'UNKNOWN')
        for k in ('robot_health', 'physical_safety', 'fault_reason', 'station_verified', 'operator_stop_verified', 'tracking_without_vacuum_accepted', 'arm_connected', 'robot_feedback_fresh', 'color', 'rgbd', 'motion_active', 'stop_unconfirmed', 'operating_mode', 'phase', 'frame_sample_count', 'frame_sampling', 'frame_joint_span_deg', 'pose_candidate', 'approved_observation_pose', 'source_sha256'):
            print(f'{k}: {s.get(k, "not reported")}')
        print('safety:', s.get('safety'))
        print('tracking_blockers:', json.dumps(s.get('tracking_blockers'), ensure_ascii=False))
        print('jacobian_blockers:', json.dumps(s.get('jacobian_blockers'), ensure_ascii=False))
    print('\n--- Service ---')
    try:
        p = subprocess.run(['systemctl','--user','is-active','dobot-vision.service'],capture_output=True,text=True,timeout=5)
        print(p.stdout.strip() or p.stderr.strip())
    except (OSError, subprocess.TimeoutExpired) as e:
        report('service', 'UNKNOWN', str(e))
    print('\nRead-only diagnostic finished. No hardware safety test or approval performed.')

if __name__ == '__main__':
    main()
