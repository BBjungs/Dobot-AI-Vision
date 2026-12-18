# Dobot AI Vision — รายงานการปรับปรุงและทดสอบ

16 ธันวาคม 2026 · Jetson workspace · ฐาน Git `457b25c69af3a049803b47a52a683c3ce20c79be`

## สรุปผู้บริหาร

ปรับซอร์สเดิมให้ใช้คำสั่งอ่าน Alarm ร่วมกัน แยกการอ่านสัญญาณป้องกันทางกายภาพออกจากการอนุมัติการเคลื่อนที่ เพิ่มการตรวจท่าจริงเทียบโมเดลและคงสถานะหยุดที่ยังยืนยันไม่ได้ข้ามการเริ่มบริการใหม่ ไม่มีการเปิด Operation Mode สั่งแขน ดูดชิ้นงาน แก้เครือข่าย รีสตาร์ตบริการ หรือสร้างผลตรวจรับ

**ยังไม่ผ่านการตรวจรับฮาร์ดแวร์** ร่างในเครื่องไม่มี feedback_path และยังรอยืนยันการชั่ง payload โปรไฟล์หลักมี motion เป็น null ไม่มี station.local.yaml ที่ตรวจพบ ห้ามใช้ผลทดสอบซอฟต์แวร์เป็นการอนุมัติให้เคลื่อนที่

## สถาปัตยกรรมก่อนและหลัง

| ส่วน | ก่อน | หลัง |
|---|---|---|
| Robot Health | อ่าน ID 20 ซ้ำใน status, alarms และ diagnostics | Magician.alarm_bits เป็นทางอ่านเดียว ใช้ parser/checksum/timeout เดิม รายงาน hex กับตำแหน่งบิต |
| Physical Safety | Station อ่านไฟล์เอง รองรับไฟล์เดิม ค้นหาอัตโนมัติได้เฉพาะ GPIO เครื่องมือตรวจแยก parser | PhysicalSafetyProvider อ่านไฟล์จริงทั้ง GPIO และผู้เผยแพร่ภายนอกที่ตั้งค่าบน host ตรวจความสด ชนิด ขนาด ความตรงกันของแหล่ง และระดับ GPIO |
| Authorization | ผูกหลักฐาน operator กับ path, serial และ firmware | คงการผูกหลักฐานเดิม ล็อกสิทธิ์และยืนยันก่อน start ตรวจ alarm, suction command, TCP, joint และ IK เพิ่มใน preflight |
| การหยุด | รอ ACK และท่านิ่ง เก็บ stop_unconfirmed ในหน่วยความจำ | เริ่มจับเวลา 350 ms หลังตัวอย่างแรก เก็บ marker ก่อน prepare ปิดพอร์ตสำเร็จหลังยืนยันหยุดจึงนำออก ป้องกัน fault ถูกกลบเมื่อ STOP มาพร้อมการเสียการสื่อสาร |
| Wizard และ Dashboard | 3 ขั้นตอน กรอกค่าที่ขาด แยกหน้า grasp อยู่แล้ว | ใช้ inventory เดิมแสดง Auto Detected, Calculated, Reference, Manual Verification ซ่อนงานหยิบเมื่อไม่ได้เลือก แยกสุขภาพ สิทธิ์ และคิว แสดง STOP UNCONFIRMED และไม่แสดงท่าเก่าเป็นค่าปัจจุบัน |

### เส้นทางเรียกใช้และขอบเขต

- systemd user unit → deploy/start.sh → stack.launch.py → Orbbec node, GPIO publisher เฉพาะเมื่อกำหนด, dobot_vision serve → ROS spin, observer, worker เจ้าของ serial และ HTTP/WS เดิม
- กล้องใช้ /camera/color/image_raw, /camera/depth/image_raw และ /camera/color/camera_info ผ่าน message_filters ระบบยังใช้บริการ set_color_auto_exposure, set_auto_white_balance, get_color_exposure, get_color_gain, get_white_balance, get_auto_white_balance และ get_device_info ตาม namespace เดิม
- HTTP ใช้ /api/session, login, logout, status, command, release-motion, teach-frame, commissioning-draft, commissioning-reference, workspace-preview, surface-preview, automatic-setup ภายใต้ /api/ และ /ws/status สำหรับ JSON สถานะ คง GET ภาพและ export เดิม เพิ่ม robot_health, physical_safety, fault_reason, controller_queue และข้อมูลใน robot โดยไม่เปลี่ยนคำสั่งหรือสิทธิ์
- Browser → session, CSRF และ LAN/role → ownership/grant → Cycle.request_start → worker ตรวจซ้ำใน start → verified_pose, prepare → DETECT, TRACK, CENTER, STABILITY CHECK → งานเฉพาะโหมด → halt → STOPPING → IDLE หรือ FAULT เส้นทาง STOP เดิมยังอยู่ คำสั่ง reset ไม่ล้าง Alarm และใช้ไม่ได้เมื่อหยุดไม่ยืนยัน
- Camera → LAB/Tracker → Stability/PID → Jacobian/Cartesian → Station.check_segment และ ModelPathCheck เมื่อกำหนด → Magician.move ตรวจคิวและถึงท่าจริงก่อนจบ การหยิบใช้ registered depth, transform, approach และ vacuum feedback เพิ่มเติม
- ตรวจ imports และ call sites ด้วย AST พร้อมตรวจจุดเรียกแบบ dynamic เช่น request handlers, worker, launch และ JavaScript ไม่พบเหตุผลเพียงพอให้ตัด API, CSS, service, SDK, RoboDK หรือเครื่องมือวินิจฉัย

## Native monitoring และการตรวจรับ

GetPose 10 อ่าน 8 float ที่ต้อง finite, GetAlarmsState 20 อ่าน 16 ไบต์, 62 อ่านสถานะคำสั่งหัวดูด, 2 อ่าน firmware (รองรับ payload เดิม 3 หรือ 14 ไบต์) คิวใช้ผล 84 และ 246 ระหว่าง MOVL แสดงเลข 64 บิตเป็นข้อความเพื่อไม่ให้ JavaScript ปัดค่า ไม่ได้อ่านความลึกคิวหรือสร้างคิวจำลอง บิต 0 คือบิตต่ำของไบต์แรกตามการแสดงผลข้อมูลดิบ การอ่านล้มเหลวไม่เท่ากับ Alarm clear

**BLOCKED** การค้นเอกสารผู้ผลิตล้มเหลว และเปิด serial จริงไม่ได้ จึงยังยืนยันชื่อ ความหมาย และความยาว Alarm ตาม firmware ที่ต่ออยู่ไม่ได้ ข้อมูล 3.7.0 ในร่างและหลักฐานเก่าเป็นประวัติเท่านั้น ไม่มีการตั้งชื่อ fault จากการคาดเดา

ระบบใช้ timeout ต่อธุรกรรมเดิม ตรวจเวลารวมของการอ่านสถานะ 1 วินาที และจำกัดเวลารอคิวด้วย move_timeout_s หากการเชื่อมต่อเสียระหว่างควบคุม จะพยายาม stop และตรวจ TCP/joints ตามเดิม การอ่านแบบ read-only ไม่ส่งคำสั่งหยุดบนพอร์ตอ่านอย่างเดียว เมื่อ Jetson หยุดทำงานทั้งเครื่อง ซอฟต์แวร์นี้ไม่สามารถยืนยันการหยุดได้ ต้องคงวงจรหยุดฉุกเฉินและการตัดการเคลื่อนที่อิสระ

### ความเข้ากันได้

ไม่มีการเปลี่ยน schema หรือ migration ไม่มีการเขียน config, สี, ค่ากล้อง, calibration, draft, profile หรือหลักฐานเก่า ตัวแปร DOBOT_VISION_INTERLOCK_FILE เป็นทางเลือกบน host เพื่อค้นหาไฟล์จริงจากผู้เผยแพร่ภายนอก ไม่เปิดให้ Browser ตั้งค่า ไม่ได้เพิ่มไดรเวอร์ PLC หรือรับรองผู้เผยแพร่ ใช้ไฟล์ปกติที่เขียนโดยแหล่งที่ตรวจรับและควบคุมสิทธิ์เท่านั้น ไม่มีการพิสูจน์ตัวตนด้วยลายเซ็นของไฟล์เดิม หากใช้ symlink, ตั้ง GPIO กับไฟล์พร้อมกัน, ข้อมูลหมดอายุ, ระบุ GPIO ไม่ตรง หรือ path ต่างจากโปรไฟล์ ระบบจะปฏิเสธ ต้องตรวจสอบการติดตั้งก่อนอัปเกรด

กรณีไม่มี provider ยังอ่านข้อมูลและทำร่างได้ตามสิทธิ์เดิม ทดสอบ simulation ผ่าน test doubles แยกจากบริการจริง คงการติดตาม RGB ที่ไม่ต้องสอบเทียบ hand-eye เต็มรูปแบบภายใต้เงื่อนไขเดิม การเลือกโหมดใน Wizard เป็นการกรองการแสดงผล ไม่มีการใช้ Reference เป็นหลักฐานตรวจรับ

## ไฟล์และ Git diff

| ไฟล์ | ผล |
|---|---|
| dobot_vision/magician.py, diagnose_serial.py | รวมคำสั่งอ่าน Alarm เพิ่มข้อมูลบิตและคิว |
| dobot_vision/cycle.py, __main__.py | ตรวจสุขภาพ การหยุด fault latch และ marker ในไดเรกทอรีโปรไฟล์ |
| dobot_vision/station.py, commissioning.py | รวม validation ท่าและข้อต่อ ต้องมีผลชัดเจนสำหรับ Alarm และ suction |
| dobot_vision/interlock.py, check_dobot_station.py | ใช้ provider เดียวใน runtime, discovery และ diagnostics |
| dobot_vision/dashboard.html | สถานะและการกรองข้อมูล wizard |
| tests/test_pipeline.py, test_dashboard_access.py | เพิ่มข้อมูลข้อต่อ Alarm และ suction ให้ test doubles ตรงกับสถานะจริง เพิ่ม assertions |
| tests/test_interlock.py, tests/test_native_monitoring.py (ใหม่) | ทดสอบ provider, การสื่อสาร, queue และ fault |
| tests/dashboard_smoke.py, tests/test_ros_integration.py | ตรวจหมวดข้อมูลและตัด import ที่ไม่ใช้ |
| .gitignore, README.md, deploy/dobot-vision.logrotate (ใหม่), REFACTORING_REPORT.md (ใหม่) | กฎ ignore, คู่มือและผลตรวจ |

ไม่มีการลบไฟล์ ฟังก์ชัน คลาส หรือ dependency ตัด imports ที่ไม่ใช้ MOTION_DRAFT_FIELDS ใน __main__, TextMessage ใน test_dashboard_access และ os ใน test_ros_integration ตัด imports ที่หมดหน้าที่หลังย้าย parser และกฎ ignore ซ้ำ คงของเดิมที่ไม่มีหลักฐานพอให้ลบ รวม build, install, dependencies, caches และ backups ที่ไม่ถูกติดตาม

Git diff เฉพาะ 16 ไฟล์เดิมที่แก้โดยงานนี้ +338 / −145 บรรทัด ไฟล์ใหม่ 3 ไฟล์ยังไม่ stage ไม่รวม Log/OrbbecSDK.log.txt ที่แก้ค้างอยู่ก่อนเริ่มและเพิ่มขนาดระหว่างทำงาน ไม่มี commit หรือ push

| ขนาด | ก่อน | หลัง |
|---|---:|---:|
| Workspace โดยประมาณ | 831 MiB | 831 MiB |
| .git | 62 MiB | 62 MiB |
| ข้อมูล blob ใน HEAD | 135,719,949 B | 135,719,949 B |
| สองไฟล์ SDK ใน HEAD | 108,063,745 B | 108,063,745 B |

**BLOCKED** .git/index.lock สร้างไม่ได้เพราะ filesystem อ่านอย่างเดียว ทั้งสองไฟล์ยัง tracked เก็บไฟล์จริงไว้ เมื่อมีสิทธิ์เขียน index ใช้ `git rm --cached -- Log/OrbbecSDK.log.1.txt Log/OrbbecSDK.log.txt` แล้วตรวจ staged diff ก่อน commit การเปลี่ยนนี้ไม่ลดขนาดประวัติเก่า กฎ ignore ครอบคลุม Log/ และ log/ แล้ว SDK ใน dependencies มี MaxFileSize 100 และ MaxFileNum 3 พบไฟล์หมุน .1 อยู่จริง ยังไม่ได้ยืนยันค่า runtime นโยบาย ROS เสริมขนาด 10 MiB เก็บ 5 รอบต่อไฟล์ ไม่จำกัดจำนวนไฟล์ต่างชื่อ ยังไม่ติดตั้งหรือรันทดสอบเพราะไม่มี logrotate บนระบบที่เข้าถึงได้

## ผลทดสอบและ Regression

ใช้ /usr/bin/python3 หลัง source /opt/ros/jazzy/setup.bash ทดสอบ pytest -p no:cacheprovider -q tests และ python3 tests/dashboard_smoke.py รอบสุดท้ายครอบด้วย coverage 7.4.4 และบันทึก JUnit ตรวจ Python ด้วย compileall, shell ด้วย bash -n, YAML ด้วย safe_load และตรวจ git diff --check โดยไม่รวม Log เดิม

| ชุด | ก่อน | หลัง |
|---|---|---|
| pytest | 68 รวม 66 PASSED, 2 BLOCKED | 81 รวม 79 PASSED, 2 BLOCKED |
| FAILED ที่เกิดจากพฤติกรรมซอฟต์แวร์ในการรันสุดท้าย | 0 | 0 |
| Dashboard smoke / JavaScriptCore | PASSED | PASSED |
| Python syntax, shell, YAML parse และ diff whitespace | NOT TESTED แยกก่อนแก้ | PASSED |

pytest จบด้วย exit ที่ไม่สำเร็จทั้งก่อนและหลัง เพราะ test_ros_camera_to_web_idle_and_start_rejected ทั้ง lan-direct และ https-accounts ถูกนับเป็น FAILED โดย pytest เมื่อ socket.socket() เกิด PermissionError errno 1 ก่อนเริ่ม DDS/HTTP รายงานจัดเป็น BLOCKED ไม่ได้ skip หรือลบการทดสอบ ระหว่างแก้มี 2 กรณีที่ test double ขาดข้อมูลจริงตามสัญญาใหม่ แก้ fixtures โดยไม่ตัด assertions และทดสอบซ้ำผ่าน ไม่มี regression ที่พบในส่วนที่รันได้ ไม่มีผล benchmark ยืนยัน throughput หรือ latency บนแขนจริง

| ฟังก์ชัน | สถานะ | ขอบเขตหลักฐาน |
|---|---|---|
| LAB, teach/save, target lock, stability, lost target | PASSED | ภาพสังเคราะห์และ HTTP handler |
| RGB-only, PID, Auto Center, Continuous, Auto Jacobian | PASSED | การติดตามต่อหลังเข้าศูนย์และค่า Jacobian มีเครื่องหมาย ทดสอบโดยไม่บังคับ 3D |
| X/Y เดี่ยว | IMPLEMENTED | คงช่องเลือกแกนและการตรวจผล trial ยังไม่ยืนยันครบกับฮาร์ดแวร์ |
| Depth, deprojection, registration, hand-eye, 3D | PASSED | การคำนวณและ holdout จำลอง ไม่ได้สร้าง calibration จริง |
| Workspace, segment, limit, payload, speed, acceleration | PASSED | ตรวจค่าร่าง เส้นทางและ packet จำลอง |
| Approach, Track and Grab, pick/place, vacuum loss | PASSED | จำลอง 2 รอบและ trial ปิด suction |
| Native Alarm, timeout, USB loss, stale, invalid feedback, queue | PASSED | serial doubles, index 64 บิตและท่าจริงจำลอง |
| Provider, ไม่มี GPIO, interlock เปิด, source mismatch | PASSED | tmp_path เท่านั้น ตรวจสิทธิ์และร่าง ไม่มีการสร้างไฟล์อนุญาตที่สถานี |
| STOP, stop ACK แต่ยังขยับ, ลิงก์หลุดพร้อม STOP, restart latch | PASSED | worker จำลองและ marker ใน tmp_path |
| Auth, LAN, Tailscale viewer, ownership, API และ WS | PASSED | handler และ stream ในหน่วยความจำ |
| Station profile, draft, color, reference และการคงค่าที่รับรอง | PASSED | regression เฉพาะ fixtures ที่ทดสอบ |
| ROS graph, การ sync ภาพจริง, HTTP และ WS ข้าม process | BLOCKED | socket ถูกจำกัด |
| สุญญากาศจริง, E-stop, provider จริง, Jetson ดับ, หยุดจริง, motion ทุกโหมด | NOT TESTED | ต้องตรวจรับแยกที่สถานี |
| อ่านชื่อ alarm ตาม firmware และติดตั้ง logrotate | BLOCKED | ขาดเอกสารที่ตรวจสอบได้ การเข้าถึง controller และตัวโปรแกรม logrotate |

## Hardware Verification และข้อจำกัด

| รายการ | สถานะ | ผลอ่านอย่างเดียว |
|---|---|---|
| Host / USB enumeration | PASSED | aarch64, device tree NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super, sysfs พบ ORBBEC Depth Sensor และ CP2102N USB to UART Bridge Controller ยืนยันได้เฉพาะการ enumerate |
| systemd user และ backend Unix status | BLOCKED | Operation not permitted |
| ROS 2 Jazzy node, topic, service | BLOCKED | มี setup.bash แต่การตรวจ domain 41 ผ่าน --no-daemon ติด getifaddrs |
| Orbbec connection, RGB-D streams และ intrinsics สด | BLOCKED | libusb และเครือข่ายถูกจำกัด |
| Dobot serial, version, Alarm, TCP, joints | BLOCKED | ไม่พบ /dev/serial/by-id หรือ ttyUSB ใน sandbox ไม่เปิดพอร์ตแข่งขันกับบริการ |
| Dashboard HTTP :8080, WS และ SHA ของโปรเซส | BLOCKED | เชื่อมต่อไม่ได้ ไม่มีหลักฐานว่าโปรเซสใช้ซอร์สชุดนี้ |
| source_version() ที่คำนวณจาก workspace | PASSED | `006e1db67f9e0be3108a8d69bef2f14d5fa310906b73ec30271ea373e3e6d7dc` |

### Rollback

1. เก็บสำเนา working tree และ diff ล่าสุดแยกตามไฟล์ ตรวจสอบการเปลี่ยนของคนอื่นก่อนเสมอ เก็บ config, Log, calibration, เอกสารหลักฐาน และ motion-pending.local ไว้
2. ระหว่าง maintenance ที่ได้รับอนุญาตและตรวจยืนยันสภาพหยุดแล้ว ให้ย้อนเฉพาะ hunks ในรายการไฟล์ข้างต้นที่ต่างจากฐาน 457b25c ด้วย git restore -p --source=457b25c -- ตามด้วยพาธที่เลือก ห้ามย้อนทั้ง workspace หรือใช้เวอร์ชันเก่าเพื่อข้าม stop latch
3. แยกไฟล์ใหม่ออกไปเก็บสำรองหากยกเลิกการปรับปรุง นโยบาย logrotate ในงานนี้ยังไม่ได้ติดตั้ง ไม่มีการเปลี่ยน service หรือ configuration ที่ต้องย้อน
4. ตรวจ diff รัน pytest และ dashboard smoke ใหม่ ตรวจผู้เผยแพร่ feedback และตรวจรับสถานีก่อนใช้บริการจริง เวอร์ชันฐานไม่ตรวจ marker ข้าม restart

## ภาคผนวกผลรายกรณี

| ชุด | กรณี | ผล |
|---|---|---|
| test_automatic_station | `test_d240730_and_drawing_provenance` | PASSED |
| test_automatic_station | `test_default_assignment_and_inventory_without_feedback` | PASSED |
| test_automatic_station | `test_prior_approval_and_narrower_limits_survive_autofill` | PASSED |
| test_automatic_station | `test_component_recalculation_and_scale_confirmation` | PASSED |
| test_automatic_station | `test_fresh_readback_only_and_no_bias_as_clearance` | PASSED |
| test_automatic_station | `test_missing_model_and_failed_three_pose_validation` | PASSED |
| test_automatic_station | `test_model_extraction_requires_four_real_limits` | PASSED |
| test_automatic_station | `test_camera_registration_uses_holdout_and_requires_matching_station` | PASSED |
| test_automatic_station | `test_full_path_collision_denial_precedes_command` | PASSED |
| test_automatic_station | `test_draft_limits_programmed_only_through_reviewed_station` | PASSED |
| test_automatic_station | `test_calculated_lift_stays_inside_measured_corridor` | PASSED |
| test_automatic_station | `test_validated_frame_fills_geometry_but_not_tool_drop` | PASSED |
| test_automatic_station | `test_fixed_profile_startup_and_reviewed_settings` | PASSED |
| test_automatic_station | `test_camera_readback_without_depth_and_implausible_payload` | PASSED |
| test_automatic_station | `test_station_defaults_survive_draft_reload_without_grasp_fields` | PASSED |
| test_automatic_station | `test_single_weighing_replaces_component_requirements_and_reloads` | PASSED |
| test_automatic_station | `test_fixed_station_reuses_accepted_mass_and_separate_segment_limit` | PASSED |
| test_automatic_station | `test_hardware_feedback_autofills_only_from_current_gpio_publication` | PASSED |
| test_dashboard_access | `test_lan_dashboard_roles_and_api` | PASSED |
| test_dashboard_access | `test_non_motion_commissioning_in_monitor_only` | PASSED |
| test_dashboard_access | `test_websocket_origin_session_and_read_only` | PASSED |
| test_dashboard_access | `test_direct_viewer_access[direct]` | PASSED |
| test_dashboard_access | `test_session_timeout_and_login_rate_limit` | PASSED |
| test_dashboard_access | `test_connect_readback_sends_no_motion` | PASSED |
| test_dashboard_access | `test_all_ipv4_clients_can_send_commands[all_ipv4]` | PASSED |
| test_dashboard_access | `test_release_checks_software_without_requiring_vision_or_motion` | PASSED |
| test_dashboard_access | `test_enroll_only_the_private_lan_controller` | PASSED |
| test_dashboard_access | `test_draft_uses_configured_values_and_keeps_explicit_overrides` | PASSED |
| test_dashboard_access | `test_direct_lan_commissioning[direct]` | PASSED |
| test_dashboard_access | `test_direct_local_authorization_controllers_and_ownership[direct]` | PASSED |
| test_dashboard_access | `test_station_autofill_before_save_and_stale_browser_protection[direct]` | PASSED |
| test_dashboard_access | `test_verified_datum_autosave[direct]` | PASSED |
| test_dashboard_access | `test_automatic_setup_reads_on_worker_and_only_saves_draft[direct]` | PASSED |
| test_interlock | `test_gpio_provider_uses_actual_read_and_configured_polarity[high-1-True]` | PASSED |
| test_interlock | `test_gpio_provider_uses_actual_read_and_configured_polarity[high-0-False]` | PASSED |
| test_interlock | `test_gpio_provider_uses_actual_read_and_configured_polarity[low-0-True]` | PASSED |
| test_interlock | `test_gpio_provider_uses_actual_read_and_configured_polarity[low-1-False]` | PASSED |
| test_interlock | `test_gpio_provider_failures_revoke_permit[lost]` | PASSED |
| test_interlock | `test_gpio_provider_failures_revoke_permit[read_error]` | PASSED |
| test_interlock | `test_gpio_provider_failures_revoke_permit[stale]` | PASSED |
| test_interlock | `test_gpio_provider_failures_revoke_permit[stopped]` | PASSED |
| test_interlock | `test_mapping_requires_an_explicit_line_and_polarity` | PASSED |
| test_interlock | `test_external_contact_discovery_does_not_approve_motion` | PASSED |
| test_interlock | `test_gpio_identity_rechecked_after_discovery` | PASSED |
| test_interlock | `test_diagnostic_uses_same_external_provider` | PASSED |
| test_native_monitoring | `test_alarm_bits_and_suction_command_only` | PASSED |
| test_native_monitoring | `test_failed_alarm_read_revokes_status[timeout]` | PASSED |
| test_native_monitoring | `test_failed_alarm_read_revokes_status[usb]` | PASSED |
| test_native_monitoring | `test_monitor_without_provider_and_alarm_latch` | PASSED |
| test_native_monitoring | `test_restart_stop_latch[True]` | PASSED |
| test_native_monitoring | `test_restart_stop_latch[False]` | PASSED |
| test_native_monitoring | `test_queue_matches_pose_and_preserves_uint64` | PASSED |
| test_native_monitoring | `test_unknown_alarm_or_bad_joints_reject_start` | PASSED |
| test_native_monitoring | `test_alarm_prevents_suction_command` | PASSED |
| test_native_monitoring | `test_active_link_failure_attempts_stop_even_during_cancel` | PASSED |
| test_pipeline | `test_commissioning_approval_requires_real_feedback_and_preserves_separate_pose_review` | PASSED |
| test_pipeline | `test_tracking_continues_at_center_and_requires_contour_depth` | PASSED |
| test_pipeline | `test_verified_reference_requires_identity_and_keeps_workspace_separate` | PASSED |
| test_pipeline | `test_stationary_frame_collection_retries_offset_and_skips_yaw_duplicates` | PASSED |
| test_pipeline | `test_open_station_envelope_uses_table_datum_and_assembly_clearance` | PASSED |
| test_pipeline | `test_manufacturer_datum_requires_matching_pose_samples_and_keeps_tcp_bias_separate` | PASSED |
| test_pipeline | `test_reference_vision_and_payload_readback` | PASSED |
| test_pipeline | `test_rgb_only_preview_tracks_at_center_and_latches_target_loss` | PASSED |
| test_pipeline | `test_stability_resets_on_drift_gap_and_depth_jump` | PASSED |
| test_pipeline | `test_measurements_and_safe_path` | PASSED |
| test_pipeline | `test_color_tracking_profile_does_not_require_grasp_geometry` | PASSED |
| test_pipeline | `test_first_jacobian_uses_rgb_and_approved_probe_without_a_tracking_map` | PASSED |
| test_pipeline | `test_tracking_without_vacuum_requires_accepted_live_permit` | PASSED |
| test_pipeline | `test_feedback_fails_closed` | PASSED |
| test_pipeline | `test_alarm_after_prepare_blocks_tracking_with_interlock_closed` | PASSED |
| test_pipeline | `test_pick_requires_both_dobot_and_interlock_between_segments[alarm-Dobot alarms]` | PASSED |
| test_pipeline | `test_pick_requires_both_dobot_and_interlock_between_segments[interlock-interlock is open]` | PASSED |
| test_pipeline | `test_two_full_cycles_and_stop_on_vacuum_loss` | PASSED |
| test_pipeline | `test_serial_frame_and_checksum_validation` | PASSED |
| test_pipeline | `test_unconfirmed_stop_remains_latched` | PASSED |
| test_pipeline | `test_tracking_can_correct_again_after_centering_and_stops_for_lost_target` | PASSED |
| test_pipeline | `test_identification_preserves_measured_sign_and_requires_separate_save` | PASSED |
| test_pipeline | `test_controller_stop_ack_without_settled_tcp_latches_fault` | PASSED |
| test_pipeline | `test_approach_returns_without_suction` | PASSED |
| test_ros_integration | `test_ros_camera_to_web_idle_and_start_rejected[lan-direct]` | BLOCKED |
| test_ros_integration | `test_ros_camera_to_web_idle_and_start_rejected[https-accounts]` | BLOCKED |

## ภาคผนวกระดับฟังก์ชัน

coverage เก็บบรรทัด Python ใน dobot_vision, deploy และ check_dobot_station.py ได้ 3,018 จาก 4,697 บรรทัด (64.25%) นับเฉพาะรอบ pytest ไม่รวมการตรวจด้วยมือหรือ browser จริง IMPLEMENTED หมายถึงพบการรันอย่างน้อยหนึ่งบรรทัดในตัวฟังก์ชัน จึงยังไม่ยืนยันทุก branch ส่วน NOT TESTED หมายถึงไม่มีหลักฐานการรันจาก coverage แยก nested functions ออกจากฟังก์ชันแม่ ค่า — หมายถึงไม่มีข้อมูลที่วัดได้ PASSED ใช้กับกรณีที่มีการทดสอบตามตารางก่อนหน้าเท่านั้น

| ไฟล์ | ฟังก์ชัน | รัน / วัด | สถานะ |
|---|---|---:|---|
| check_dobot_station.py | `report` | 1/1 | IMPLEMENTED |
| check_dobot_station.py | `load` | 0/8 | NOT TESTED |
| check_dobot_station.py | `live_status` | 0/11 | NOT TESTED |
| check_dobot_station.py | `check_feedback` | 6/11 | IMPLEMENTED |
| check_dobot_station.py | `check_gpio_provider` | 16/22 | IMPLEMENTED |
| check_dobot_station.py | `main` | 0/45 | NOT TESTED |
| audit_rgbd.py | `main` | 0/44 | NOT TESTED |
| audit_rgbd.py | `main.received` | 0/2 | NOT TESTED |
| audit_rgbd.py | `main.synchronized` | 0/13 | NOT TESTED |
| lan_direct.py | `controller_entry` | 12/14 | IMPLEMENTED |
| lan_direct.py | `verify` | 32/45 | IMPLEMENTED |
| lan_direct.py | `verify.request` | 2/2 | IMPLEMENTED |
| lan_direct.py | `verify.idle_status` | 3/4 | IMPLEMENTED |
| lan_direct.py | `main` | 0/36 | NOT TESTED |
| stack.launch.py | `generate_launch_description` | — | NOT TESTED |
| __main__.py | `source_version` | 7/7 | IMPLEMENTED |
| __main__.py | `color_name` | 2/2 | IMPLEMENTED |
| __main__.py | `command_reply` | 35/42 | IMPLEMENTED |
| __main__.py | `configured_motion` | 4/4 | IMPLEMENTED |
| __main__.py | `commissioning_draft` | 28/29 | IMPLEMENTED |
| __main__.py | `workspace_values` | 6/6 | IMPLEMENTED |
| __main__.py | `automatic_station_draft` | 123/146 | IMPLEMENTED |
| __main__.py | `DashboardServer.__init__` | 0/2 | NOT TESTED |
| __main__.py | `DashboardServer.process_request_thread` | 0/8 | NOT TESTED |
| __main__.py | `web_server` | 12/12 | IMPLEMENTED |
| __main__.py | `web_server.Handler.setup` | 2/2 | IMPLEMENTED |
| __main__.py | `web_server.Handler.json_response` | 3/3 | IMPLEMENTED |
| __main__.py | `web_server.Handler.reject` | 1/1 | IMPLEMENTED |
| __main__.py | `web_server.Handler.origin` | 5/7 | IMPLEMENTED |
| __main__.py | `web_server.Handler.allowed_origin` | 4/4 | IMPLEMENTED |
| __main__.py | `web_server.Handler.same_origin` | 2/2 | IMPLEMENTED |
| __main__.py | `web_server.Handler.token` | 7/9 | IMPLEMENTED |
| __main__.py | `web_server.Handler.session` | 3/3 | IMPLEMENTED |
| __main__.py | `web_server.Handler.peer_allowed` | 4/4 | IMPLEMENTED |
| __main__.py | `web_server.Handler.read_only` | 1/1 | IMPLEMENTED |
| __main__.py | `web_server.Handler.session_status` | 9/9 | IMPLEMENTED |
| __main__.py | `web_server.Handler.require_role` | 10/10 | IMPLEMENTED |
| __main__.py | `web_server.Handler.audit` | 4/4 | IMPLEMENTED |
| __main__.py | `web_server.Handler.download_draft` | 3/5 | IMPLEMENTED |
| __main__.py | `web_server.Handler.download_export` | 15/28 | IMPLEMENTED |
| __main__.py | `web_server.Handler.do_GET` | 45/60 | IMPLEMENTED |
| __main__.py | `web_server.Handler.do_POST` | 97/139 | IMPLEMENTED |
| __main__.py | `web_server.Handler.capture_frame` | 7/11 | IMPLEMENTED |
| __main__.py | `web_server.Handler.save_draft` | 42/49 | IMPLEMENTED |
| __main__.py | `web_server.Handler.handle_command` | 26/30 | IMPLEMENTED |
| __main__.py | `web_server.Handler.handle_command.submit` | 1/1 | IMPLEMENTED |
| __main__.py | `web_server.Handler.web_status` | 3/3 | IMPLEMENTED |
| __main__.py | `web_server.Handler.websocket` | 34/45 | IMPLEMENTED |
| __main__.py | `web_server.Handler.respond` | 16/16 | IMPLEMENTED |
| __main__.py | `web_server.Handler.log_request` | 5/5 | IMPLEMENTED |
| __main__.py | `web_server.Handler.log_message` | 1/1 | IMPLEMENTED |
| __main__.py | `control_server` | 5/5 | IMPLEMENTED |
| __main__.py | `control_server.Handler.handle` | 15/43 | IMPLEMENTED |
| __main__.py | `control_server.Handler.handle.apply` | 0/6 | NOT TESTED |
| __main__.py | `main` | 0/149 | NOT TESTED |
| __main__.py | `main.send` | 0/6 | NOT TESTED |
| __main__.py | `main.missing_fields` | 0/6 | NOT TESTED |
| __main__.py | `main.write_station` | 0/7 | NOT TESTED |
| __main__.py | `main.activate` | 0/41 | NOT TESTED |
| __main__.py | `main.stop` | 0/1 | NOT TESTED |
| auth.py | `password_hash` | 1/1 | IMPLEMENTED |
| auth.py | `atomic_write` | 8/8 | IMPLEMENTED |
| auth.py | `read_accounts` | 0/9 | NOT TESTED |
| auth.py | `DashboardAuth.__init__` | 6/6 | IMPLEMENTED |
| auth.py | `DashboardAuth.login` | 20/24 | IMPLEMENTED |
| auth.py | `DashboardAuth.session` | 6/6 | IMPLEMENTED |
| auth.py | `DashboardAuth.logout` | 2/2 | IMPLEMENTED |
| auth.py | `main` | 0/14 | NOT TESTED |
| camera.py | `timestamp` | 0/2 | NOT TESTED |
| camera.py | `Camera.__init__` | 0/21 | NOT TESTED |
| camera.py | `Camera.timing` | 0/6 | NOT TESTED |
| camera.py | `Camera.preview` | 0/11 | NOT TESTED |
| camera.py | `Camera.note_depth` | 0/1 | NOT TESTED |
| camera.py | `Camera.note_info` | 0/1 | NOT TESTED |
| camera.py | `Camera.intrinsic_arrays` | 0/5 | NOT TESTED |
| camera.py | `Camera.color_calibration` | 0/9 | NOT TESTED |
| camera.py | `Camera.synchronized` | 0/24 | NOT TESTED |
| camera.py | `Camera.fresh` | 0/1 | NOT TESTED |
| camera.py | `Camera.rate` | 0/3 | NOT TESTED |
| camera_controls.py | `CameraControls.__init__` | 0/15 | NOT TESTED |
| camera_controls.py | `CameraControls.update` | 0/40 | NOT TESTED |
| camera_controls.py | `CameraControls.enable_auto` | 0/1 | NOT TESTED |
| camera_controls.py | `CameraControls.status` | 0/1 | NOT TESTED |
| camera_controls.py | `CameraControls.save` | 0/14 | NOT TESTED |
| commissioning.py | `numeric_shape` | 3/3 | IMPLEMENTED |
| commissioning.py | `camera_transform` | 0/8 | NOT TESTED |
| commissioning.py | `calibrated_camera_transform` | 21/24 | IMPLEMENTED |
| commissioning.py | `calibrated_camera_transform.pairs` | 3/4 | IMPLEMENTED |
| commissioning.py | `measured_values` | 12/16 | IMPLEMENTED |
| commissioning.py | `read_draft` | 4/5 | IMPLEMENTED |
| commissioning.py | `saved_observation` | 8/8 | IMPLEMENTED |
| commissioning.py | `reusable_operator_safety` | 8/8 | IMPLEMENTED |
| commissioning.py | `approved_candidate` | 85/149 | IMPLEMENTED |
| commissioning.py | `draft_payload` | 17/19 | IMPLEMENTED |
| commissioning.py | `draft_parameter_metadata` | 28/29 | IMPLEMENTED |
| commissioning.py | `station_inventory` | 65/67 | IMPLEMENTED |
| commissioning.py | `station_inventory.add` | 1/1 | IMPLEMENTED |
| cycle.py | `Cycle.__init__` | 79/85 | IMPLEMENTED |
| cycle.py | `Cycle.configure_controller` | 7/7 | IMPLEMENTED |
| cycle.py | `Cycle.needs_depth` | 1/1 | IMPLEMENTED |
| cycle.py | `Cycle.motion_frame` | 1/1 | IMPLEMENTED |
| cycle.py | `Cycle.registered_frame` | 7/7 | IMPLEMENTED |
| cycle.py | `Cycle.apply_vision_settings` | 0/3 | NOT TESTED |
| cycle.py | `Cycle.deadband` | 2/2 | IMPLEMENTED |
| cycle.py | `Cycle.identity_blocker` | 8/13 | IMPLEMENTED |
| cycle.py | `Cycle.robot_blocker` | 14/16 | IMPLEMENTED |
| cycle.py | `Cycle.start_blocker` | 1/1 | IMPLEMENTED |
| cycle.py | `Cycle.start_blockers` | 64/77 | IMPLEMENTED |
| cycle.py | `Cycle.at_observation` | 7/10 | IMPLEMENTED |
| cycle.py | `Cycle.saved_station_settings` | 3/4 | IMPLEMENTED |
| cycle.py | `Cycle.status` | 25/34 | IMPLEMENTED |
| cycle.py | `Cycle.request_start` | 4/5 | IMPLEMENTED |
| cycle.py | `Cycle.request` | 2/4 | IMPLEMENTED |
| cycle.py | `Cycle.connect` | 6/9 | IMPLEMENTED |
| cycle.py | `Cycle.frame_sampling_state` | 11/13 | IMPLEMENTED |
| cycle.py | `Cycle.new_frame_angles` | 1/1 | IMPLEMENTED |
| cycle.py | `Cycle.read_tool_reference` | 17/19 | IMPLEMENTED |
| cycle.py | `Cycle.collect_stationary_frame` | 6/6 | IMPLEMENTED |
| cycle.py | `Cycle.open_readback` | 7/11 | IMPLEMENTED |
| cycle.py | `Cycle.open_readback.record` | 1/1 | IMPLEMENTED |
| cycle.py | `Cycle.test_serial` | 0/13 | NOT TESTED |
| cycle.py | `Cycle.poll_robot` | 21/22 | IMPLEMENTED |
| cycle.py | `Cycle.disconnect` | 7/7 | IMPLEMENTED |
| cycle.py | `Cycle.check` | 15/24 | IMPLEMENTED |
| cycle.py | `Cycle.refresh_motion_status` | 12/16 | IMPLEMENTED |
| cycle.py | `Cycle.start` | 26/47 | IMPLEMENTED |
| cycle.py | `Cycle.log_motion` | 3/3 | IMPLEMENTED |
| cycle.py | `Cycle.mark_motion_pending` | 8/11 | IMPLEMENTED |
| cycle.py | `Cycle.confirm_stopped` | 8/8 | IMPLEMENTED |
| cycle.py | `Cycle.halt` | 31/37 | IMPLEMENTED |
| cycle.py | `Cycle.reset_tracking` | 5/5 | IMPLEMENTED |
| cycle.py | `Cycle.annotate` | 18/30 | IMPLEMENTED |
| cycle.py | `Cycle.move` | 4/4 | IMPLEMENTED |
| cycle.py | `Cycle.check_follow` | 9/10 | IMPLEMENTED |
| cycle.py | `Cycle.capture_observation` | 8/11 | IMPLEMENTED |
| cycle.py | `Cycle.approve_observation` | 0/20 | NOT TESTED |
| cycle.py | `Cycle.approve_jacobian` | 7/9 | IMPLEMENTED |
| cycle.py | `Cycle.update_station` | 4/4 | IMPLEMENTED |
| cycle.py | `Cycle.probe_sample` | 0/20 | NOT TESTED |
| cycle.py | `Cycle.identify_jacobian` | 34/39 | IMPLEMENTED |
| cycle.py | `Cycle.path` | 8/8 | IMPLEMENTED |
| cycle.py | `Cycle.vacuum` | 7/10 | IMPLEMENTED |
| cycle.py | `Cycle.pick_place` | 38/44 | IMPLEMENTED |
| cycle.py | `Cycle.process` | 43/61 | IMPLEMENTED |
| cycle.py | `Cycle.run` | 48/131 | IMPLEMENTED |
| cycle.py | `Cycle.observe` | 43/65 | IMPLEMENTED |
| cycle.py | `Cycle.preview_correction` | 20/24 | IMPLEMENTED |
| cycle.py | `Cycle.select_color` | 13/27 | IMPLEMENTED |
| cycle.py | `Cycle.require_idle` | 1/2 | IMPLEMENTED |
| cycle.py | `Cycle.teach_color` | 13/15 | IMPLEMENTED |
| cycle.py | `Cycle.cancel_teach` | 7/8 | IMPLEMENTED |
| cycle.py | `Cycle.color_save_blocker` | 5/6 | IMPLEMENTED |
| cycle.py | `Cycle.save_color` | 9/10 | IMPLEMENTED |
| diagnose_serial.py | `main` | 0/36 | NOT TESTED |
| diagnose_serial.py | `main.emit` | 0/1 | NOT TESTED |
| diagnose_serial.py | `main.test` | 0/12 | NOT TESTED |
| diagnose_serial.py | `main.settling` | 0/2 | NOT TESTED |
| interlock.py | `configured_input` | 10/10 | IMPLEMENTED |
| interlock.py | `PhysicalSafetyProvider.__init__` | 1/1 | IMPLEMENTED |
| interlock.py | `PhysicalSafetyProvider.read` | 22/25 | IMPLEMENTED |
| interlock.py | `PhysicalSafetyProvider.require_closed` | 4/4 | IMPLEMENTED |
| interlock.py | `live_feedback_path` | 9/9 | IMPLEMENTED |
| interlock.py | `GPIOInput.__init__` | 0/15 | NOT TESTED |
| interlock.py | `GPIOInput.read` | 0/4 | NOT TESTED |
| interlock.py | `GPIOInput.close` | 0/1 | NOT TESTED |
| interlock.py | `publish_once` | 13/14 | IMPLEMENTED |
| interlock.py | `main` | 0/25 | NOT TESTED |
| lan.py | `LocalConsole.__init__` | 0/7 | NOT TESTED |
| lan.py | `LocalConsole.permitted` | 0/7 | NOT TESTED |
| lan.py | `DirectAccess.__init__` | 10/11 | IMPLEMENTED |
| lan.py | `DirectAccess.permits` | 1/1 | IMPLEMENTED |
| lan.py | `DirectAccess.permits_viewer` | 1/1 | IMPLEMENTED |
| lan.py | `DirectAccess.permits_control` | 1/1 | IMPLEMENTED |
| lan.py | `DirectAccess._matches` | 3/5 | IMPLEMENTED |
| lan.py | `DirectAccess.session` | 15/17 | IMPLEMENTED |
| lan.py | `DirectAccess.status` | 2/2 | IMPLEMENTED |
| lan.py | `DirectAccess.motion_blocker` | 2/2 | IMPLEMENTED |
| lan.py | `DirectAccess.select_mode` | 19/21 | IMPLEMENTED |
| lan.py | `DirectAccess.submit_motion` | 15/16 | IMPLEMENTED |
| lan.py | `DirectAccess.allows_grant` | 2/2 | IMPLEMENTED |
| lan.py | `DirectAccess.release_motion` | 0/7 | NOT TESTED |
| magician.py | `serial_device` | 0/9 | NOT TESTED |
| magician.py | `packet` | 2/2 | IMPLEMENTED |
| magician.py | `Magician.__init__` | 0/15 | NOT TESTED |
| magician.py | `Magician.serial_settings` | 0/1 | NOT TESTED |
| magician.py | `Magician.close` | 0/3 | NOT TESTED |
| magician.py | `Magician.exchange` | 45/59 | IMPLEMENTED |
| magician.py | `Magician.exchange.record` | 1/1 | IMPLEMENTED |
| magician.py | `Magician.sample` | 3/5 | IMPLEMENTED |
| magician.py | `Magician.acquire_readback` | 9/17 | IMPLEMENTED |
| magician.py | `Magician.version` | 5/7 | IMPLEMENTED |
| magician.py | `Magician.name` | 1/1 | IMPLEMENTED |
| magician.py | `Magician.device_serial` | 1/1 | IMPLEMENTED |
| magician.py | `Magician.alarm_bits` | 1/1 | IMPLEMENTED |
| magician.py | `Magician.alarms` | 3/3 | IMPLEMENTED |
| magician.py | `Magician.tool_bias` | 3/4 | IMPLEMENTED |
| magician.py | `Magician.status` | 9/11 | IMPLEMENTED |
| magician.py | `Magician.stop` | 1/3 | IMPLEMENTED |
| magician.py | `Magician.prepare` | 10/11 | IMPLEMENTED |
| magician.py | `Magician.suction` | 0/4 | NOT TESTED |
| magician.py | `Magician.require_suction_off` | 0/2 | NOT TESTED |
| magician.py | `Magician.verified_pose` | 0/4 | NOT TESTED |
| magician.py | `Magician.move` | 18/21 | IMPLEMENTED |
| reference.py | `load_preset` | 2/2 | IMPLEMENTED |
| reference.py | `fixed_station_config` | 6/6 | IMPLEMENTED |
| reference.py | `explicit_model_match` | 1/1 | IMPLEMENTED |
| reference.py | `payload_totals` | 9/9 | IMPLEMENTED |
| reference.py | `sample_workspace` | 32/33 | IMPLEMENTED |
| reference.py | `reference_details` | 29/30 | IMPLEMENTED |
| reference.py | `nominal_workspace` | 2/2 | IMPLEMENTED |
| reference.py | `workspace_preview` | 11/12 | IMPLEMENTED |
| reference.py | `estimate_plane` | 20/24 | IMPLEMENTED |
| reference.py | `load_installation` | 5/5 | IMPLEMENTED |
| reference.py | `commissioning_envelope` | 34/36 | IMPLEMENTED |
| reference.py | `manufacturer_frame_evidence` | 39/44 | IMPLEMENTED |
| reference.py | `manufacturer_frame` | 7/7 | IMPLEMENTED |
| reference.py | `mounted_assembly_drop` | 6/7 | IMPLEMENTED |
| reference.py | `automatic_geometry` | 47/51 | IMPLEMENTED |
| reference.py | `apply_automatic_geometry` | 11/13 | IMPLEMENTED |
| robot_model.py | `matrix` | 0/1 | NOT TESTED |
| robot_model.py | `inspect_model` | 4/19 | IMPLEMENTED |
| robot_model.py | `collision_pairs` | 0/18 | NOT TESTED |
| robot_model.py | `simulated_workspace` | 0/49 | NOT TESTED |
| robot_model.py | `open_simulation` | 1/11 | IMPLEMENTED |
| robot_model.py | `ModelPathCheck.__init__` | 3/3 | IMPLEMENTED |
| robot_model.py | `ModelPathCheck.simulate` | 0/32 | NOT TESTED |
| robot_model.py | `ModelPathCheck.check` | 9/12 | IMPLEMENTED |
| robot_model.py | `ModelPathCheck.check.run` | 4/5 | IMPLEMENTED |
| robot_model.py | `_inspect` | 6/14 | IMPLEMENTED |
| robot_model.py | `model_reference` | 15/15 | IMPLEMENTED |
| robot_model.py | `model_reference.run` | 5/7 | IMPLEMENTED |
| station.py | `array` | 4/4 | IMPLEMENTED |
| station.py | `positive` | 3/4 | IMPLEMENTED |
| station.py | `inverse_kinematics` | 12/12 | IMPLEMENTED |
| station.py | `Station.__init__` | 58/81 | IMPLEMENTED |
| station.py | `Station.load_grasp` | 17/21 | IMPLEMENTED |
| station.py | `Station.tracking_delta` | 6/7 | IMPLEMENTED |
| station.py | `Station.check_tracking_pose` | 4/4 | IMPLEMENTED |
| station.py | `Station.jacobian_waypoints` | 6/6 | IMPLEMENTED |
| station.py | `Station.jacobian_destinations` | 8/8 | IMPLEMENTED |
| station.py | `Station.feedback` | 1/1 | IMPLEMENTED |
| station.py | `Station.operator_safety` | 4/4 | IMPLEMENTED |
| station.py | `Station.stop_is_verified` | 1/1 | IMPLEMENTED |
| station.py | `Station.motion_feedback` | 3/3 | IMPLEMENTED |
| station.py | `Station.read_safety_feedback` | 6/6 | IMPLEMENTED |
| station.py | `Station.check_interlock` | 1/1 | IMPLEMENTED |
| station.py | `Station.check_joints` | 5/5 | IMPLEMENTED |
| station.py | `Station.inverse` | 1/1 | IMPLEMENTED |
| station.py | `Station.check_pose` | 7/8 | IMPLEMENTED |
| station.py | `Station.check_feedback` | 3/4 | IMPLEMENTED |
| station.py | `Station.check_segment` | 8/8 | IMPLEMENTED |
| vision.py | `image_brightness` | 5/5 | IMPLEMENTED |
| vision.py | `teach_lab` | 12/14 | IMPLEMENTED |
| vision.py | `Tracker.__init__` | 3/3 | IMPLEMENTED |
| vision.py | `Tracker.detect` | 18/19 | IMPLEMENTED |
| vision.py | `Tracker.detect.distance` | 1/1 | IMPLEMENTED |
| vision.py | `PID.__init__` | 3/3 | IMPLEMENTED |
| vision.py | `PID.reset` | 2/2 | IMPLEMENTED |
| vision.py | `PID.step` | 4/10 | IMPLEMENTED |
| vision.py | `tracking_step` | 6/6 | IMPLEMENTED |
| vision.py | `cartesian_correction` | 4/5 | IMPLEMENTED |
| vision.py | `fit_image_jacobian` | 16/21 | IMPLEMENTED |
| vision.py | `Stability.__init__` | 5/5 | IMPLEMENTED |
| vision.py | `Stability.reset` | 1/1 | IMPLEMENTED |
| vision.py | `Stability.update` | 9/10 | IMPLEMENTED |
| vision.py | `sample_depth` | 20/21 | IMPLEMENTED |
| vision.py | `measure_depth` | 1/1 | IMPLEMENTED |
| vision.py | `deproject` | 4/7 | IMPLEMENTED |
| vision.py | `to_robot` | 4/4 | IMPLEMENTED |

### Dashboard

รายการฟังก์ชัน JS ที่ตั้งชื่อใน script หลัก สถานะ IMPLEMENTED คือพบใน source ที่ผ่าน syntax check ผล smoke เฉพาะส่วนที่ทดสอบแสดงข้างต้น ไม่ได้วัด coverage ของ JavaScript หรือทดสอบทุก event ใน browser จริง

| ฟังก์ชัน | สถานะ |
|---|---|
| `translate` | IMPLEMENTED |
| `colorProfile` | IMPLEMENTED |
| `selectedColor` | IMPLEMENTED |
| `faultMessage` | IMPLEMENTED |
| `nextAction` | IMPLEMENTED |
| `explainBlocker` | IMPLEMENTED |
| `tone` | IMPLEMENTED |
| `show` | IMPLEMENTED |
| `wizardChecks` | IMPLEMENTED |
| `checklist` | IMPLEMENTED |
| `wizardProgress` | IMPLEMENTED |
| `rememberStep` | IMPLEMENTED |
| `preferredStep` | IMPLEMENTED |
| `route` | IMPLEMENTED |
| `downloadJson` | IMPLEMENTED |
| `resetFeed` | IMPLEMENTED |
| `refreshFeeds` | IMPLEMENTED |
| `button` | IMPLEMENTED |
| `addMeasurements` | IMPLEMENTED |
| `filterSetupInputs` | IMPLEMENTED |
| `fillInputs` | IMPLEMENTED |
| `labelledSource` | IMPLEMENTED |
| `currentPayload` | IMPLEMENTED |
| `updatePresetSummary` | IMPLEMENTED |
| `fillReference` | IMPLEMENTED |
| `renderAutomaticGeometry` | IMPLEMENTED |
| `readReference` | IMPLEMENTED |
| `draftMeasurements` | IMPLEMENTED |
| `plotWorkspace` | IMPLEMENTED |
| `calculateWorkspace` | IMPLEMENTED |
| `loadDraft` | IMPLEMENTED |
| `renderAdvancedDraftStatus` | IMPLEMENTED |
| `renderDraftControls` | IMPLEMENTED |
| `showMotionTasks` | IMPLEMENTED |
| `showDisabledReasons` | IMPLEMENTED |
| `renderAccess` | IMPLEMENTED |
| `renderMode` | IMPLEMENTED |
| `permission` | IMPLEMENTED |
| `applySession` | IMPLEMENTED |
| `post` | IMPLEMENTED |
| `fetchSession` | IMPLEMENTED |
| `applyCurrentSession` | IMPLEMENTED |
| `renderDiagnostics` | IMPLEMENTED |
| `renderHeadline` | IMPLEMENTED |
| `renderModeCard` | IMPLEMENTED |
| `labSwatch` | IMPLEMENTED |
| `renderColors` | IMPLEMENTED |
| `renderSetup` | IMPLEMENTED |
| `render` | IMPLEMENTED |
| `act` | IMPLEMENTED |
| `closeTeach` | IMPLEMENTED |
| `beginTeach` | IMPLEMENTED |
| `pickColor` | IMPLEMENTED |
| `offline` | IMPLEMENTED |
| `scheduleReconnect` | IMPLEMENTED |
| `acceptStatus` | IMPLEMENTED |
| `restartStatus` | IMPLEMENTED |
