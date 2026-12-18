"""Offline regression checks. No ports, ROS connections or station edits."""
import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

from analyze_readback import classify, packet_matches
from dobot_vision import magician as driver
from dobot_vision.lan import DirectAccess
from dobot_vision.offline_geometry import capsule_gaps, inspect_path, pose_errors, segment_distance
from dobot_vision.vision import sample_depth


def test_axes_and_signed_coupling():
    result = pose_errors([147,0,135,0], [0,0,0,0], [0]*3, [135,147])
    assert result['fk_mm'] < 1e-9 and result['ik_deg'] < 1e-9
    assert pose_errors([147,0,135,0], [0,1,5,0], [0]*3, [135,147])['coupling_deg'] == -4


@pytest.mark.parametrize('a,b,distance', [
    ((1,-1,0),(1,1,0),0), ((0,2,0),(2,2,0),2), ((3,0,0),(3,0,0),1)])
def test_segments(a,b,distance):
    assert segment_distance([0,0,0],[2,0,0],a,b) == pytest.approx(distance)


def test_contacts():
    gaps = capsule_gaps([100,0,20],[0,0,-10],-138,76)
    assert gaps['self_mm'] < 0 and gaps['tool_mm'] < 0
    assert gaps['tool_table_mm'] == 52
    gaps = capsule_gaps([100,0,20],[200,0,-62],-138,76)
    assert gaps['tool_table_mm'] == 0 < gaps['link_table_mm']
    assert capsule_gaps([100,0,-140],[200,0,20],-138,76)['link_table_mm'] < 0


def test_sampled_path():
    options = dict(workspace=[[100,250],[-100,100],[0,150]],joint_limits=[[-90,90]]*4)
    points = [[147,0,135],[148,0,135]]
    result = inspect_path(points, **options)
    assert not result['coupling_checked'] and not result['first_violation']
    options['joint_limits'][1] = [5,80]
    hits = inspect_path(points+[[400,0,135]], **options, coupled=[10,20])['first_violation']
    assert hits == dict(coupling=0, joint_limit=0, step=2, workspace=2, ik=2)
    with pytest.raises(ValueError):
        inspect_path(points, **options, coupled=[np.nan,3])


def test_fresh_xyz_only():
    row = dict(timestamp=1.1,vision_frame_stamp_ns=10**9, color=True, rgbd=True,
               target_id=1, depth_sample=dict(depth_mm=200),camera_xyz=[1,2,200])
    event, stamp = classify(row,0)
    assert event == 'fresh_xyz'
    assert classify(row,stamp)[0] == 'duplicate_or_reordered'
    assert classify(dict(row,timestamp=2),0)[0] == 'timestamp_outside_window'
    assert classify(dict(row,rgbd=False),0)[0] == 'no_fresh_pair'
    assert classify(dict(row,depth_sample=None),0)[0] == 'no_roi_in_snapshot'


def test_depth_rejection():
    target = SimpleNamespace(x=4,y=4,contour=np.array([[0,0],[8,0],[8,8],[0,8]],np.int32))
    cfg = dict(depth_roi_size_px=9,depth_range_mm=(100,900),depth_valid_fraction=.7,depth_surface_span_mm=8)
    depth = np.full((9,9),200.)
    depth[0,:3] = [0,800,np.nan]
    assert sample_depth(depth,target,cfg).depth_mm == 200
    depth[3:6] = 500
    assert sample_depth(depth,target,cfg).depth_mm is None
    depth[:] = np.nan
    assert sample_depth(depth,target,cfg).valid_fraction == 0


def test_staged_access():
    folder = Path(__file__).resolve().parents[1]/'deploy/phase2-lan'
    web = yaml.safe_load((folder/'station-web.yaml').read_text())['web']
    access = DirectAccess(['127.0.0.1/32',*web['lan_allowlist']],web['viewer_allowlist'])
    assert access.permits_control('172.30.10.102') and access.permits_control('127.0.0.1')
    assert not access.permits('172.30.10.103') and not access.permits('198.51.100.7')
    viewer = DirectAccess(web['lan_allowlist'], ['172.30.10.103/32'])
    assert viewer.permits_viewer('172.30.10.103') and not viewer.permits_control('172.30.10.103')


@pytest.mark.parametrize('alarm', [0,1])
def test_startup_with_delayed_duplicate(monkeypatch,alarm):
    pose = driver.packet(10,0,struct.pack('<8f',*range(8)))
    bits = driver.packet(20,0,bytes([alarm])+bytes(15))
    clock = [0.]
    def advance(t):
        clock[0] += t
    monkeypatch.setattr(driver,'time',SimpleNamespace(monotonic=lambda:clock[0],sleep=advance,time=lambda:1))
    sent = []
    class Wire:
        in_waiting = 256
        def write(self,request):
            sent.append(request[3])
            self.reply = [b'',pose+pose,bits,pose][len(sent)-1]
            return len(request)
        def read(self,n):
            advance(.025)
            reply,self.reply = self.reply,b''
            return reply
    reader = driver.Magician.__new__(driver.Magician)
    reader.io,reader.buffer,reader.read_only = Wire(),bytearray(),True
    if alarm:
        with pytest.raises(driver.ProtocolError,match='alarms'):
            reader.acquire_readback()
        assert sent == [10,10,20]
    else:
        reader.acquire_readback()
        assert sent == [10,10,20,10]
        assert packet_matches(reader.getpose_hex,list(range(8)))
        assert not packet_matches((pose[:-1]+bytes([pose[-1]^1])).hex(),list(range(8)))
    assert reader.packet_counts['timeouts'] == reader.packet_counts['unexpected'] == 1
