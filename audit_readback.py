"""Sample existing station telemetry via GET only. Never opens a serial device."""
import argparse
import json
from pathlib import Path
import time
import urllib.request
import numpy as np


def stats(samples):
    if not samples:
        return None
    return dict(mean=round(float(np.mean(samples)), 3), p95=round(float(np.percentile(samples, 95)), 3))


def collect(path, seconds=60, interval=.25):
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    rows = []
    keys = ('phase motion_active source_sha256 robot_feedback_fresh robot robot_health tool_bias_mm '
            'physical_safety station_verified color rgbd camera_metrics vision_frame_stamp_ns '
            'target_px target_id target_lock target_stable target_depth_stable lab_source contour_area_px '
            'pixel_error tracking_preview depth_mm camera_xyz depth_error camera_error depth_sample frame_sample_count frame_sampling camera_info depth_state pair_age_ms snapshot_skew_ms').split()
    with path.open('x') as f:
        start = time.monotonic()
        while time.monotonic() - start < seconds:
            tick = time.monotonic()
            row = dict(timestamp=time.time(), elapsed_s=tick-start)
            try:
                with op.open('http://127.0.0.1:8080/api/status', timeout=1) as response:
                    s = json.load(response)
                row.update({k: s.get(k) for k in keys})
                diag = s['serial_diagnostics']
                row.update(exchange=diag.get('last_exchange'), poll=diag.get('poll'),
                           received_at=time.time(), api_ms=round((time.monotonic()-tick)*1000, 3))
            except (OSError, ValueError, KeyError) as exc:
                row.update(error=str(exc), timeout=isinstance(getattr(exc, 'reason', exc), TimeoutError))
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), file=f, flush=True)
            if 'phase' in row and (row['phase'] != 'IDLE' or row['motion_active'] is not False):
                raise RuntimeError("Idle state lost")
            time.sleep(max(0, min(interval + tick, start + seconds) - time.monotonic()))
    valid = [r for r in rows if r.get('api_ms') is not None]
    if len({r['source_sha256'] for r in valid}) > 1:
        raise RuntimeError("Runtime changed during measurement")
    sequences = [r['poll']['seq'] for r in valid if r.get('poll')]
    if sequences != sorted(sequences):
        raise RuntimeError("Service restarted during measurement")
    polls = {r['poll']['seq']: r['poll'] for r in valid if r.get('poll')}
    summary = dict(seconds=round(time.monotonic()-start, 3), attempts=len(rows), responses=len(valid),
                   errors=len(rows)-len(valid), timeouts=sum(bool(r.get('timeout')) for r in rows),
                   api_ms=stats([r['api_ms'] for r in valid]), distinct_polls=len(polls),
                   poll_ms=stats([p['elapsed_ms'] for p in polls.values() if p['ok']]),
                   flags={k: sum(bool(r[k]) for r in valid) for k in
                          ('robot_feedback_fresh','color','rgbd','target_stable','target_depth_stable',
                           'contour_area_px','pixel_error','camera_xyz','motion_active')},
                   checksums=sum((r['exchange'] or {}).get('checksum_ok') is True for r in valid),
                   locked=sum(r['target_lock']=='Locked' for r in valid),
                   preview=sum((r['tracking_preview'] or {}).get('output') is not None for r in valid),
                   stamps=len({r['vision_frame_stamp_ns'] for r in valid if r['vision_frame_stamp_ns']}),
                   alarm_clear=sum(r['robot'].get('alarm_active') is False for r in valid),
                   suction_off=sum(r['robot'].get('suction') is False for r in valid))
    if polls:
        first, last = min(polls), max(polls)
        counts = polls[first]['packets']
        summary.update(poll_range=[first, last], missing_polls=last-first+1-len(polls),
                       poll_errors=sum(not p['ok'] for p in polls.values()),
                       packet_counts_at_first_poll=counts,
                       packet_delta={k: polls[last]['packets'][k]-v for k,v in counts.items()})
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path)
    parser.add_argument('--seconds', type=int, choices=(60, 120, 300), default=60)
    parser.add_argument("--interval", type=float, choices=(.1, .25), default=.25)
    args = parser.parse_args()
    collect(args.path, args.seconds, args.interval)
