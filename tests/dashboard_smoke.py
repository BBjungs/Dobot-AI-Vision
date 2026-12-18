from html.parser import HTMLParser
from pathlib import Path
import gi
gi.require_version("JavaScriptCore","4.1")
from gi.repository import JavaScriptCore as J
raw=Path('dobot_vision/dashboard.html').read_text()
class IDs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
    def handle_starttag(self, tag, attrs):
        key=dict(attrs).get('id')
        if key:
            assert key not in self.ids, key
            self.ids.add(key)
parser=IDs()
parser.feed(raw)
assert raw.count('data-step="') == 3
advanced = raw.split('<details id="advanced-settings">', 1)[1].split('<details id="local-approval"', 1)[0]
assert all('id="' + field + '"' in advanced for field in (
    'draft-form', 'advanced-datum', 'joint-measurements', 'grasp-measurements', 'payload-measurements'))
assert '<button class="primary" type="button" id="preset-calculate" disabled>ตั้งค่าสถานีอัตโนมัติ</button>' in raw
code=raw.split('<script>')[1].split('</script>')[0]
ctx=J.Context.new()
status, error = ctx.check_syntax(code,-1,J.CheckSyntaxMode.SCRIPT,'dashboard.js',1)
assert status == J.CheckSyntaxResult.SUCCESS, error
setup = code[code.index('const editedSetupInputs'):code.index('function fillInputs')]
form = code[code.index('function draftMeasurements'):code.index('function plotWorkspace')]
mock = """
const assert = ok => {if(!ok)throw Error("assertion failed");};
function field(value='', type='number') {
  const box = new Set();
  const classList={toggle:(k,on)=>on?box.add(k):box.delete(k)};
  return {type,get value(){return value;},set value(next){value=String(next);},checked:false,validity:{valid:true},classList,closest:()=>({classList}),known:()=>box.has('known-setup'),box};
}
const zero=field('0'), missing=field(), partial=field('23.5'), rotation=Array.from({length:7},()=>field()), saved=field('7');
const elements=new Map();
function el(id){if(!elements.has(id))elements.set(id,field('', 'checkbox'));return elements.get(id);}
const measurementInputs=new Map([['camera_to_tool',{inputs:rotation}],['limit',{inputs:[zero],scalar:true}],['pose',{inputs:[partial,missing]}]]);
const massInputs=new Map([['load',saved]]), draftInputs=[...rotation,zero,missing,partial];
let existingTransform=true, referenceData=null;
"""
cases = """
filterSetupInputs();
assert(zero.known() && partial.known() && saved.known() && !missing.known());
assert(rotation.every(input=>input.known()));
const edit=el('show-known-setup').onchange;
edit({target:{checked:true}}); assert(!el('page-setup').box.has('missing-only'));
edit({target:{checked:false}}); assert(el('page-setup').box.has('missing-only'));
missing.value='1'; editedSetupInputs.add(missing); filterSetupInputs(); assert(!missing.known());
assert(JSON.stringify(draftMeasurements(true)) === JSON.stringify({limit:0,pose:[23.5,1]}));
editedSetupInputs.clear(); filterSetupInputs(); assert(missing.known());
el('payload-scale-confirmed').checked=true; filterSetupInputs(); assert(el('payload-scale-confirmed').known());
partial.validity.valid=false; filterSetupInputs(); assert(!partial.known());
existingTransform=false; filterSetupInputs(); assert(rotation.every(input=>!input.known()));
"""
fill = code[code.index('function fillInputs'):code.index('function labelledSource')]
cases += """
const fresh=field(), kept=field('3'), blank=field(); editedSetupInputs.add(blank);
fillInputs([fresh,kept,blank], [10,20,2]);
assert(fresh.value==='10' && kept.value==='3' && blank.value==='');
"""
assert {'station-profile-name','setup-device-status','preset-calculate','preset-read','save-draft',
        'setup-pending','setup-acceptance','registration-file'} <= parser.ids
ctx.evaluate(mock + setup + fill + form + cases,-1)
if e:=ctx.get_exception(): raise RuntimeError(e.to_string())
print('Dashboard syntax, unique IDs, filter, toggle, edits, zero, partial fields, saved transform and draft serialization passed')

# Exercise the page initialization against the same response shape as the HTTP handler.
import json
import sys
import yaml
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dobot_vision.__main__ import automatic_station_draft

base = yaml.safe_load(Path("config/station.yaml").read_text())
template = yaml.safe_load(Path("config/motion-profile.example.yaml").read_text())["motion"]
state = {"robot": {}, "robot_feedback_fresh": False, "arm_connected": False, "camera_metrics": {},
         "pose_candidate": None, "color": False, "rgbd": False, "lab_source": "", "saved_colors": []}
draft, reference = automatic_station_draft(base, template, base["camera"], state)
draft_response = {k: draft[k] for k in ("motion", "station_name", "payload_scale_confirmed", "use_reference_vision")}
draft_response["revision"] = None
init = J.Context.new()
fixtures = "const fixtures=" + json.dumps({"/api/commissioning-draft":draft_response,
                                         "/api/commissioning-reference":reference}) + ";"
environment = mock[:mock.index("const zero=")] + """
const elements = new Map(), measurementInputs = new Map(), massInputs = new Map();
const calls=[];
function el(id) { if (!elements.has(id)) elements.set(id, field()); return elements.get(id); }
function write(id,text) {el(id).textContent=text;}
for (const key of ['assembly_drop_mm','measured_table_z_mm']) measurementInputs.set(key,{inputs:[field()]});
massInputs.set('tool_mass_g',field());
const workspaceInputs = Array.from({length:6},()=>field());
const draftInputs = [...workspaceInputs, ...[...measurementInputs.values()].flatMap(g=>g.inputs)];
let latestStatus=null; const AbortSignal={timeout:()=>null};
const translate=x=>x;
let referenceLoading=false, referenceData=null, observedAt, existingTransform=false, draftRevision,
  draftExists, draftPose, draftLoading=true, referenceRobotKey, savingDraft=false;
const permission=()=>'', renderDraftControls=()=>{};
async function post(path, body) {
  assert(path==='/api/commissioning-draft' && body.revision===null && body.save_verified_datum===true);
  calls.push('save-verified');
  return {ok:true,json:async()=>({revision:'saved'})};
}
async function fetch(path){calls.push(path);return {ok:true,json:async()=>fixtures[path]};}
"""
initializers = code[code.index('const fields = {'):code.index('};', code.index('const fields = {'))+2] + code[code.index('const editedSetupInputs'):code.index('function draftMeasurements')]
load = code[code.index('async function loadDraft'):code.index('function renderDraftControls')]
checks = """
let result='';
loadDraft().then(async ()=>{
  assert(calls.join(',')==='/api/commissioning-draft,/api/commissioning-reference');
  assert(el('station-profile-name').value==='Dobot Magician AI Vision');
  assert(!measurementInputs.has('velocity_mm_s') && fixtures['/api/commissioning-draft'].motion.velocity_mm_s===10);
  assert(el('joint-measurements').textContent.includes('[-90,90]'));
  assert(massInputs.get('tool_mass_g').value==='');
  assert(workspaceInputs.every(f=>f.value===''));
  assert(el('setup-device-status').textContent.includes('RoboDK'));
  assert(el('geometry-datum').textContent.includes('138') && el('geometry-datum').textContent.includes('-138'));
  assert(el('advanced-table-z').textContent.includes('-138.0'));
  assert(el('advanced-table-z').box.has('setup-review'));
  assert(el('geometry-datum').textContent.includes('คำนวณจากข้อมูลผู้ผลิตและ GetPose · รอยืนยันกรอบพิกัด'));
  assert(el('assembly-reference').textContent.includes('65.3 × 22.5 × 12.3'));
  assert(el('payload-reference').textContent.includes('30 ± 5'));
  assert(el('payload-reference').textContent.includes('35'));
  assert(el('payload-reference').textContent.includes('2 กรัม ยังไม่ผ่านการชั่ง'));
  assert(['Auto Detected','Calculated','Reference','Manual Verification'].every(k=>el('setup-sources').textContent.includes(k)));
  assert(el('preset-count').textContent.includes('รอผู้ใช้ตรวจวัด 2'));
  assert(el('setup-pending').textContent.includes('น้ำหนักชุดติดตั้งรวม'));
  assert(el('tracking-measurements').textContent.includes('ส่วนต่ำสุด'));
  assert(!el('tracking-measurements').textContent.includes('กล้องสีไปยังเครื่องมือ'));
  assert(el('grasp-pending').textContent.includes('กล้องสีไปยังเครื่องมือ'));
  assert(el('setup-calculated').textContent.includes('effective_draft.velocity_mm_s'));
  assert(el('setup-acceptance').textContent.includes('การหยุด'));
  latestStatus={phase:'IDLE',motion_active:false};
  const fixture=fixtures['/api/commissioning-reference'];
  Object.assign(fixture, {datum_save_needed:true,revision:null});
  const frame={kinematics_mm:[135,147,-7,60],joint_map:[[1,0],[-1,90],[-1,0],[1,0]],elbow_branch:-1,shoulder_above_mount_mm:138};
  for (const key of [...Object.keys(frame),'assembly_drop_mm']) {
    if (!measurementInputs.has(key)) measurementInputs.set(key,{inputs:[field()]});
  }
  Object.assign(fixture.automatic_geometry,{frame,coordinate_frame_verified:true,table_z_mm:-137.75});
  await readReference();
  assert(calls.at(-1)==='save-verified' && draftRevision==='saved');
  assert(measurementInputs.get('measured_table_z_mm').inputs[0].value==='');
  assert(el('advanced-table-z').box.has('setup-verified'));
  assert(el('geometry-datum').textContent.includes('-137.8'));
  const measured = value => ({value,source_type:'STATION_MEASURED'});
  Object.assign(fixture.inventory.fields, {
    'motion.tool_mass_g':measured(250), 'motion.assembly_drop_mm':measured(76),
    'motion.measured_table_z_mm':measured(-138)
  });
  fixture.inventory.pending.measurement = ['tool_mass_g'];
  fixture.automatic_geometry.coordinate_frame_verified = false;
  fixture.table_clearance_mm = 10;
  draftPose = [211,16,56.978965759277344,4.5];
  massInputs.get('tool_mass_g').value = '250';
  updatePresetSummary();
  const summary = el('measurement-summary').textContent;
  assert(['MEASURED','250 g','76 mm','-138 mm'].every(k=>summary.includes(k)));
  const preview = el('geometry-preview').textContent;
  assert(['PENDING VERIFICATION','118.98 mm','-52.00 mm'].every(k=>preview.includes(k)));
  assert(['50.0%','50.4%','248 g'].every(k=>el('payload-total').textContent.includes(k)));
  assert(el('tracking-measurements').textContent.includes('จุดศูนย์ถ่วง'));
  fixture.table_clearance_mm = null;
  updatePresetSummary();
  assert(!el('geometry-preview').textContent.includes('TCP Z ขั้นต่ำ'));
  renderAutomaticGeometry({...fixture.automatic_geometry, frame:null,frame_evidence:{
    count:3,status:'MATCHED',joint_rank:2,joint_span_deg:[10,15],max_xy_error_mm:.1,max_z_error_mm:.2,
    max_yaw_error_deg:.3,max_joint_error_deg:.4,calculated_table_z_mm:-138,table_z_delta_mm:-18,table_z_mismatch:true}});
  assert(['Rank 2/2','0.10 / 0.20','FK R 0.30','IK สูงสุด 0.40'].every(k=>el('frame-evidence').textContent.includes(k)));
  assert(['-18.000','ต่างเกิน 1'].every(k=>el('geometry-datum').textContent.includes(k)));
  assert(!el('advanced-table-z').box.has('setup-verified'));
  result='ok';
}).catch(error=>{result=String(error);});
"""
init.evaluate(fixtures + environment + initializers + load + checks, -1)
if error := init.get_exception():
    raise RuntimeError(error.to_string())
result = init.evaluate("result", -1).to_string()
assert result == "ok", result
print("Station Setup loaded both API responses and populated conservative fields without motion")


# Run the primary button handler, including the revision used for the optimistic write.
click = J.Context.new()
handler = code[code.index("el('preset-calculate').onclick"):code.index("async function calculateWorkspace")]
click.evaluate("""
const button = {}, calls = [];
const el = () => button, renderDraftControls = () => {}, write = () => {}, permission = () => '';
let draftLoading = false, savingDraft = false, referenceData = {}, draftRevision = 'before', draftExists = false;
async function post(path, body) {
  calls.push(path);
  if (body.revision !== 'before' || Object.keys(body).length !== 1) throw Error('unexpected setup request');
  return {ok:true,json:async()=>({revision:'after'})};
}
async function readReference() { calls.push('reference'); }
async function calculateWorkspace() { calls.push('workspace'); }
""" + handler + """
let passed = false;
button.onclick().then(() => {
  passed = calls.join(',') === '/api/automatic-setup,reference,workspace' &&
    draftExists && draftRevision === 'after' && !savingDraft;
});
""", -1)
assert click.evaluate("passed", -1).to_boolean()
print("Three setup steps, advanced measurement fields and read-only setup button passed")

alarm_ctx = J.Context.new()
alarm_ctx.evaluate(code[code.index('function nativeAlarmStatus'):code.index('function renderDiagnostics')] + """
const state = {robot:{connected:true,alarm_active:false}, robot_feedback_fresh:true};
const read = () => nativeAlarmStatus(state);
const results = [read()];
state.robot.alarm_active = true;
results.push(read());
state.robot_feedback_fresh = false;
results.push(read());
state.robot.connected = false;
state.robot_error = 'USB disconnected';
results.push(read());
state.robot_error = 'Connect to read robot status';
results.push(read());
state.robot = {connected:true};
state.robot_feedback_fresh = true;
results.push(read());
""", -1)
assert alarm_ctx.evaluate("results.join('|')", -1).to_string() == (
    "NORMAL|ALARM ACTIVE|FEEDBACK STALE|COMMUNICATION LOST|DISCONNECTED|UNKNOWN")
print("Native alarm freshness, active, disconnected, unavailable and communication states passed")
alarm_ctx.evaluate("""
const labels = {};
const write = (key, value) => labels[key] = value;
const translate = value => value;
const numeric = () => '';
""" + code[code.index("function renderDiagnostics"):code.index("  write('physical-safety'")] + """
}
Object.assign(state, {stop_unconfirmed:true, readiness:{robot:''}, robot_health:'READY'});
state.robot.alarm_active = true;
state.robot.alarm_bits = '01' + '00'.repeat(15);
renderDiagnostics(state);
""", -1)
assert alarm_ctx.evaluate("labels['robot-health']", -1).to_string() == "STOP UNCONFIRMED"
assert alarm_ctx.evaluate("labels.alarm.startsWith('ALARM ACTIVE')", -1).to_boolean()
print("Stop unconfirmed remains visible alongside native alarm")

for control in ('cal-preview','cal-simulate','auto-calibrate','cal-stop','cal-review','cal-save','cal-download'):
    assert control in parser.ids
assert "el('cal-stop').onclick = () => act('stop'" in code
cal_ctx = J.Context.new()
cal_ctx.evaluate("""
const controls = {}, el = id => controls[id] ||= {}, write=(id,text)=>el(id).textContent=text;
const button=(id,reason)=>el(id).disabled=!!reason, numeric=()=>'', translate=x=>x, nativeAlarmStatus=()=>'NORMAL';
let savingDraft=false, draftLoading=false, draftRevision='test';
const state={robot:{}, phase:'IDLE', frame_sample_time:1, robot_feedback_fresh:true, station_verified:true,
  physical_safety:'READY', station_checks:{stop_verified:true}};
""" + code[code.index("let calibrationPreview ="):code.index("async function calibrationReport")] + """
function blocked(reason='') {
  renderCalibration(state,'','',reason);
  return el('auto-calibrate').disabled;
}
const noPlan = blocked();
calibrationPreview={revision:'test',calibration_plan:{token:'test',records:[{received_at_s:1}]}};
const reviewed = !blocked(), denied = blocked('no authorization');
state.physical_safety='NOT READY';
const unsafe = blocked();
state.stop_unconfirmed=true;
state.phase='FAULT';
blocked('fault');
const locked=el('cal-stage').textContent.includes('STOP_UNCONFIRMED') && !el('cal-stop').disabled;
""",-1)
assert cal_ctx.evaluate("noPlan && reviewed && denied && unsafe && locked",-1).to_boolean(), cal_ctx.get_exception()
print("Automatic calibration controls, permission, safety and STOP passed")

summary_ctx = J.Context.new()
summary_ctx.evaluate("const translate=v=>v;" + code[code.index("function subsystemRows"):code.index("function renderSubsystems")] + """
const state = {robot:{connected:true},robot_feedback_fresh:false,robot_health:'READY',
  readiness:{}, physical_safety:'NOT READY', operating_mode:'commissioning',
  target_id:7,color:false,tracking_preview:{output:[1,2]}, frame_sample_count:3};
const rows = Object.fromEntries(subsystemRows(state).map(([k,v])=>[k,v]));
""",-1)
assert summary_ctx.evaluate("rows['Robot Health']==='PENDING' && rows['AI Vision']==='PENDING' && rows['Hardware Motion']==='BLOCKED' && rows['Physical Safety']==='BLOCKED'",-1).to_boolean(), summary_ctx.get_exception()
print('Stale readings cannot pass the subsystem panel')

# Exercise the operator summary with no browser network or station access.
assert '<div id="setup-footer" class="step-footer" hidden>' in raw
assert 'id="setup-navigation" class="stepper" aria-label="เครื่องมือตั้งค่าสถานี" hidden' in raw
assert raw.index('id="preset-calculate"') < raw.index('id="setup-tools"') < raw.index('id="setup-sources"')
summary = J.Context.new()
summary.evaluate("""
const nodes = {};
const el = id => nodes[id] ||= {dataset:{}, setAttribute(k,v){this[k]=v;},removeAttribute(k){delete this[k];}};
const write = (id,value) => el(id).textContent=value;
const show = (id,value) => el(id).hidden=!value;
const translate = s => s;
""" + code[code.index("function selectedColor("):code.index("function faultMessage(")] +
    code[code.index("function setupAdvice("):code.index("function route()")] + """
const sample = {phase:'IDLE',motion_active:false,arm_connected:true,robot_feedback_fresh:true,
  robot:{alarm_active:false},color:true,rgbd:true,lab_source:'Taught yellow',saved_colors:['yellow'],
  target_id:0,target_depth_stable:true,camera_xyz:[0,0,208],frame_sample_count:1};
function testQuick(){
  renderQuickSetup(sample);
  if (!el('quick-hint').textContent.includes('1/3') || el('quick-link').href !== '#setup/2') return false;
  renderQuickSetup({...sample,robot:{alarm_active:true}});
  if (el('quick-link').href !== '#diagnostics/robot') return false;
  renderQuickSetup({...sample,phase:'FAULT',fault_reason:'Dobot alarms 00000001'});
  if (!el('quick-hint').textContent.includes('ค้าง') || el('quick-hint').textContent.includes('00000001')) return false;
  renderQuickSetup({...sample,robot_feedback_fresh:false,grasp_ready:true});
  if (el('setup-guide').dataset.ready !== 'false') return false;
  renderQuickSetup(null);
  if (!el('quick-link').hidden || el('quick-link').href || el('quick-hint').textContent.includes('1/3')) return false;
  return setupAdvice({...sample,arm_connected:false})[0].includes('เชื่อมต่อ') &&
    setupAdvice({...sample,rgbd:false})[2] === '#diagnostics/camera';
}
""", -1)
assert summary.evaluate("testQuick()", -1).to_boolean()
print("Single-page setup, live hints, disconnection and alarm precedence passed")
