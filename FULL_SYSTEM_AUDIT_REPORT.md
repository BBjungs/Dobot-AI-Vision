# Dobot AI Vision Full System Audit

**4 ธันวาคม 2026 · Jetson Orin Nano · ผลตัดสิน DEPLOYED**

ยืนยันไฟล์ติดตั้งและหลักฐานเปิดระบบเวลา 20:23 น. พร้อมร่างที่บันทึก Dobot และ Orbbec เวลา 20:26 น. การยืนยัน Runtime SHA, process/port สด และ browser จาก LAN ถูก Sandbox ปิดกั้น. โปรไฟล์ที่พบใช้ **motion: null** จึงยังยกระดับเป็น COMMISSIONING READY หรืออนุญาต Motion จากผลตรวจนี้ไม่ได้

รอบนี้ตรวจแบบอ่านอย่างเดียวทั้ง Host และไฟล์ ใช้ข้อมูลจำลองในชุดทดสอบ ไม่แก้ซอร์สหรือการตั้งค่า ไม่รีสตาร์ตบริการ ไม่เปิด Operation Mode ไม่ส่ง HOME, MOVL, MOVJ, Jog หรือ Suction ON

## ตารางผล

PASS จำกัดตามขอบเขตที่พิสูจน์ได้ · FAIL มีหลักฐานว่าข้อกำหนดยังไม่ผ่าน · PARTIAL มีหลักฐานบางส่วนหรือเป็นข้อมูลย้อนหลัง · BLOCKED มี gate หรือ ACCESS BLOCKED · NOT TESTED ยังไม่มีการทดลองในระดับที่ระบุ · NOT IMPLEMENTED ไม่มีฟังก์ชันรูปแบบที่ระบุ

| Component | Implementation | Installed | Runtime | Hardware Test | Result | Evidence | Blocker |
|---|---|---|---|---|---|---|---|
| Source SHA | PASS | Workspace อ่านได้ | SHA สด BLOCKED | — | PASS | A | — |
| systemd / startup / port | มี service guard และเริ่ม disarmed | Unit ตรง มี enable symlink | launch เก็บไว้; active/PID/HTTP สด BLOCKED | — | PARTIAL | A | Host bus / PID / TCP |
| LAN Direct | PASS handler จำลอง | Bind + /32 | HTTP/WS และ peer จริง BLOCKED | — | PARTIAL | B | Host network |
| Dobot readback | PASS จำลอง | CP2102N และ ttyUSB0 ใน sysfs | serial owner สด BLOCKED | draft 20:26; 150/150 เป็นผลเดิม | PARTIAL | C | device node อยู่นอก Sandbox |
| Orbbec RGB-D | รองรับ registered RGB-D | USB 5000 Mb/s และ overlay | DDS/HTTP สด BLOCKED | draft 20:26; ไม่มีชุด 300 คู่สด | PARTIAL | C | DDS / TCP |
| Dashboard | event และ API ตาม D | HTML ใน workspace | 21 unit ผ่าน; browser สด BLOCKED | รายฟังก์ชันตาม D | PARTIAL | D | ต้องใช้เครื่องควบคุมจริง |
| Teach / target / preview | PASS ซอฟต์แวร์ | มี Custom ที่บันทึก | trace เดิมมี lock/ROI/P | การย้ายและถอนเป้าจริงรอบนี้ BLOCKED | PARTIAL | E | ต้องใช้วัตถุจริง |
| Active station validation | มี parser, status และการแยกร่าง | motion: null | ตรวจสด BLOCKED | ขาดค่าที่ต้องรับรอง | FAIL | G | ไม่มีโปรไฟล์ตรวจรับ |
| Auto Jacobian | วัดและ fit signed; simulation ผ่าน | ไม่มี matrix ที่อนุมัติ | มี gate | NOT TESTED จริง | BLOCKED | E, H | Operation, pose, interlock, probe |
| Continuous Color Tracking | closed-loop, centered และ lost stop; simulation ผ่าน | ขาด calibration | มี gate | NOT TESTED จริง | BLOCKED | E, H | โปรไฟล์, Jacobian, stop |
| 3D Track and Grab | measured depth และวงรอบ; simulation ผ่าน | ขาด geometry ที่รับรอง | มี gate | NOT TESTED จริง | BLOCKED | H | 3D calibration, path, vacuum |
| Physical interlock / E-stop | fail-closed input + software stop | ขาด feedback_path ที่ใช้จริง | สด BLOCKED | NOT TESTED | BLOCKED | G, I | ต้องตรวจวงจรจริง |
| Legacy isolation | มี ExecCondition | Eye Center ถูก mask, backup ยังอยู่ | conflicts สด BLOCKED | — | PARTIAL | A | Host cgroup / network / ROS / USB |
| ROS-to-web integration | มีสองกรณี | ROS Jazzy และ overlay พบ | ทั้งสองหยุดตอนสร้าง TCP socket | ภาพสังเคราะห์ | BLOCKED | A | PermissionError [Errno 1] |

## A. Deployment Status

| Host access | ผลรอบนี้ |
|---|---|
| Filesystem | อ่าน Workspace, user unit, ROS overlay, launch.log และ sysfs ได้; /home/jetson/jetson_nano_ros2 มี log เท่านั้น |
| Systemd user bus / journal / PID | พบ bus socket แต่ systemctl ตอบ Operation not permitted; journal ใน session ไม่มีรายการ; process PID 1 ของ session คือ codex |
| USB / serial | lsusb -t และ sysfs อ่าน topology ได้; lsusb เปิด libusb ไม่ได้; /dev/ttyUSB0 และ /dev/serial/by-id ไม่ปรากฏใน session; Unix control socket มี แต่ status connect ถูกปฏิเสธ |
| ROS 2 DDS | ตั้ง ROS_DOMAIN_ID=41, ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST แล้ว Fast DDS เปิด UDP ไม่ได้ (Operation not permitted) |
| TCP / LAN / DNS | AF_INET ถูกปฏิเสธ; ss/ip เปิด netlink ไม่ได้; curl loopback/IP ได้ HTTP 000 และ jetson-dobot ไม่ resolve ใน session |
| Tailscale | Local API socket connect ถูกปฏิเสธ; IP และ route จริงยัง BLOCKED |

- **Source SHA-256 ตรง** 6168f9bd8fd33f56494ec8baf862af9d5f2a8df47e568f6d03c3d690381c92db จาก source_version() ซึ่ง hash เฉพาะ Python ใน dobot_vision และ dashboard.html. งานตรวจ unit/config ใช้หลักฐานแยก. Runtime SHA อ่านจาก status ที่เซิร์ฟเวอร์จับตอนเริ่ม
- **Unit ตรงทุกไบต์** SHA-256 95ac5add49f2d1a11e546b7f4b32e942a8f8e3b006899df9de23296371b32255 และมี symlink ใน default.target.wants. Unit กำหนด domain 41, LOCALHOST, LAN Direct, optional config/dashboard.env และ start.sh โหลด Orbbec overlay. ไม่พบ dashboard.env หรือ drop-in ของ dobot-vision ใน user config ที่อ่านได้. ยังต้องตรวจ effective environment และ monitor-only ของ process สด
- **ล่าสุดบนดิสก์** [launch.log](log/runtime/latest/launch.log) เมื่อ 20:23:12 ICT ระบุ backend PID 335525, camera PID 335524 และ launch PID ตามชื่อไดเรกทอรี 335509. Camera log ระบุ USB 3.0 และเปิด streams; ไม่พบ WARN/ERROR ในไฟล์กล้องรอบนั้น. Backend ROS log เป็นไฟล์ว่าง. Active/Enabled จาก daemon, MainPID, PID ลูกปัจจุบัน, เวลาเริ่ม runtime, NRestarts, port 8080, HTTP, startup mode และ runtime errors จาก journal ยัง BLOCKED
- **deploy.lan_direct** เวลาของ unit และ station.yaml คือ 20:23:09, launch เริ่มตามมาประมาณ 3 วินาที และร่าง 20:26 มี readback. หลักฐานสอดคล้องกับ LAN Direct deploy แต่ไม่มี stdout/exit status ของ deploy หรือ Runtime SHA ที่ตรงกันในไฟล์ที่ตรวจ. Snapshot ใน docs มี SHA รุ่นก่อน จึงยืนยัน exit 0, เงื่อนไข verify() และ process ล่าสุดได้จาก Host ตาม J. ถ้า runtime ล่าสุดทำงานตรงแล้วไม่ต้อง deploy/restart ซ้ำ
- **Legacy** Eye Center สอง unit ถูก mask ไป /dev/null. ยังมีไฟล์ dobot-magician.service พร้อม drop-in; active สดยัง BLOCKED. ExecCondition เช็กสาม unit ก่อนเริ่ม. Backup archive และโฟลเดอร์ backups/legacy-autostart-retired.VVZ3zZ ยังอยู่. สถานะ legacy process ที่รันนอก systemd, port/ROS publisher/serial/USB conflicts ยัง BLOCKED
- **Software** Python syntax ผ่าน 17 ไฟล์, bash -n ผ่าน, JavaScript inline ผ่าน JavaScriptCore 4.1. Unit/simulation **21/21 ผ่าน** เท่าผลเดิม 21. ครอบคลุม allowlist, session/CSRF, API/WS handler จำลอง, read-only serial, motion rejection/arbitration/stop latch และ motion simulation. Full suite 23 กรณี มีอีก **2 BLOCKED** (LAN Direct และ HTTPS) ตั้งแต่ socket.socket() ที่ tests/test_ros_integration.py:42. ไม่มีผลการรัน HTML ใน browser จริงหรือ ROS-to-web สดรอบนี้

## B. LAN Direct Control

- [station.yaml](config/station.yaml) ตั้ง 172.30.10.101:8080 และ 172.30.10.102/32; backend เพิ่ม 127.0.0.1/32. 172.30.10.102 คือ IP ที่ตั้งไว้ ต้องตรวจ TCP peer จาก journal เพื่อยืนยัน IP ของเครื่องผู้ควบคุมจริง. Tailscale เป็นคนละเส้นทางและช่วง CGNAT ไม่เข้าชุด private IPv4 ที่ DirectAccess ใช้
- LAN Direct ใช้ HTTP และซ่อน login/logout. GET /api/session สร้าง HttpOnly / SameSite=Strict cookie ผูก TCP peer อัตโนมัติ. ซอร์สและ handler จำลองยืนยันการออกแบบที่ไม่ต้องใช้ username, password, HTTPS certificate หรือ SSH tunnel. การเปิดจาก LAN จริงยัง BLOCKED
- Backend ตรวจ TCP peer ตั้งแต่ก่อน route และไม่ใช้ forwarded IP. ตรวจ Host, same Origin สำหรับ POST/WS, session และ CSRF สำหรับคำสั่งทั่วไป. /ws/status ส่งสถานะแบบอ่านอย่างเดียว. Stop ตรวจ peer และ Origin แต่ไม่ต้องมี session/CSRF. Unit test พบการปฏิเสธ peer/Origin/CSRF ผิดและ WS ไม่มี session. การตรวจจากเครื่องนอก allowlist จริงยัง BLOCKED

## C. Hardware Status

**Dobot.** sysfs อ่าน CP2102N 10c4:ea60 ที่ 12 Mb/s, cp210x/ttyUSB0. [ร่าง 20:26](config/station.commissioning.local.yaml) บันทึก USB by-id, firmware **3.7.0**, TCP **47.653, 0, −8.798 mm / 0°**, joints **0, 5.920, 76.735, 0°**. ร่างไม่มี peer, alarm หรือ suction. [Hardware Diagnostics](docs/hardware-diagnostics.md#dobot-magician) มีหลักฐานเดิม alarm bitmap ศูนย์, suction off, 115200 8N1 exclusive, TX/RX checksum ผ่าน, พอร์ตเปิดโดย backend เพียงตัวเดียว และ Test Connection จริง. รอบแก้เฟรมแรกเดิม **150/150 ใน 30.03 s, mean 9.49 ms, timeout 0, invalid 0** หลัง retry 16 ครั้ง; รอบเดิมก่อนแก้ได้ 138/147. ยังไม่ทราบต้นเหตุความล่าช้าที่ระดับ hardware. Permission, owner, Connect ผ่าน LAN และ benchmark สดยัง BLOCKED

**Orbbec.** sysfs เห็น depth VID:PID 2bc5:0614 ที่ **5000 Mb/s**. Camera log ล่าสุดระบุ **SV1301S_U3, RD3013, ROS wrapper 1.5.22, SDK 1.10.37**. ตั้ง RGB 640×480, depth ต้นทาง 640×400, เป้าหมาย 30 FPS ทั้งสอง, registration HW. ร่าง 20:26 แสดง registered RGB-D **640×480**, camera_color_optical_frame, 16UC1 **1 mm/unit**, K fx/fy **453.613**, cx/cy **326.107/244.074**. RGB **30.12**, depth **25.07**, paired **25.08 FPS**, invalid เต็มภาพ **45.06%**, skew ตัวอย่าง **37.68 ms**. Auto exposure/AWB true, AWB readback 1, exposure 157, gain 0, WB 4600 ในร่าง

| สถิติ skew | คู่ | Median | P95 | Max | เทียบ baseline |
|---|---:|---:|---:|---:|---|
| Baseline เดิม | 300 | 14.27 ms | 40.24 ms | 43.54 ms | — |
| เดิม รอบ exposure priority | 300 | 23.71 ms | 42.47 ms | 44.64 ms | ลดลงทั้งสามค่า |
| เดิม รอบแสงใช้งานได้ | 50 | 20.69 ms | 26.50 ms | 42.88 ms | median แย่ลง; P95/max ดีขึ้น; จำนวนคู่ต่างกัน |
| Runtime รอบนี้ | ไม่มีชุดสด | — | — | — | ข้อมูลไม่พอ เทียบใหม่ด้วย 300 คู่ |

ชุดเดิมยืนยันภาพ Dashboard ตรงกับ ROS Orbbec และเคยพบความสว่าง P95 4/255 ก่อนกลับมา 224–225/255 ภายใต้แสงใช้งาน. รอบนี้ยังยืนยัน brightness และ publisher สดไม่ได้. [หลักฐานกล้อง](docs/hardware-diagnostics.md#orbbec-rgb-d) · [หลักฐานหลังแสงใช้งาน](docs/vision-validation.md#หลักฐานที่สถานี)

## D. Dashboard Button Status

HTML/JS controls เริ่ม disabled จนมี status/session. ตารางใช้สถานะที่คาดจากซอร์สเมื่อมี session, Commissioning, IDLE และ disarmed. Browser/ปุ่มสด **BLOCKED** ทุกปุ่มในรอบนี้ เว้นแถวที่เป็นงาน LOCAL/NOT IMPLEMENTED และงาน Motion ที่ตั้งใจ **NOT TESTED**. ตัวรับคำสั่งหลายตัวตอบ HTTP 200 เมื่อเข้าคิว จึงต้องตรวจค่า/status ปลายทางก่อนถือว่าทำงานสำเร็จ. UI แสดง title, เหตุผลรวมของปุ่ม และผล API; งาน asynchronous แสดงผลใน status/diagnostics

| ปุ่ม / การแสดงผล | Frontend → Backend → งานจริง | Clickability / เหตุผลที่ปิด | หลักฐานผล |
|---|---|---|---|
| Connect (ปุ่ม) | connect → /api/command → Cycle.connect → serial read-only + status | Commissioning/Operation, disarmed, IDLE หรือ FAULT; ขาด USB/สิทธิ์/คำตอบแสดง robot error | Unit read-only wire ผ่าน; ร่างล่าสุดมี connected/TCP, ยังไม่ผูกกับ click/peer |
| Disconnect (ปุ่ม) | disconnect → command → ปิด readback | IDLE/FAULT และต้อง connected | Handler จำลองผ่าน; กดจริงสด BLOCKED |
| Test Connection (ปุ่ม) | test-connection → test_serial → name, firmware, pose, alarms, suction และ TX/RX report | IDLE/disarmed; ดู serial checks | ทดสอบ backend จริงในรายงานเดิม, สด BLOCKED |
| Read TCP (ปุ่ม) | read-tcp → connect/poll_robot → GetPose status | เหมือน Connect; เปิด reader เมื่อยังไม่เปิด | ร่างล่าสุดมี TCP; กดจาก LAN สด BLOCKED |
| Read Joint Feedback (ปุ่ม) | read-joints → connect/poll_robot → joints[0:4] | เหมือน Read TCP | ร่างล่าสุดมี feedback 4 แกน |
| Read Alarm Status (ปุ่ม) | read-alarms → connect/poll_robot → GetAlarms | เหมือน Read TCP | ผลเดิม alarm clear; ร่างล่าสุดไม่มีค่า |
| Select Color (รายการ) | onchange → red / sample-red / station-color / select-taught-color → Tracker LAB | IDLE/FAULT; sample-red ต้องมี RGB และพื้นผิวสีแดง; station-color ต้องมี LAB ใน active profile; Custom อยู่ใน saved colors | Unit ผ่าน; Custom อยู่บนดิสก์และมีผลเดิม |
| Teach Color (ปุ่มและ click ภาพ) | /api/teach-frame → ภาพ+stamp → teach-color → teach_lab | IDLE, fresh RGB, ชื่อ, จุด และ frame ที่ยังใช้ได้; tooltip/API ระบุเหตุ | ผลเดิม Teach Custom; มีผลบันทึกสีชื่ออื่นเวลา 20:26 |
| Save Taught Color (ปุ่ม) | save-color → ตรวจ fresh contour หลัง Teach → atomic replace colors.local.json | ปิดจนมี contour หลัง Teach และ disarmed | Unit ผ่าน, ไฟล์เวลา 20:26 มีสอง entries; ตรวจความถูกต้องกับวัตถุอีกครั้ง |
| Camera Auto Exposure (ปุ่ม) | camera-auto → ROS SetBool สำหรับ exposure และ AWB | IDLE, live RGB, ไม่ pending; ROS errors แสดงใน Diagnostics | ร่างล่าสุดมี auto AE/AWB; หลักฐานสดของการกด BLOCKED |
| Save Camera Configuration (ปุ่ม) | save-camera → ตรวจ AE/AWB/brightness → atomic replace orbbec.yaml | IDLE, RGB สด, AE/AWB confirmed และแสงผ่าน | orbbec.yaml ถูกเขียน 20:26 และ flags true, runtime verification BLOCKED |
| Target Detection (ค่าบนหน้า/contour) | frame observer → Tracker.detect → /ws/status + /frame.jpg | ทำงานอัตโนมัติเมื่อมี RGB/LAB; ไม่มีปุ่ม Start Detection แยก | เป้าจริงเดิม; สด BLOCKED |
| Tracking Preview (ค่าบนหน้า) | Cycle.preview_correction → PID, pixel error / optional Cartesian | P preview เมื่อมีเป้า; mm ต้องมี calibration, frame และ TCP ผ่าน; หายแล้วล้าง | Unit และ trace จริงเดิม; mm ยังไม่พร้อม |
| Guided Commissioning (ลิงก์และ workflow) | ลิงก์ภายใน, Back/Next, render จาก status; ไม่มี RPC สำหรับเปลี่ยนขั้น | ดูข้อมูลสดตาม session; ความพร้อมต่อขั้นแสดงเหตุผล | Draft ล่าสุดยืนยันผลบันทึกข้อมูล; browser walkthrough BLOCKED |
| Capture Current Pose | ใช้ Read TCP และ Capture Observation/Capture Current TCP ใน workflow เดียวกัน; ไม่มี API capture-current แยก | Read TCP เปิด readback; การจับท่าใช้เงื่อนไขด้านล่าง | TCP ที่อ่านพบในร่าง; observe_pose ในร่างยัง null |
| Capture Observation Pose (ปุ่ม) | capture-observation → fresh poll → pose_candidate | IDLE, connected, TCP ใช้ได้, alarm clear, suction off | Handler จำลองผ่าน; การจับ candidate จริง NOT TESTED รอบนี้ |
| Approve Observation Pose (ปุ่ม) | approve-observation + confirmed → ตรวจ pose เดิมอีกครั้ง → เขียนโปรไฟล์ | Operation, session owner, verified station, candidate, readback ไม่เปลี่ยน | ตรวจซอร์ส; ยังล็อก |
| Save Draft Station Profile (ปุ่ม) | submit → /api/commissioning-draft → ตรวจ bounds และ atomic write | IDLE/disarmed, operator session; form รายงาน bounds ผิด | Handler จำลองผ่าน และมีไฟล์ร่าง 20:26 |
| Station Profile Validation (รายการ) | Station constructor + readiness/missing fields จาก status; validation bounds ใน draft API | แสดงกระบวนการตรวจอัตโนมัติ; NOT IMPLEMENTED เป็นปุ่ม Validate แยก | Active profile ไม่ผ่าน motion validation |
| Auto Jacobian (ปุ่ม) | auto-jacobian + confirmation → Cycle.start/identify_jacobian | Operation + H; UI แสดง blocker | Simulation ผ่าน; Motion จริง NOT TESTED |
| Save Jacobian (ปุ่ม) | save-jacobian + confirmed → รายงาน candidate → save/reload | Operation + owner, verified station และ candidate | Simulation ผ่าน; ไม่มี measured matrix จริง |
| Start Tracking (ปุ่ม รวม Test X/Y) | track / track-x / track-y + confirmed → Cycle.run/process | Operation + H; ปิดในโปรไฟล์ปัจจุบัน | Simulation ผ่าน; Motion จริง NOT TESTED |
| Stop Tracking / Stop (ปุ่มเดียว) | stop → cancel → clear pending tasks → halt; ถ้ามี motion adapter ส่ง force-stop/clear queue และตรวจ TCP/joints | LAN Direct พร้อม live access; ยอมรับข้าม owner; WS หลุดจะปิดปุ่ม | Unit ผ่าน; ไม่ส่ง Stop ไปสถานีรอบนี้; stop จริง NOT TESTED |
| Start Track and Grab (ปุ่ม) | start + confirmed → Cycle.process/pick_place | Operation + H; ปิดในโปรไฟล์ปัจจุบัน | Simulation สองรอบ; จริง NOT TESTED |
| Reset Fault (ปุ่ม) | reset → ตรวจ stop_unconfirmed → Cycle.halt reset | เฉพาะ FAULT ที่ยืนยัน stop แล้ว; IDLE แจ้งไม่มี fault | Stop latch unit ผ่าน; ไม่สร้าง Fault จริง |
| Operation Mode (แสดง current mode) | CLI → control.sock → LocalConsole + DirectAccess.select_mode | NOT IMPLEMENTED เป็นปุ่มเปิดบนเว็บ; ต้องใช้ local active seat | ซอร์ส/authorization จำลองตรวจแล้ว; ไม่เรียก operation จริง |
| Release Motion Control (ปุ่มเมื่อเป็น owner) | /api/release-motion → owner และ idle checks | ขณะหยุดและผู้ส่งเป็น owner | Unit authorization ผ่าน; สด BLOCKED |
| Download Diagnostics / Trace / Draft (ปุ่ม) | สองปุ่มแรก export client status/trace; draft GET /commissioning-draft.yaml | ใช้ข้อมูล status หรือ session; draft ต้องมีไฟล์ | ร่างไฟล์มีจริง; browser export สด BLOCKED |
| Login / Logout / HTTPS link | UI/route สำหรับโหมด authenticated เดิม | ซ่อนใน Direct; login/logout route ปิด | Unit Direct ผ่าน; ไม่ใช่ขั้นตอนการใช้งาน LAN Direct |

[Frontend](dobot_vision/dashboard.html#L735) · [HTTP handlers](dobot_vision/__main__.py#L293) · [Cycle worker](dobot_vision/cycle.py#L793)

## E. Vision and Tracking

- **Custom** มี LAB **[198,86,145]–[249,111,177]** ตรงผล Teach วัตถุเหลืองเขียวเดิม. อีก entry และร่างล่าสุดเป็น LAB **[6,115,101]–[48,140,125]** คนละช่วงสี. ยังไม่มีภาพยืนยันว่า entry หลังคือวัตถุเดียวกัน ให้เลือก Custom ก่อนวัดและประเมิน contour ด้วยตา. Teach ใช้ภาพมี stamp, patch 13×13, percentile LAB และ margin. Save ต้องพบ target บนเฟรมสดหลัง Teach และบันทึกไฟล์เก็บไว้ข้ามรอบ. Saved color ต้องเลือกเพื่อใช้ใน session รอบใหม่ตาม startup logic; โปรไฟล์สีสถานีเป็นคนละเงื่อนไขสำหรับ grasp
- **ตรวจเป้า** Gaussian/threshold/morphology → contour/area → centroid และ bounding box. เกณฑ์ association 70 px ต่อเฟรม; ตอนเริ่มเลือก target ซ้ายสุดที่เข้าเกณฑ์ และระหว่าง lock เลือกอันใกล้สุด. จึงมีโอกาสจับพื้นหรือวัตถุสีคล้ายหาก contour เข้าเกณฑ์. Trace เดิม 218 ตัวอย่างที่เป้านิ่งใช้ ID 25; snapshot สองตำแหน่งมีคนละ ID จึงยังพิสูจน์ continuity ตลอดซ้าย→กลาง→ขวา→กลางไม่ได้
- **Depth/preview** ผลเดิมที่ (317,239) มี Camera XYZ ≈ (−3.74, −1.99, 188) mm; ROI เป้าจริงเดิม valid 100%, span สูงสุด 1 mm. ใช้ depth ที่อยู่ใน contour, ตรวจ fraction/ช่วง แล้ว median และ deproject ด้วย CameraInfo. PID preview ที่กลางเป็นศูนย์และนอกกลางมี output. Cartesian ยังว่างเพราะไม่มี calibration. ซอร์สและ unit แสดงว่าเมื่อเป้าหาย จะล้าง target ID, pixel/depth/XYZ และ proposed preview และรีเซ็ต PID; หากติดตามแขนจริงจะขอหยุดและตรวจการหยุด. การถอนวัตถุจริงและ false-positive check ยังไม่มีผลรอบนี้
- **Auto Jacobian** preflight ตรวจท่า observation, fresh/stable RGB target, probe envelope และเส้นทางไปกลับที่จำกัดด้วย joint/workspace/step. เก็บ TCP กับ centroid ก่อน/หลังการเดิน ±X/±Y สองรอบ, ตรวจแกน/ทิศ, cross-axis และ Z leakage, yaw, การคืน baseline และขนาด pixel shift. Least squares ด้วยสี่ตัวอย่างแรก, ตรวจสภาพ matrix condition ≤10 ซึ่งกั้น rank-deficient และ residual ของทั้งสองรอบ. แสดงผลให้อนุมัติต่างหาก แล้วบันทึก signed px/mm พร้อม resolution และ radius ที่วัดได้และโหลดกลับ. ยังไม่มี matrix วัดจริง; รอบนี้ไม่มีการ probe แขน
- **Continuous Tracking** ใช้ ROI สี RGB/target/TCP feedback และ motion model เมื่อ active. PID อัปเดตจากภาพใหม่และใช้ signed inverse mapping ไปคำสั่ง XY จำกัดพื้นที่; ที่ centered จะรีเซ็ต PID แต่ยังรับเฟรมต่อ เมื่อเป้าย้ายจะคำนวณใหม่. Queue จำกัดหนึ่งคำสั่ง worker และ controller ตรวจ TCP, joints, queue index และ stoppage. Color Tracking ใช้ saved color ได้ ไม่ต้องมี registered depth หรือ Camera-to-Tool ถ้าเงื่อนไข Tracking ครบ. Motion ในสถานีนี้ยังไม่ได้พิสูจน์

[Tracker/PID/Jacobian](dobot_vision/vision.py) · [หลักฐานเป้าจริงเดิม](docs/vision-validation.md#การติดตามใน-idle) · [trace เป้าจริง](docs/evidence/vision-validation-2026-12-04/real-target-trace.jsonl)

## F. JetArm Compatibility

โฟลเดอร์ /home/jetson/jetson_nano_ros2 มีเฉพาะ log. ใช้ clone ใน dependencies/JetArm-reference ที่ตรวจ commit ได้ **c7edece7caf8009ecb34c27b196d9a5f394aac15**

| พฤติกรรม | Hiwonder JetArm ที่ตรวจใน clone | Dobot AI Vision |
|---|---|---|
| Color servo | แปลง error ภาพด้วย PID ไป yaw/pitch servo และ clear PID ที่กลาง | LAB + PID/normalized preview, signed Cartesian XY และ feedback; simulation ยืนยัน track ต่อหลังอยู่กลาง |
| RGB-D localization | จับคู่ภาพและ intrinsics, ใช้ depth ROI และ hand-to-camera/end pose; มีค่า fallback 0.15 m ในตัวอย่าง | registered depth ROI ใน contour และ median พร้อม validity; ไม่มี fallback depth สำหรับ grasp; ใช้ transform ที่ตรวจรับ |
| Pick/place | คำสั่ง servo, gripper, IK และท่าที่กำหนดในตัวอย่าง | Cartesian slots, suction feedback, route preflight, กลับ observation และ repeat; จำลองผ่าน |
| การใช้งานสถานี | ROS nodes/services และระบบ servo ของ JetArm | LAN Dashboard, Magician protocol, local authorization และ interlock ของสถานี |

ความสามารถลำดับงานใกล้กันในซอร์ส แต่ **ยังยืนยันไม่ได้ว่า Dobot ใช้งานเหมือน JetArm บนแขนจริง** เพราะยังขาด supervised tracking, 3D trial และ repeat cycle. [อ้างอิงใน Workspace](dependencies/JetArm-reference/src/example/example/rgbd_function/include/track_and_grab.py)

## G. Station Configuration

launch ใช้ config/station.local.yaml ถ้ามี มิฉะนั้น config/station.yaml. รอบนี้ไม่พบ local active profile. station.observed.yaml และ station.commissioning.local.yaml เป็นหลักฐาน/ร่าง; main ปฏิเสธการใช้ชื่อร่างเป็น active profile. การบันทึกร่างคง motion.verified และ vision.lab_verified เป็น false ใน template ปัจจุบัน. Draft ไม่เปิด motion และไม่มีการโหลดเอง. โปรไฟล์ active ที่พบมี LAN, ROS topics, camera defaults, color/association/depth limits และ vision.lab=null/vision.lab_verified=false. Guided Commissioning อ่านและแสดง firmware, USB identity, TCP, joints, intrinsics, resolution, frame, depth scale, target/LAB และ camera controls; ตัวอย่างค่าจริงใน C มาจาก saved draft. ร่างปัจจุบันเก็บ identity, frame และ LAB ที่เลือก แต่ observe/workspace ยัง null

| ค่าที่ต้องตรวจรับ | Configuration field | สถานะและเหตุผล |
|---|---|---|
| อนุญาตสถานีและทดสอบการหยุด | motion.verified, motion.stop_verified | ขาดใน active / false ในร่าง; gate ก่อน Operation |
| Dobot/กล้องในสถานี | motion.port, motion.camera_frame | ค่าที่ตรวจพบในร่าง ยังต้องผูก serial identity และ optical frame ใน active |
| physical interlock และ vacuum | motion.feedback_path, motion.feedback_max_age_s | ขาด; ตัวเชื่อมที่ใช้สัญญาณวงจรจริงต้องเขียน permit/vacuum แบบ atomic และสด ≤0.5 s |
| Workspace และข้อจำกัดข้อต่อ | motion.workspace_mm, motion.joint_limits_deg | ขาด; ใช้จำกัดจุดและเส้นทาง |
| กลไกและ feedback model | motion.kinematics_mm, motion.joint_map, motion.elbow_branch, motion.model_tolerance_deg | ขาด; ตรวจความสอดคล้อง TCP/มุมจริงและขีดจำกัด |
| ท่าตั้งต้น | motion.observe_pose_mm_deg | null ในร่าง; capture จากแขนอย่างเดียวและอนุมัติท่าที่ผ่านตรวจรับหลัง Operator gate |
| Probe distance และ calibration | motion.jacobian_probe_mm, motion.image_jacobian_px_per_mm, motion.image_jacobian_resolution, motion.image_jacobian_radius_mm, motion.tracking_axes_verified | ขาด; probe ที่รับรองต้อง >1.6 mm และ ≤ tracking_step_mm พร้อม path check. ใช้ signed matrix วัดจริง; ซอร์สยังรองรับ tracking_axes แบบเดิมเมื่อผ่านตรวจรับ |
| PID และ motion step | motion.pid_gains, motion.tracking_step_mm, motion.max_segment_mm | ขาด; measured Jacobian path รองรับ default P-only ถ้าไม่กำหนด gains; limits ยังต้องวัดและยืนยัน |
| Speed/timeout | motion.velocity_mm_s, motion.acceleration_mm_s2, motion.move_timeout_s | ขาด; adapter อ่านกลับ parameter และบังคับเวลารอเสร็จ |
| Payload | motion.tool_mass_g, motion.payload_limit_g, motion.part_mass_g | ขาด; tool/payload สำหรับ tracking; part mass เพิ่มสำหรับ grasp |
| สีสถานีสำหรับ grasp | vision.lab, vision.lab_verified | null/false ใน active; ต้องตรวจชิ้นงานจริงและสีพื้นภายใต้แสงสถานี |
| Transform/หัวดูด | motion.tool_from_camera, motion.hand_eye_verified, motion.cup_z_offset_mm | ขาด; ต้องวัด optical→TCP และความต่างตำแหน่งดูด เพื่อคำนวณจุดหยิบจริง |
| หยิบ/วางและ collision clearance | motion.pick_xy_mm, motion.pick_surface_z_mm, motion.place_pose_mm_deg, motion.clearance_mm, motion.safe_z_mm | ขาด; ตรวจพื้นที่หยิบ จุดวาง ระยะยก ผ่านสิ่งกีดขวางจริง และเส้นทางกลับ |
| ผลทดลองตามลำดับ | motion.tracking_verified, motion.approach_verified | false ในร่าง; อนุมัติเมื่อผ่าน supervised tracking และ approach แบบ suction off ตามลำดับ |

[ตัวอย่างโปรไฟล์](config/motion-profile.example.yaml) · [ตัวตรวจโปรไฟล์](dobot_vision/station.py#L34) · [การสร้างร่าง](dobot_vision/__main__.py#L107)

## H. Motion Readiness

| คำสั่ง | ผล | สิ่งที่ล็อก / สิ่งที่ต้องผ่าน |
|---|---|---|
| Operation Mode | BLOCKED | เริ่ม Commissioning เสมอใน LAN Direct. คำสั่ง `/usr/bin/python3 -m dobot_vision operation` ต้องมาจาก Unix peer PID ของ active non-remote logind session ที่มี seat; ต้อง IDLE/disarmed, queue ว่าง, stop ยืนยันแล้ว, ไม่ monitor-only, มี verified station และ feedback permit จริงพร้อม vacuum off |
| Auto Jacobian | BLOCKED | Operation + browser session/owner + confirmed, verified safe station และ stop, observation ที่อนุมัติ, probe distance และเส้นทาง, สด RGB/frame และเป้านิ่ง, แสงใช้ได้, TCP สด alarm clear/suction off |
| Start Tracking / Test X/Y | BLOCKED | Operation + gate สถานีและ stop, approved observation/envelope, signed calibration ที่ตรวจรับ, saved หรือ verified LAB, fresh RGB/target/TCP, frame/resolution ตรง. ไม่ขึ้นกับ hand-eye |
| Test Approach Without Suction | BLOCKED | เงื่อนไข tracking/3D, verified tracking, hand-eye, verified station LAB, registered depth ที่ใช้ได้, geometry/safe Z และ path ไปกลับ; ยังไม่ต้องผ่าน approach มาก่อน |
| Start Track and Grab | BLOCKED | ข้อกำหนดของ approach รวมถึงผล approach_verified, transform/offset/พื้นที่หยิบวาง/clearance/payload จริง, interlock/vacuum feedback |

**โหมด** Monitor ให้ดู RGB/depth, status, diagnostics/trace และ Stop; backend ปิดคำสั่ง commissioning. Commissioning เพิ่ม read-only robot, Teach/Select, camera settings, capture และ draft; ไม่มีสิทธิ์ motion. Operation เพิ่ม approval, probe, tracking และ grasp โดย gate รายคำสั่ง. สลับกลับ monitor/commissioning จาก operation ยกเลิก grant และสั่งหยุด. ตรวจ code และ unit authorization เท่านั้น ยังไม่ได้สลับโหมดจริง

**Track and Grab** มี DETECT → TRACK → CENTER → STABILITY → DEPTH → 3D localization → PRE-GRASP/APPROACH → SUCTION → LIFT → PLACE → RETURN → REPEAT ในซอร์ส. ช่วง lift/retreat รวมใน transfer/retreat waypoints; ชื่อ phase บน UI ไม่ได้แยกทุก transition. Median depth ที่ผ่าน ROI และ intrinsics สร้าง Camera XYZ, rigid optical→TCP และ TCP→base ให้ Robot XYZ. ตรวจ pick region, cup offset, safe-Z, payload และทุก segment ของเส้นทางก่อนคำสั่งแรก. Vacuum ต้องอ่านกลับจากทั้ง controller และ vacuum switch; กลับ observation และเริ่มตรวจต่อ. Simulation ยืนยันสองรอบ, vacuum loss และ approach ไม่เปิดหัวดูด. แขนจริงยังไม่มีหลักฐาน robot base XYZ, grasp tolerance, lift/place/return หรือ repeat cycle

[Motion gates](dobot_vision/cycle.py#L115) · [Workflow](dobot_vision/cycle.py#L688) · [Local authorization](dobot_vision/lan.py#L18)

## I. Safety Status

| หัวข้อ | สิ่งที่ตรวจได้ | สิ่งที่ค้าง |
|---|---|---|
| Startup prevention / Restart | constructor ไม่มี serial reader หรือ arm, IDLE; DirectAccess เริ่ม Commissioning; unit test จำลองผ่าน | journal สดต้องยืนยัน startup line; ห้าม restart เพื่อเช็กเพียงอย่างเดียว |
| Monitor Only / authorization | DOBOT_VISION_MONITOR_ONLY=1 ปิด Motion และ Operation; allowlist ให้เข้า Dashboard แต่ยังต้อง local authorization, confirmation และ per-command gates | effective runtime flag และ logind seat จริงยัง BLOCKED |
| Physical interlock / Emergency Stop | feedback ตรวจ file type, age, permit และ vacuum; invalid/stale ถูกกั้น; fail-closed unit ผ่าน | ไม่มี feedback producer ที่ยืนยันและไม่มีผล physical stop/E-stop ใน Audit; ต้องตรวจวงจรกับสถานีจริง |
| Workspace / joint / speed / step / collision | ตรวจ limits, inverse kinematics, joint disagreement, path samples/step/yaw; parameter readback; path corridor สำหรับ grasp | ต้องวัด limits/speed, fixture, สิ่งกีดขวาง, payload และ clearance จริง. ซอร์สไม่มี collision map/fixture sensor อิสระ |
| Camera, TCP, motion timeout | age ภาพ 0.45 s ตามโปรไฟล์, optical frame/resolution gate, fresh idle TCP ≤1 s, serial response และ movement deadline | ทดสอบ end-to-end stop latency, serial/camera fault บนสถานีภายใต้แผนอนุญาต |
| Target loss / invalid depth | Tracking stop เมื่อ target หายหรือ stream stale; preview ล้าง output; grasp งด localization/เข้าหาเมื่อ depth ใช้ไม่ได้; simulated cases ผ่าน | ถอนเป้าจริงใน IDLE และทดสอบ stop แบบกำกับในรอบ Motion |
| Arbitration / Stop จากอีก session | grant/revision ผูก owner เดียว, queue max 1, allowlisted peer อื่นส่ง Stop ได้; Stop ล้าง queue, force-stop + confirm TCP/joints; unit ผ่าน | ต้องยืนยันบน LAN/แขนจริง. การปิด browser ไม่ได้ revoke grant ที่กำลังถือโดยอัตโนมัติ; Stop/Release และ physical stop เป็นคนละเหตุการณ์ |
| Fault recovery | stop ที่ยืนยันไม่ได้ค้าง FAULT และ reset ถูกปฏิเสธ; FAULT อื่น reset ได้เมื่อ disarmed | ต้องทดสอบ fault recovery จริงหลังตรวจรับ stop; รอบนี้ไม่สร้าง fault |

## J. Remaining Tasks

### 1. ยืนยัน Runtime และ legacy บน Jetson Host ก่อนทำอย่างอื่น

รันด้วยบัญชีบริการบน Host จริง เก็บผลไว้กับรอบตรวจ

```bash
cd /home/jetson/dobot_vision_ws
/usr/bin/python3 -B -c 'from dobot_vision.__main__ import source_version; print(source_version())'
systemctl --user show dobot-vision.service -p FragmentPath -p DropInPaths -p EnvironmentFiles -p ActiveState -p SubState -p UnitFileState -p MainPID -p ControlGroup -p ExecMainStartTimestamp -p NRestarts
systemctl --user cat dobot-vision.service
unit=$(systemctl --user show dobot-vision.service -p FragmentPath --value)
test -n "$unit" && cmp deploy/dobot-vision.service "$unit"
systemctl --user status dobot-vision.service --no-pager
systemctl --user status dobot-magician.service dobot-eye-center-live.service dobot-eye-center-camera.service --no-pager
journalctl --user -b -u dobot-vision.service --no-pager -n 160
ss -ltnp '( sport = :8080 )'
pgrep -af 'orbbec_camera_node|dobot_vision|dobot.eye.center|dobot.magician'
ip -4 -o addr show
ip route get 172.30.10.102
getent ahostsv4 jetson-dobot
tailscale ip -4
tailscale status
curl --noproxy '*' -fsS http://127.0.0.1:8080/api/status | /usr/bin/python3 -m json.tool
/usr/bin/python3 -m dobot_vision status
```

ใช้ status/cgroup หา backend/camera PID. ตรวจค่า env ของ backend ด้วย `tr '\0' '\n' < /proc/<BACKEND_PID>/environ` โดยแทนเลข PID จริงและกรองแสดงเฉพาะ ROS_DOMAIN_ID, ROS_AUTOMATIC_DISCOVERY_RANGE, DOBOT_VISION_WEB_ACCESS, DOBOT_VISION_MONITOR_ONLY และ DOBOT_VISION_LAN_ALLOWLIST. ตรวจ source_sha256 เทียบค่าใน A, access.direct, operating_mode, phase, motion_active, arm_connected, stop_unconfirmed และ startup journal. ถ้ามีผู้ใช้อ่าน robot อยู่ arm_connected ปัจจุบันอาจเป็น true ได้ ให้ใช้ log/หลักฐานตอนเริ่มยืนยัน disarmed. ใช้ journal ตรวจ errors และ PIDs ปัจจุบัน; .service ที่ติดตั้งตรงและถูก enable ยังไม่ได้บอกว่ากำลัง active. ตรวจ stdout เดิมของ deploy หากต้องยืนยัน exit status. หาก SHA ตรงและ runtime ปกติ ข้ามการ deploy/restart. หากยืนยันปัญหา config/เวอร์ชันแล้ว แก้จาก deployment flow ใน README หลังได้รับอนุญาตเท่านั้น

บนคอนโซลจริงตรวจ `loginctl show-session "$XDG_SESSION_ID" -p Active -p Remote -p Seat` สำหรับการตรวจ logind แบบอ่านอย่างเดียว. เงื่อนไขของ Operation คือ Active=yes, Remote=no และ Seat มีค่า. การตรวจนี้ยังไม่ส่งคำสั่ง operation

### 2. ยืนยัน LAN และปุ่มอ่านอย่างเดียวจากเครื่องควบคุม

- บน controller Linux ใช้ `ip route get 172.30.10.101` หรือหน้า Network ของ OS เพื่ออ่าน source IP และ interface. ต้องเป็น route LAN. Host ใช้ `ss -tnp '( sport = :8080 )'` ตอน browser มี WebSocket และ journal บรรทัด LAN dashboard action=… peer=… เพื่อเทียบ TCP peer. เปิด URL ทั้ง IP และ hostname จาก browser ใหม่ แล้วตรวจว่าไม่มี login, Network มี /api/session 200 และ /ws/status 101 พร้อมข้อมูลต่อเนื่อง. อย่าเก็บ cookie หรือ CSRF ลงหลักฐานที่แชร์
- ใช้คำสั่งด้านล่างจากเครื่องใน allowlist เพื่อตรวจหน้า/ภาพและ rejection ที่ไม่มีผลกับแขน. HTTP 403 สำหรับ Origin ผิด, HTTP 401 สำหรับ request same-origin ที่ไม่มี cookie. Unit test ครอบคลุม cookie มีแต่ CSRF ผิด; สำหรับ browser live ให้ตรวจ Network ของคำสั่งอ่าน status ว่ามี cookie และ X-CSRF-Token และใช้ status เท่านั้นหากทวน rejection
- ทำคำสั่ง GET และ POST status จากเครื่องนอก allowlist ที่ผู้ดูแลอนุญาตให้ใช้ทดสอบเส้นทาง. หากถึงเว็บต้องได้ 403 ทั้งคู่; ถ้า firewall ตัดก่อน HTTP ให้บันทึกข้อจำกัดและ TCP result. ไม่แก้ allowlist ให้กว้างขึ้นเพื่อทดสอบ

```bash
base=http://172.30.10.101:8080
for route in / /api/status /frame.jpg /depth.jpg; do
  curl --noproxy '*' -sS -o /dev/null -w '%{http_code} %{remote_ip}\n' "$base$route"
done
curl --noproxy '*' -sS -o /dev/null -w '%{http_code}\n' \
  -H 'Content-Type: application/json' -H 'Origin: http://example.invalid' \
  -d '{"command":"status"}' "$base/api/command"
curl --noproxy '*' -sS -o /dev/null -w '%{http_code}\n' \
  -H 'Content-Type: application/json' -H "Origin: $base" \
  -d '{"command":"status"}' "$base/api/command"
```

- ยืนยัน Commissioning/IDLE/disarmed และไม่มี controller อื่นใช้งาน แล้วกด Connect, Test Connection, Read TCP, Read Joint Feedback, Read Alarm Status และ Disconnect ตามลำดับ. เก็บ screenshot/Diagnostics ก่อน-หลัง, ตรวจ firmware, TCP/joints, alarms, suction, TX/RX และเหตุผลจริงของปุ่ม. คำสั่งอ่านทั้งสามใช้ GetPose/status ผ่าน worker เดียวกัน. Guided Commissioning ให้ดู diagnostics/trace และ capture candidate หากต้องการ; download draft ที่มีอยู่ได้. ทดสอบ live Auto Exposure/Save Camera, Save Taught Color และ Save Draft เฉพาะเมื่อผู้ปฏิบัติงานอนุญาตให้เปลี่ยน/บันทึกการตั้งค่าที่ปุ่มเหล่านั้นเขียน. รอบนี้ใช้ไฟล์ที่บันทึกอยู่เป็นหลักฐาน

### 3. เก็บ hardware evidence ที่ยังไม่ครบ

```bash
cd /home/jetson/dobot_vision_ws
lsusb
lsusb -t
id
ls -l /dev/serial/by-id/ /dev/ttyUSB*
fuser -v /dev/ttyUSB0
source /opt/ros/jazzy/setup.bash
source install/camera/local_setup.bash
export ROS_DOMAIN_ID=41 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
ros2 node list --no-daemon --spin-time 2
for topic in /camera/color/image_raw /camera/depth/image_raw /camera/color/camera_info; do
  ros2 topic info "$topic" -v
done
ros2 topic echo /camera/color/camera_info --once --qos-reliability best_effort
ros2 param get /camera/camera depth_registration
ros2 param get /camera/camera enable_color_auto_exposure
ros2 param get /camera/camera enable_color_auto_white_balance
audit_dir=$(mktemp -d /tmp/dobot-full-audit.XXXXXX)
/usr/bin/python3 -B -m deploy.audit_rgbd "$audit_dir" --pairs 300
curl --noproxy '*' -fsS http://127.0.0.1:8080/frame.jpg -o "$audit_dir/rgb-dashboard.jpg"
curl --noproxy '*' -fsS http://127.0.0.1:8080/depth.jpg -o "$audit_dir/depth-dashboard.jpg"
```

- ตรวจว่า ROS publisher ตรง /camera/camera ตัวเดียวต่อ topic; เทียบภาพ ROS/Dashboard, intrinsics, frame, scale, cadence/FPS, brightness, invalid depth และ median/p95/max ตาม C. ตรวจ USB ownership เพิ่มด้วย fuser ของ device node /dev/bus/usb/ ที่ lsusb ระบุ โดยไม่ปิด process
- **Serial 30 วินาที** ทำเมื่อ Dashboard Disconnect แล้ว, สถานีนิ่ง, ไม่มีผู้ใช้พอร์ต และมีหน้าต่างทดสอบที่ controller อื่นจะไม่ reconnect. ตรวจ fuser ก่อนเริ่ม. คำสั่งเดิมด้านล่างอ่านเท่านั้น เปิด exclusive และตรวจ fuser ซ้ำ. สรุป tcp_summary เทียบ 150/150 และตรวจ open/link_acquisition retries, TX/RX, no_rx, timeout, invalid. การที่โปรแกรมคืน 0 หมายถึงมีคำตอบ จึงต้องใช้ summary ตัดสินความเสถียร

```bash
/usr/bin/python3 -B -m dobot_vision.diagnose_serial --duration 30 > "$audit_dir/dobot-serial.jsonl"
tail -n 1 "$audit_dir/dobot-serial.jsonl"
fuser -v /dev/ttyUSB0
```

- ใน IDLE/disarmed เลือก **Custom** และให้ผู้ปฏิบัติงานเลื่อนวัตถุเหลืองเขียว **ซ้าย → กลาง → ขวา → กลาง → นำออก** ด้วยความเร็วที่กล้องคง association ได้. เก็บ Tracking Trace + ภาพ contour/bounds ทุกตำแหน่ง, ID ควรต่อเนื่องระหว่างย้าย, error/P กลับใกล้ศูนย์ตรงกลาง, ดู ROI/XYZ และพื้นหลังคล้ายสี. หลังนำออกต้องเห็น Lost, ID/XYZ/preview output ว่างและไม่มี proposed correction; ตรวจต่ออีกช่วงให้แน่ใจว่าพื้นโต๊ะไม่ถูกจับแทน. หากต้องบันทึก Teach ใหม่ให้ขอสิทธิ์เขียนก่อน
- รัน integration ที่ Sandbox ปิดกั้นจาก Host ด้วยชุดเดิม ซึ่งใช้ ROS domain 147, loopback port ชั่วคราว และภาพ/โปรไฟล์จำลอง

```bash
source /opt/ros/jazzy/setup.bash
cd /home/jetson/dobot_vision_ws
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m pytest -q -p no:cacheprovider tests
```

### 4. ตรวจรับ Motion ตามเงื่อนไขจริงในรอบแยก

1. ให้ผู้ดูแลสถานีวัดและตรวจรับฟิลด์ใน G, physical interlock/E-stop และพื้นที่/เส้นทางจริง แล้วอนุมัติโปรไฟล์ active. ตรวจ firmware/serial identity และความพร้อม homed ตามสถานี. ห้ามใส่ feedback, transform หรือ matrix สมมติและห้ามเปลี่ยน verification flags เพียงเพื่อให้ปุ่มเปิด
2. หลังตรวจรับและอนุญาตการเคลื่อนที่แยกต่างหาก ใช้ local active seat ทดสอบ Operation authorization, Stop ข้าม session, fault recovery และ capture/approve observation. วัด Auto Jacobian จริงแล้วตรวจและอนุมัติ matrix. ทดสอบ X/Y และ Continuous Tracking ในสภาวะกำกับ พร้อม centered→reposition และ target-lost stop
3. ขั้น 3D ใช้ transform, payload, measured depth/offset และเส้นทางที่ตรวจรับจริง. ทดสอบ approach/return แบบปิดแรงดูดก่อน. จากนั้นจึงทดลอง suction feedback และ pick/lift/place/return/repeat ภายใต้การอนุญาตรอบ 3D

## Readiness Score

ตัวตั้งนับเฉพาะ PASS ของเกณฑ์ที่ระบุในคอลัมน์ผล. เกณฑ์ด้าน implementation/unit นับได้เฉพาะเมื่อนิยามว่าเป็นเกณฑ์ซอฟต์แวร์ ส่วนเกณฑ์สดต้องมีหลักฐานจาก Host/แขนในรอบนี้. เกณฑ์ที่ระบุ historical-only, PARTIAL, BLOCKED, FAIL หรือ NOT TESTED นับเป็นศูนย์. คะแนนแยกมิติและใช้จัดลำดับงานเท่านั้น

| มิติ | PASS / จำเป็น | PASS | ยังไม่นับ |
|---|---:|---|---|
| Deployment | **3/8** | Source SHA, unit bytes/enable link, overlay | effective service/UID env; live process+uptime+restarts; port/HTTP; runtime SHA/startup; legacy isolation สด |
| LAN Access | **2/6** | private bind + /32 config, simulated allowlist/session/Origin/CSRF/WS | controller source route; HTTP no-login browser; WS สด; deny client สด |
| Hardware | **2/8** | sysfs CP2102N/ttyUSB0; sysfs Orbbec 5000 Mb/s | owner/permission; LAN readbacks; benchmark 30 s; RGB/Depth/CameraInfo สด; AE/AWB/brightness สด; 300-pair sync |
| Dashboard | **3/8** | Python/shell/JS syntax; handlers/unit; frontend wiring/gates | browser/render/status; hardware buttons; camera/teach actions; commissioning flow; real DDS+HTTP integrations |
| Vision | **2/7** | saved Custom ที่ตรง LAB เดิม; software detect/preview/loss | real teach-contour save; no false target; movement ID continuity; real target removal; depth ROI/XYZ สด |
| Station | **1/6** | draft isolation และ fail-closed loader | verified identity/pose; workspace/kinematic/joint limits; motion limits/payload; real interlock/stop; approved station LAB/profile |
| Tracking | **2/7** | centered/reposition/lost simulation; signed Jacobian fit/approval simulation | authorized Operation; approved observation; measured signed matrix; supervised axes/reposition; target-lost/stop จริง |
| Grasping | **2/7** | measured-depth/geometry validation ในซอฟต์แวร์; simulated repeat/vacuum loss/approach | verified transform/ROI→base; geometry, clearance/payload; approach จริง; vacuum stop จริง; pick-place-return-repeat จริง |
| Safety | **3/9** | startup/gating software; fail-closed feedback/limits software; owner/Stop/fault latch simulation | effective start mode/flags สด; real fail-closed interlock; physical E-stop; workspace/fixture/payload validation; live stop+timeout/loss; live cross-session/FAULT recovery |

## Final Decision

**DEPLOYED.** ยืนยันไฟล์ติดตั้งและหลักฐาน launch แต่ live runtime และการเข้า HTTP แบบไม่มี login จากเครื่องที่อนุญาตยังต้องยืนยันบน Host/LAN. หลักฐานสถานีแสดงว่าเคยอ่าน robot/Gemini, บันทึกสีและสร้างร่างได้ ผล click รายปุ่มสำหรับ runtime ล่าสุดยัง BLOCKED ตาม D. **Auto Jacobian, Approve/Save calibration, Continuous Tracking และ Track and Grab ยังล็อก** ด้วย Operation authorization และโปรไฟล์ที่ไม่ผ่านการตรวจรับ. ความสามารถซอฟต์แวร์เดินตามลำดับงาน JetArm แต่การทำงานเทียบเท่าบนแขนจริงยังไม่ได้พิสูจน์. ทำ J.1–J.3 เพื่อปิดช่องว่างแบบไม่เคลื่อนที่ ก่อนเริ่ม J.4 ภายใต้การอนุญาตแยก
