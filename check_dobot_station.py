#!/usr/bin/env python3
"""Read-only commissioning diagnostic. Never writes configuration or sends motion."""
import argparse, json, os, stat, subprocess, time
from pathlib import Path
import yaml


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


def check_feedback(m, label):
    p = m.get('feedback_path')
    if not isinstance(p, str) or not os.path.isabs(p):
        report(label, 'MISSING', 'No absolute feedback_path configured')
        return
    try:
        age_limit = m.get('feedback_max_age_s')
        if type(age_limit) not in (float, int) or not 0 < age_limit <= .5:
            raise ValueError('Invalid feedback age limit')
        with os.fdopen(os.open(p, os.O_RDONLY | os.O_NONBLOCK), 'rb') as f:
            md = os.fstat(f.fileno())
            if not stat.S_ISREG(md.st_mode):
                raise ValueError('Not a regular file')
            age = time.time() - md.st_mtime
            if not 0 <= age <= age_limit:
                raise ValueError(f'Stale or future-dated feedback: age={age:.3f}s')
            raw = f.read(1025)
        if len(raw) > 1024:
            raise ValueError('Feedback exceeds 1024 bytes')
        d = json.loads(raw)
        if not isinstance(d, dict) or type(d.get('permit')) is not bool or ('vacuum' in d and type(d['vacuum']) is not bool):
            raise ValueError('Invalid permit/vacuum fields')
        if 'error' in d:
            report(label, 'BLOCKED', d['error'])
            return
        state = 'PERMIT' if d['permit'] else 'OPEN'
        level = f', GPIO level={d["level"]}' if 'level' in d else ''
        report(label, state, f'permit={d["permit"]}, vacuum={d.get("vacuum", "not reported")}, age={age:.3f}s{level}; hardware origin and safety function NOT certified by this read')
    except (OSError, ValueError) as e:
        report(label, 'BLOCKED', str(e))


def check_gpio_provider(root):
    # Read the same single mapping as the systemd EnvironmentFile without opening a GPIO line.
    try:
        from dobot_vision.interlock import SETTING, configured_input
        settings = (root / "config/dashboard.env").read_text().splitlines()
        mapping = next((line.split("=", 1)[1].strip() for line in reversed(settings)
                        if line.startswith(SETTING + "=")), None)
        if mapping is None:
            report('GPIO interlock provider', 'MISSING', 'No operator-confirmed chip, offset and polarity in dashboard.env')
            return
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "dobot-vision"
        chip, offset, active, path = configured_input({SETTING: mapping, "RUNTIME_DIRECTORY": str(runtime)})
        report('GPIO interlock mapping', 'CONFIGURED', f'{chip} offset={offset} permit={active}')
        check_feedback({"feedback_path": str(path), "feedback_max_age_s": .25}, 'GPIO interlock live publication')
    except (OSError, ValueError) as error:
        report('GPIO interlock provider', 'BLOCKED', str(error))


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
    check_feedback(m, 'Draft feedback source')
    check_gpio_provider(root)
    print('\n--- Live backend (authoritative UI flags) ---')
    s = live_status(root)
    if s is not None:
        checks = s.get('station_checks') or {}
        for k in ('interlock','stop_verified','workspace','motion_limits'):
            v = checks.get(k)
            report(k, 'PASS' if v is True else 'BLOCKED' if v is False else 'UNKNOWN')
        for k in ('station_verified', 'operator_stop_verified', 'tracking_without_vacuum_accepted', 'arm_connected', 'robot_feedback_fresh', 'color', 'rgbd', 'motion_active', 'stop_unconfirmed', 'operating_mode', 'phase', 'frame_sample_count', 'frame_sampling', 'frame_joint_span_deg', 'pose_candidate', 'approved_observation_pose', 'source_sha256'):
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
