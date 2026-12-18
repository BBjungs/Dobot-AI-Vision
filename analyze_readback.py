"""Analyze recorded API samples only. Never open a device or modify station state."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import struct

import numpy as np


def classify(row, latest, age_limit=.45):
    if 'error' in row:
        return 'api_error', latest
    stamp = int(row.get('vision_frame_stamp_ns') or 0)
    if not stamp:
        return 'no_fresh_snapshot', latest
    if stamp <= latest:
        return 'duplicate_or_reordered', latest
    if not -.015 <= row.get('received_at', row['timestamp']) - stamp/1e9 <= age_limit:
        return 'timestamp_outside_window', stamp
    if not row.get('color') or not row.get('rgbd'):
        return 'no_fresh_pair', stamp
    if row.get('target_id') is None:
        return 'target_missing', stamp
    sample = row.get('depth_sample')
    if not sample:
        return 'no_roi_in_snapshot', stamp
    if sample.get('depth_mm') is None:
        return ('depth_spread' if sample.get('surface_span_mm') is not None else 'invalid_roi'), stamp
    xyz = row.get('camera_xyz')
    if not xyz or len(xyz) != 3 or not all(map(math.isfinite, xyz)) or xyz[2] <= 0:
        return 'no_xyz', stamp
    return 'fresh_xyz', stamp


def packet_matches(hex_frame, vector):
    data = bytes.fromhex(hex_frame)
    return (len(data) == 38 and data[:4] == bytes.fromhex("aa aa 22 0a")
            and data[4] & 3 == 0 and sum(data[3:]) % 256 == 0
            and list(struct.unpack('<8f', data[5:-1])) == vector)


def analyze(rows):
    counts = Counter()
    samples, latest, raw_count = {}, 0, 0
    identity = None
    for r in rows:
        event, latest = classify(r, latest)
        counts[event] += 1
        p = r.get("poll")
        if not p or not p['ok'] or not r['robot_feedback_fresh']:
            continue
        robot = r['robot']
        key = (r['source_sha256'],robot['device_serial'],robot['firmware'],r['tool_bias_mm'])
        if identity is not None and key != identity:
            raise ValueError('Source, device, firmware or tool offset changed')
        identity = key
        seq = p['seq']
        vector = robot['tcp'] + robot['joints']
        if seq in samples:
            if samples[seq] != vector:
                raise ValueError('Inconsistent duplicate poll')
            continue
        if samples and seq < next(reversed(samples)):
            raise ValueError('Non-monotone poll sequence')
        if p.get('getpose_hex'):
            if not packet_matches(p['getpose_hex'], vector):
                raise ValueError('GetPose frame integrity or readback mismatch')
            raw_count += 1
        samples[seq] = vector
    if not samples:
        raise ValueError('No valid telemetry')
    axes = {}
    for name, v in zip('X Y Z R J1 J2 J3 J4'.split(), np.asarray(list(samples.values())).T):
        axes[name] = dict(mean=v.mean(), minimum=v.min(), maximum=v.max(), std=v.std(),
                          peak_to_peak=np.ptp(v), drift=v[-1]-v[0])
    return dict(axes=axes, unique_polls=len(samples), verified_raw=raw_count, vision=counts,
                attempts=len(rows), vision_percent=round(100*counts['fresh_xyz']/len(rows), 3))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('recording', type=Path)
    rows = [json.loads(line) for line in parser.parse_args().recording.read_text().splitlines()]
    print(json.dumps(analyze(rows), indent=2, allow_nan=False))
