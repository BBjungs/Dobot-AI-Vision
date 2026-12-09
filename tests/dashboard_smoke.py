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
let existingTransform=true;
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
for (const [key, entry] of Object.entries(fixtures['/api/commissioning-reference'].suggestions)) {
  if (!['joint_limits_deg','kinematics_mm'].includes(key)) continue;
  const values=Array.isArray(entry)?entry.flat():[entry];
  measurementInputs.set(key, {inputs:values.map(()=>field())});
}
for (const key of ['part_mass_g','tool_mass_g','shoulder_above_mount_mm','measured_table_z_mm']) measurementInputs.set(key,{inputs:[field()]});
for (const key of ['camera_and_mount_weight_g','end_effector_weight_g','additional_accessories_weight_g','object_weight_g'])
  massInputs.set(key,field());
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
initializers = code[code.index('const editedSetupInputs'):code.index('function draftMeasurements')]
load = code[code.index('async function loadDraft'):code.index('function renderDraftControls')]
checks = """
let result='';
loadDraft().then(async ()=>{
  assert(calls.join(',')==='/api/commissioning-draft,/api/commissioning-reference');
  assert(el('station-profile-name').value==='Dobot Open Table Station');
  assert(!measurementInputs.has('velocity_mm_s') && fixtures['/api/commissioning-draft'].motion.velocity_mm_s===10);
  assert(measurementInputs.get('joint_limits_deg').inputs[0].value==='-90');
  assert(massInputs.get('camera_and_mount_weight_g').value==='2');
  assert(massInputs.get('end_effector_weight_g').value==='');
  assert(workspaceInputs.every(f=>f.value===''));
  assert(el('setup-device-status').textContent.includes('RoboDK'));
  assert(el('geometry-datum').textContent.includes('138') && el('geometry-datum').textContent.includes('-138'));
  assert(el('geometry-datum').textContent.includes('ต้องตรวจวัด Z โต๊ะจริง'));
  assert(el('preset-count').textContent.includes(String(referenceData.inventory.assigned)));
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
  assert(el('geometry-datum').textContent.includes('-137.75'));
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
