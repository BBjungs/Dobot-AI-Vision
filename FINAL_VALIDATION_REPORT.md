# Dobot AI Vision — Final Validation & Deployment Readiness

16 ธันวาคม 2026 · /home/jetson/dobot_vision_ws · Git HEAD `457b25c69af3a049803b47a52a683c3ce20c79be`

## Executive Summary

**ยังไม่พร้อมเปิด Motion หรือรับรอง Hardware Acceptance** การตรวจแบบจำลองและ handler ผ่าน 81 กรณี อีก 2 กรณีต้องทดสอบบน Host ที่เปิด socket ได้ ยังไม่ได้ยืนยันว่าโปรเซสจริงรันซอร์สชุดนี้ การอ่านสถานะและสร้างร่างโดยไม่มี GPIO ผ่านในซอฟต์แวร์ แต่ยังยืนยันความพร้อมใช้งานสดไม่ได้

แก้ปัญหาที่พิสูจน์ได้หนึ่งจุดใน Serial Diagnostics เมื่อพบ Alarm หรืออ่าน Alarm ไม่ได้ แล้วคำสั่งอ่านสถานะถัดไปได้ค่า clear เดิมระบบกลับมารายงาน IDLE โดยไม่มี fault ค้าง ตอนนี้เก็บเหตุแรกใน FAULT และยังแสดงข้อมูลล่าสุดได้ ไม่มีการแก้ schema, calibration, authorization, motion limits, PID หรือขั้นตอนสั่งแขน

## Source Code Verification และ Git Changes

| รายการ | ผล |
|---|---|
| SHA-256 จาก source_version() ก่อนรอบนี้ | `006e1db67f9e0be3108a8d69bef2f14d5fa310906b73ec30271ea373e3e6d7dc` ตรงกับ REFACTORING_REPORT.md |
| SHA-256 หลังแก้ | `34137a8ae064bbd5b7f62e7a701e7533680fd22a10bb08b0f44014331037aaae` คำนวณจาก Python ในแพ็กเกจ, Dashboard และ presets สองไฟล์ ใช้เทียบกับ runtime หลัง deployment |
| Git | ตรวจ status, staged และ unstaged diff ฐานเดิมรวมการปรับปรุงรอบก่อน ยังไม่มี staged changes หรือ commit ใหม่ 16 ไฟล์ tracked ที่แก้รวม +344/−147 เมื่อไม่นับ Log ที่กำลังเพิ่ม |
| การแก้เฉพาะรอบนี้ | dobot_vision/cycle.py ใน Cycle.test_serial, เพิ่มการทดสอบใน tests/test_native_monitoring.py และรายงานฉบับนี้ |
| ไฟล์ใหม่ที่ยังไม่ tracked | REFACTORING_REPORT.md, deploy/dobot-vision.logrotate, tests/test_native_monitoring.py และ FINAL_VALIDATION_REPORT.md ต้องรวมไฟล์ทดสอบเมื่อส่งมอบ |
| ตรวจโครงสร้างเทียบ HEAD | AST ไม่พบชื่อฟังก์ชัน Python เดิมหายไปในไฟล์ที่ตรวจ ไม่พบ body ซ้ำตรงกันในฟังก์ชัน production ที่มีหลาย statements ไม่พบ import ที่ไม่มีการอ้างชื่อใน 26 โมดูล |
| Dashboard/API | คง 57 ฟังก์ชัน JS ที่ตั้งชื่อ, ID เดิม 243 ตัวครบ ปัจจุบัน 248 ตัว และ literal routes /api/* กับ /ws/status ครบ 13 รายการ ตรวจ handler, session, CSRF, LAN ownership และสิทธิ์ viewer ด้วย test doubles |
| Configuration | YAML อ่านได้ ไม่มี diff ใน config หรือ docs ตรวจ SHA ก่อนและหลังตรงกันทั้ง 9 ไฟล์ที่เก็บ hash รวม station.yaml, draft, observed profile, Orbbec, template, presets, .robot และ colors.local.json ซึ่งมี 4 รายการ |
| Compatibility | การคงค่าเดิมและการใช้โปรไฟล์ผ่านใน fixtures ไม่มี station.local.yaml จริงให้ตรวจรับ โปรไฟล์เดิมที่ใช้ symlink หรือแหล่งสัญญาณไม่ตรง environment จะถูกปฏิเสธตามข้อจำกัดรอบก่อน |

การเทียบชื่อและผลทดสอบไม่ครอบคลุมการเรียกแบบ dynamic ทุกเส้นทาง ไม่รับรองว่าฟังก์ชันทั้งหมดทำงานกับอุปกรณ์จริง

## Native Dobot Alarm Verification

| สิ่งตรวจ | ผลและขอบเขต |
|---|---|
| GetAlarmsState | PASSED ใน mock เท่านั้น Magician.alarm_bits ใช้ exchange ID 20 ขนาด 16 ไบต์ ตรวจ checksum และความยาว status ใช้ any(bits) และแสดงตำแหน่งบิตจากบิตต่ำของไบต์แรก ทดสอบบิต 0, 7, 127 |
| Serial Diagnostics | ก่อนแก้ test_diagnostic_alarm_fault_survives_next_clear_poll ล้มเหลวทั้ง alarm และ timeout เพราะ reader.alarm_bits คืนค่าแล้วถูกละทิ้ง หรือ ProtocolError ถูกกลืน หลังแก้เรียก reader.alarms เดิมและ halt ในสถานะ disarmed เพื่อค้าง FAULT โดยไม่ส่งคำสั่งบนพอร์ตอ่านอย่างเดียว ผ่านทั้งสองกรณี |
| อายุข้อมูล | ตรวจด้วย monotonic ตั้งแต่ก่อนอ่าน เกิน 1 วินาทีปฏิเสธสถานะ กำหนด timeout ใน exchange ปกติ 0.26 วินาทีหลังเขียน ส่วน acquire_readback อนุญาตให้รอการตั้งตัวของ GetPose ครั้งแรก ไม่ใช่การ retry สำหรับ motion |
| Feedback / fault | PASSED ใน mock เมื่อ USB หลุด, ไม่มีคำตอบ, alarm ไม่ทราบค่า, joint ผิดรูป, TCP เก่า, vacuum หาย, STOP พร้อมช่องทางสื่อสารล้มเหลว และ ACK แต่ท่ายังเคลื่อนที่ |
| Stop Unconfirmed | PASSED ใน simulation พยายามหยุดเมื่อมี motion adapter ตรวจ TCP และ joints หลังหยุด เก็บ motion-pending.local ข้าม restart หากยืนยันไม่ได้ ห้าม reset หรือเอา marker ออกเพื่อข้ามการตรวจสถานี |
| Queue และ suction | ตรวจ 64-bit index 84/246 พร้อมค่าท่าถึงปลายทางใน simulation ข้อมูลคิวมีเฉพาะรอบ MOVL ที่ติดตามอยู่ ไม่ทราบความลึกคิวขณะพัก ID 62 บอกคำสั่งเท่านั้น ต้องใช้ vacuum sensor แยกสำหรับงานจับ |
| การยืนยันผู้ผลิต | BLOCKED เปิดเอกสารผู้ผลิตผ่านเว็บไม่ได้ PDF ใน config เป็น Product Overview ไม่พบตาราง Alarm หรือ GetAlarmsState ยังยืนยันขนาด ความหมายรายบิต และ firmware จริงไม่ได้ ค่าในหลักฐานเก่าไม่ใช่ข้อมูลสด ห้ามใช้เลขบิตด้านบนเป็นชื่อ fault |

ไม่มีการบังคับให้เกิด Alarm จริง ไม่มีการล้าง Alarm หรืออนุมัติให้เริ่มงานใหม่อัตโนมัติ

## Hardware Status

การตรวจจำกัดอยู่ใน sandbox ที่เข้าถึง workspace ได้ ไม่มีสิทธิ์ออกไปดำเนินการบน Host โดยตรง ไม่ได้เปิดพอร์ตทับบริการ ไม่ได้เปลี่ยนเครือข่าย รีสตาร์ต เปิด Operation หรือส่งคำสั่ง actuator

| รายการ | สถานะ | หลักฐาน |
|---|---|---|
| USB enumeration | PASSED เฉพาะการพบชื่อ | sysfs พบ ORBBEC Depth Sensor และ CP2102N USB to UART Bridge Controller ไม่ยืนยัน identity แขน |
| systemd user และ Unix status | BLOCKED | Operation not permitted ทั้ง bus และ control socket จึงไม่ทราบสถานะบริการและ runtime SHA |
| ROS Jazzy | BLOCKED | ลอง node/topic/service list --no-daemon ที่ domain 41, LOCALHOST พบ getifaddrs: Operation not permitted แม้ CLI คืน 0 จึงไม่ตีความว่า graph ว่าง |
| Orbbec RGB-D | BLOCKED | ไม่ยืนยันอัตราเฟรม, RGB/depth skew, registration, CameraInfo และ intrinsics สด |
| Dobot | BLOCKED | ไม่เห็น /dev/serial/by-id และ /dev/ttyUSB* ไม่มีหลักฐานสดสำหรับ firmware, TCP, joints, alarm, suction หรือ queue |
| HTTP และ WebSocket | BLOCKED | GET 127.0.0.1:8080 และ 172.30.10.101:8080 รวมถึงลอง upgrade /ws/status ที่ loopback เชื่อมต่อไม่ได้ ไม่สรุปว่าบริการล่ม |
| LAN Direct จากเครื่องที่อนุญาตและเครื่องอื่น | NOT TESTED บนเครือข่ายจริง | ตรวจเฉพาะ handler จำลอง ไม่เปลี่ยน allowlist |

## Software Test Results

ใช้ ROS Jazzy environment, python3 -m pytest -p no:cacheprovider -q tests พร้อม JUnit XML และ python3 tests/dashboard_smoke.py ตรวจ Python compileall, bash -n สำหรับ start.sh และ studio_release.sh, YAML และ git diff --check เฉพาะส่วนงานผ่าน

| ชุด pytest | ก่อนแก้รอบนี้ | หลังแก้ |
|---|---:|---:|
| Pipeline รวม PID, target loss, Auto Center, Continuous Tracking, Auto Jacobian, approach และ pick/place จำลอง | 24 PASSED | 24 PASSED |
| Automatic station, calibration, profile compatibility | 18 PASSED | 18 PASSED |
| API, WS handler, LAN และ authorization | 15 PASSED | 15 PASSED |
| Safety provider | 12 PASSED | 12 PASSED |
| Native monitoring | 10 PASSED | 12 PASSED |
| ROS Integration | 2 BLOCKED | 2 BLOCKED |
| รวม | 79/81 PASSED | 81/83 PASSED |

Dashboard smoke ผ่านทั้งสองรอบนอกยอด pytest ตรวจ JavaScriptCore, ID, การกรองช่องกรอก, การสร้างร่างและขั้นตอนอ่านอย่างเดียว กรณีเดิมที่ผ่าน 79 รายการยังผ่านทั้งหมด ไม่มีการลบ ลดเงื่อนไข หรือ skip test

**FAILED ตาม pytest จำนวน 2 รายการ** คือ test_ros_camera_to_web_idle_and_start_rejected[lan-direct] และ [https-accounts] ใน tests/test_ros_integration.py ทั้งคู่ล้มเหลวที่ socket.socket() ด้วย PermissionError errno 1 ก่อนเริ่ม DDS จึงจัดเป็น BLOCKED ในตาราง ไม่ใช่ผลผ่าน และยังสรุปผล end-to-end ไม่ได้ ไม่มี FAILED อื่นในการรันสุดท้าย

## Removed Code and Files / Remaining Dependencies

รอบนี้ไม่ได้ลบไฟล์ ฟังก์ชัน หรือแพ็กเกจ รอบก่อนตัด imports ที่ไม่มีการใช้ ได้แก่ MOTION_DRAFT_FIELDS ใน __main__, TextMessage ใน test_dashboard_access, os ใน test_ros_integration และ imports ของ parser ที่ย้ายไป interlock ตรวจแล้วไม่พบเหตุผลให้ลบส่วนอื่น เก็บ API, controls, เอกสาร, ประวัติการทดสอบ, backup และ calibration ไว้ ไม่พบ build, install, Python cache หรือไฟล์ .tmp ที่ถูกติดตามในกลุ่มที่ตรวจ

หลัง source ROS และ install/camera/local_setup.bash พบโมดูล numpy, cv2, serial, yaml, wsproto, rclpy, cv_bridge, message_filters, sensor_msgs, std_srvs และ orbbec_camera_msgs พบ libgpiod.so.2 สำหรับ GPIO ไม่พบโมดูล robodk ใน Python ที่ตรวจ จึงยังไม่ยืนยันการอ่านโมเดลและ simulation ตรวจ collision ผ่าน RoboDK ในสภาพแวดล้อมนี้ ไม่ใช่ข้อกำหนดสำหรับการดูสถานะทั่วไป

**Git Log cleanup — BLOCKED** สองไฟล์ยังถูกติดตาม คำสั่ง git rm --cached สร้าง .git/index.lock ไม่ได้เพราะ read-only filesystem ไฟล์จริงยังอยู่ทั้งคู่ ตรวจ git check-ignore --no-index แล้วครอบคลุมทั้ง Log/ และ log/ บน Host ที่เขียน index ได้ให้ใช้

```bash
cd /home/jetson/dobot_vision_ws
git rm --cached -- Log/OrbbecSDK.log.1.txt Log/OrbbecSDK.log.txt
git diff --cached --stat -- Log/
ls -lh Log/OrbbecSDK.log.1.txt Log/OrbbecSDK.log.txt
```

ตรวจ staged diff ก่อน commit ไม่ต้องลบไฟล์จริงหรือแก้ประวัติ Git โฟลเดอร์ Log มีขนาดประมาณ 105 MiB และ log ปัจจุบันยังเพิ่มระหว่างตรวจ SDK XML มี MaxFileSize 100 และ MaxFileNum 3 ส่วน deploy/dobot-vision.logrotate ใช้กับ log/runtime/*.log ขนาด 10 MiB เก็บ 5 รอบต่อชื่อ ใช้ copytruncate ซึ่งอาจสูญเสียข้อความขณะหมุน ไม่ครอบคลุมจำนวนชื่อไฟล์ที่เพิ่มขึ้น ยังไม่พบ logrotate และไม่ได้ติดตั้งนโยบาย ต้องทดสอบแยกบน Host

## Safety Status และ Readiness Matrix

Native alarm เป็นข้อมูลสุขภาพของแขน การตรวจ software supervisor และการอนุมัติจากระบบป้องกันภายนอกยังต้องทำงานร่วมกัน การอนุมัติจริงต้องตรงกับหลักฐานสถานีและผู้ควบคุม รวมถึงวงจรหยุดฉุกเฉินอิสระจาก Jetson หาก Jetson หรือการสื่อสารหยุดทำงาน ซอฟต์แวร์บน Jetson เองยืนยันการหยุดไม่ได้

| ระดับ | ผล | Dependency และ blocker |
|---|---|---|
| MONITOR READY | BLOCKED บน Host | ซอฟต์แวร์ผ่านโดยไม่มี GPIO ต้องมีบริการ, session ที่ได้รับสิทธิ์ และข้อมูลสดเพื่อยืนยันสถานะ |
| Diagnostics | PASSED ใน mock | ไม่ต้องมี GPIO ต้องมีสิทธิ์ตาม mode และมี serial reader สำหรับการอ่านแขน ปุ่มทดสอบ serial ต้อง IDLE โหมด Monitor ยังจำกัดคำสั่ง |
| COMMISSIONING READY | PASSED เฉพาะร่างแบบ offline, BLOCKED สำหรับ live | เตรียมร่างโดยไม่มี GPIO ได้ การอ่านอุปกรณ์จริงต้องมี commissioning access, serial และภาพตามงานที่เลือก การอนุมัติยังขาดหลักฐานด้านล่าง |
| Simulation | PASSED สำหรับ mock | ไม่เปิด GPIO หรือพอร์ตจริง การจำลอง collision ผ่าน RoboDK จริงยังไม่ยืนยัน |
| AUTO JACOBIAN READY | NOT READY | ต้องผ่านเงื่อนไขร่วมด้านล่าง มีท่าสังเกตการณ์รับรอง เป้าสีนิ่ง ภาพสด เส้นทาง probe ±X/±Y ภายในขอบเขต และสิทธิ์บันทึกผล ร่างมี probe 2 mm แต่ยังไม่รับรอง |
| TRACKING READY | NOT READY | ต้องมีเงื่อนไขร่วมและแผนที่ติดตามที่ตรวจรับ ขาด tracking_axes หรือ Jacobian ที่ยืนยันแล้วและการตรวจทิศทาง/ความละเอียด กล้องต้องตรงกับที่สอบเทียบ ไม่มีข้อบังคับ hand-eye เต็มรูปแบบสำหรับ RGB tracking |
| PICK AND PLACE READY | NOT READY | เพิ่ม registered RGB-D, LAB ที่รับรอง, transform, พื้นที่หยิบ ท่าวาง ระยะหัวดูดและยก, การทดสอบ tracking/approach, sensor vacuum และ payload รวม |
| HARDWARE ACCEPTANCE | NOT TESTED | ไม่มีหลักฐานจากการตรวจรับรอบนี้สำหรับ E-stop, provider, หยุดจริง, ความเร็วจริง หรือ grip ห้ามใช้ผล mock แทน |

### Remaining Blockers จากโปรไฟล์จริง

- config/station.yaml มี motion เป็น null ไม่มี station.local.yaml ร่าง revision 2 มี reviews ว่าง ค่า verified, stop_verified, tracking_axes_verified, hand_eye_verified, tracking_verified และ approach_verified ยังเป็น false ไม่มีผลตรวจรับใหม่
- ขาด workspace_mm, joint_2_minus_3_limits_deg, kinematics_mm, joint_map, elbow_branch, assembly_drop_mm และ tool_mass_g ยังไม่ยืนยันการชั่ง มีค่า joint_limits_deg และ measured_table_z_mm ในร่าง แต่ไม่ใช่การตรวจรับ ไม่มี tool_frame_reference ส่วน shoulder_above_mount_mm ขึ้นกับวิธีตรวจ datum ไม่มีการเติมค่าเอง
- ไม่มี feedback_path หรือ provider ที่ตรวจพบใน dashboard.env ค่า feedback_max_age_s 0.25 ไม่แทนการอ่านจริง เลือก GPIO ที่ยืนยัน wiring แล้วหรือไฟล์ปกติจากผู้เผยแพร่จริงที่ตรวจรับผ่าน DOBOT_VISION_INTERLOCK_FILE หรือ path เดิม ใช้แหล่งเดียว ต้องตรวจ path, อายุ, ความถูกต้องและหลักฐานแยก ห้ามใช้ Alarm Clear แทน permit การติดตามแบบไม่มี vacuum ต้องมีการยอมรับเฉพาะกรณี
- ต้องตรวจ robot identity, firmware, TCP bias, camera identity/frame, สีที่เลือก, ภาพสดและ target lock มี observe_pose ในร่างและสีบันทึก 4 รายการ แต่ยังไม่ยืนยันท่าและ LAB สำหรับงานจริง ขาด pid_gains ในร่าง ต้องตรวจตามเส้นทาง controller ที่ใช้ ไม่ถือว่าเป็น blocker ของการอ่านข้อมูล
- สำหรับการหยิบยังขาด tool_from_camera, pick_xy_mm, pick_surface_z_mm, place_pose_mm_deg, cup_z_offset_mm, clearance_mm และ safe_z_mm ต้องตรวจการวัดจริงก่อนอนุมัติ

## Recommended Next Actions

1. ให้ผู้ดูแล Host ตรวจ systemd, runtime SHA, ROS domain 41, RGB-D, HTTP/WS และ LAN จาก session ที่ได้รับสิทธิ์ ใช้ข้อมูลจากบริการเจ้าของ serial โดยตรง หลีกเลี่ยงการเปิดพอร์ตคู่ขนาน เปรียบเทียบเอกสาร Dobot รุ่นที่ตรง firmware กับ bitmap ที่อ่านได้
2. รันสองกรณี ROS ที่ค้างในสภาพแวดล้อมทดสอบแยกจากสถานีจริงที่อนุญาต socket และ DDS ตรวจแพ็กเกจ RoboDK เฉพาะเส้นทางที่ใช้งาน และทดสอบนโยบาย logrotate แบบ debug ก่อนติดตั้ง
3. เก็บหลักฐานตรวจรับระบบป้องกันอิสระ เครื่องมือ น้ำหนัก ขอบเขต และการหยุด ตรวจความตรงกันของ draft กับอุปกรณ์จริงก่อนพิจารณาอนุมัติเป็นรายโหมด
4. วางแผน deployment ในช่วงที่ได้รับอนุญาตหลังตรวจสถานี ตรวจ SHA อีกครั้งหลังนำขึ้นใช้งานจริง รอบนี้ไม่มีการ deploy หรือเปลี่ยนโหมด
