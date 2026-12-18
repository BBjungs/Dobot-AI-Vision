# Dobot AI Vision — Jetson Host Validation & Commissioning

**ผลล่าสุด [Phase 2 วันที่ 18 ธันวาคม 2026](PHASE2_REPORT.md)** ผ่าน 141/141 ทดสอบ GetPose ดิบ 236/236 แพ็กเก็ต ภาพใหม่มี XYZ 1,099/1,103 เฟรม Calibration 1/3 และ Motion BLOCKED

---

## บันทึกก่อน Phase 2

## ผลบนเครื่องจริง 18 ธันวาคม 2026 เวลาไทย

สรุปสถานะปิดงานจาก end.log พบ service active, Robot Health READY, กล้องสีและ RGB-D สด, ไม่มี Alarm, หัวดูดปิด, IDLE, motion_active false, Commissioning, physical_safety NOT READY และ station_verified false

### การสำรองและโหลดระบบ

- ฐาน Git 457b25c69af3a049803b47a52a683c3ce20c79be มีงานแก้ไขเดิมและรายการลบที่ stage ไว้ บันทึกสถานะเดิมใน git.txt และสำรองโค้ด ชุดทดสอบ config เอกสาร และตัวตรวจสอบใน backups/readiness-iSnzFKdx/original.tgz ไม่มีการ reset, stage หรือ commit งานผู้ใช้ ไม่แก้ไฟล์ .swp
- ตรวจ cycle, station, reference, commissioning, calibration, magician, vision, camera, interlock, robot_model, lan, __main__, Dashboard, การเปิดบริการ, check_dobot_station.py, โปรไฟล์, เอกสาร และ tests ใช้บริการเดิมเป็นเจ้าของ Serial แต่เพียงผู้เดียว
- ตรวจ IDLE, สถานะหัวดูดและเงื่อนไขก่อนเริ่มบริการใหม่หนึ่งครั้ง เก็บท่านิ่งเดิมใน pre-reload.json มีการหยุดสั้น ๆ ของภาพและหน้าเว็บ สคริปต์ตรวจหลังโหลดหยุดเมื่อเงื่อนไขสถานะยังไม่ครบหลัง connect ตอบ 200 ไม่ได้บันทึกว่าเงื่อนไขใดเปลี่ยน ตรวจซ้ำพบคิวว่างและอ่านได้แล้ว จึงคืนการเลือกสีเหลืองเดิมผ่าน Dashboard โดยไม่ restart ซ้ำ ดู reload.log, recheck.json, verify.log
- สถานีโหลด config/station.yaml จริงทั้งก่อนและหลัง PID backend 16244 เปลี่ยนเป็น 31596 ส่วน config/station.local.yaml ไม่มี ไฟล์ station.commissioning.local.yaml เป็นเพียงร่าง ตรวจไฟล์ก่อนและหลังใน summary.log ไม่พบการเปลี่ยน station.yaml, ร่าง, colors.local.json หรือ orbbec.yaml ตั้งค่าเพิ่มเฉพาะคำรายงานวงจรตัดไฟใน config/presets/dobot_station_open.yaml
- ก่อนแก้ source และ runtime ตรงกันที่ `6bf0968d047013e7433f5499c248554afba298c3a5f9096f6fa64c750583244c` หลังแก้ตรงกันที่ `90f439855a56da46bff47d461410c5d8c105310f4c6f6da16a83a49bc02c7913` ตรวจหน้าเว็บ port 8080 เทียบไฟล์ตรงกันที่ `bf195530a2ef86285a70d5b11ee67bd97dd458cd121ab0feddf8e2e12046f8c1` ค่า source_version ครอบคลุมโมดูล Dashboard และ presets ส่วน config สถานีมี SHA แยก
- ข้อสังเกตด้านสิทธิ์เดิม config/dashboard.env มี LAN allowlist 0.0.0.0/0 กว้างกว่า 172.30.10.102/32 ในโปรไฟล์ จึงไม่จำกัด IP ผู้ควบคุมเฉพาะเครื่องนั้นในระดับแอป ยังไม่ได้แก้สิทธิ์เข้าถึงเครือข่ายหรือทดสอบจากภายนอก

### การอ่านภาพและการวิเคราะห์

| หลักฐาน | ก่อนแก้ | หลังแก้ | วัดซ้ำ |
|---|---:|---:|---:|
| จำนวนสถานะ API ใน 60 วินาที | 240 | 240 | 240 |
| RGB สด | 240 | 240 | 240 |
| RGB-D สด | 239 | 239 | 238 |
| เป้าหมาย Locked และมี preview | 240 | 240 | 238 |
| ความนิ่งเป้าหมายพร้อม depth | 230 | 231 | 211 |
| XYZ ในกรอบกล้อง | 238 | 238 | 234 |
| มัธยฐาน RGB-D FPS | 21.75 | 19.23 | 19.63 |
| P95 ความต่างเวลา RGB กับ depth ที่มีข้อมูล (ms) | 41.69 | 43.05 | 43.12 |

ค่าเฟรมต่างกันตามช่วงเก็บ ยังระบุสาเหตุการเปลี่ยนอัตราเฟรมไม่ได้ ช่วงวัดซ้ำมี RGB สดครบ ขาดคู่ RGB-D สองครั้ง อีกสองครั้งมีคู่ภาพแต่ snapshot เป้าหมายยังไม่มีตัวอย่างความลึก และอีกสองครั้งไม่มี snapshot สด ไม่มีข้อความผิดพลาดจากกล้องในหกตัวอย่างนี้ เกณฑ์อายุเดิม 0.45 วินาทีและ sync slop 45 ms ยังคงเดิม ไม่ใช้ตำแหน่งเก่าทดแทน จึงอาจเห็นข้อความรอเป้าหมายชั่วคราวใน check-final.log และกลับเป็นสดใน end.log

### สิ่งที่ยังต้องแยกจากผลผ่าน

การทดสอบจริงพิสูจน์การสื่อสารและการตรวจจับในมุมกล้องนี้เท่านั้น เวลาเปิดพอร์ตยังมี retry และ TCP สองช่วงต่างกันจึงยังยืนยันตำแหน่งเดิมข้ามการเชื่อมต่อไม่ได้ ไม่ได้ทดสอบการตัดไฟ การออกแรงดูด การขยับจริง หรือความแม่นยำการหยิบ การคำนวณออฟไลน์ดำเนินการได้โดยไม่ต้องใช้ RoboDK ส่วนการตรวจชนด้วยไฟล์โมเดล .robot ยังไม่ได้ผล

[หลักฐานการทดสอบ](TEST_RESULTS.md) · [เกณฑ์ความพร้อม](RUNTIME_READINESS.md) · [ขอบเขตอุปกรณ์](HARDWARE_CAPABILITY_REPORT.md)

---

## บันทึกเดิมก่อนวันที่ 18 ธันวาคม 2026 เก็บไว้เพื่อเปรียบเทียบ

16 ธันวาคม 2026 เวลา 21:32–21:36 น. (Asia/Bangkok) · Workspace `/home/jetson/dobot_vision_ws` · ฐาน Git `457b25c69af3a049803b47a52a683c3ce20c79be`

## สรุปและ Deployment Readiness

**ยังไม่อนุมัติ Auto Jacobian หรือ Continuous Tracking** พบฮาร์ดแวร์ Jetson และบันทึกการสตรีม Orbbec ที่ยังอัปเดตอยู่ แต่กระบวนการตรวจอยู่ใน sandbox ไม่สามารถอ่าน runtime ของ Dobot หรือทดสอบระบบหยุดจริงได้ ข้อมูลร่างที่วัดแล้วคงไว้ทั้งชุด ไม่มีการเปิด Operation, restart, เขียนคำสั่งไปยังอุปกรณ์ หรือแก้ระบบเครือข่าย

| โหมด | ผลรอบนี้ | ข้อกำหนดที่ยังต้องยืนยัน |
|---|---|---|
| Monitor | PASSED ในซอฟต์แวร์ / BLOCKED บน Host | ไม่มีข้อบังคับ GPIO ต้องเข้าถึงบริการและข้อมูลสด |
| Diagnostics และร่างแบบอ่านอย่างเดียว | PASSED ใน mock / BLOCKED สำหรับการอ่านจริง | ใช้ reader ของบริการและสิทธิ์ตามโหมด ปุ่มทดสอบ serial ต้อง IDLE ใน Monitor ยังคงจำกัดคำสั่ง |
| Simulation | PASSED ใน test doubles | ไม่เปิด GPIO หรือ serial จริง การจำลองผ่าน RoboDK ยังไม่ทดสอบ |
| Auto Jacobian | NOT READY | ตรวจรับระบบป้องกันและหยุด น้ำหนัก เรขาคณิต workspace และท่าสังเกตการณ์ ตรวจ RGB, สีที่เลือก, เป้านิ่ง, ทิศ ±X/±Y และขอบเขต probe ต้องมีสิทธิ์ผู้ควบคุม ไม่ต้องมี Jacobian ก่อนทำครั้งแรก |
| Continuous Tracking รวม Auto Center และ X/Y | NOT READY | เงื่อนไขร่วมข้างต้นและแผนที่ภาพที่รับรอง ผลสอบเทียบต้องตรงกล้อง ความละเอียดและทิศแกน ตรวจ target lock และพฤติกรรมเมื่อเป้าหาย |
| Pick and Place | NOT READY | เพิ่ม RGB-D ลงทะเบียน, LAB ที่ตรวจรับ, hand-eye, ขอบเขตหยิบและวาง, การทดสอบ tracking และ approach, เซนเซอร์ vacuum และ payload รวม |
| Hardware Acceptance | NOT TESTED | ไม่มีผลตรวจระบบหยุดอิสระ ระยะหยุด การตัดการเคลื่อนที่เมื่อสื่อสารขาด หรือการจับจริงในรอบนี้ |

## Hardware Discovery Results

| รายการ | หลักฐานและผล | ระดับการยืนยัน |
|---|---|---|
| Jetson | Device tree ระบุ NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super, aarch64, MemTotal 7,661,460 kB | อ่านจากระบบ |
| OS และ ROS | Ubuntu 24.04.5 LTS, Linux 6.8.12-1029-tegra, L4T R39 revision 2.2, ROS_DISTRO=jazzy หลัง source | อ่านจากระบบ ไม่ยืนยัน ROS graph |
| Orbbec | USB 2bc5:0614, SDK model SV1301S_U3, S/N AY2A760003E, firmware RD3013, USB3.0, wrapper 1.5.22, SDK 1.10.37 | USB sysfs และ log ของ node กับ SDK ตรงกัน |
| RGB / Depth | RGB MJPG 640×480 และ depth ดิบ Y11 640×400 ตั้งไว้ 30 FPS ทั้งคู่ | หลักฐานเปิดสตรีม ไม่ยืนยันขนาดภาพ depth หลัง registration |
| อัตราสตรีมตัวอย่าง | RGB 30.10 FPS เวลา 21:33:37, depth 30.08 FPS และ SDK frameset 30.06 FPS เวลา 21:33:26 | Log ของ SDK ไม่ใช่อัตราคู่ภาพ ROS ที่ผ่านการ sync ในแอป |
| CameraInfo | fx=fy≈453.613, cx≈326.107, cy≈244.074 px, rational_polynomial, camera_color_optical_frame | จากร่างเดิมเท่านั้น ต้องเทียบ CameraInfo สด ค่า RGB-D 25.77 FPS ในร่างเป็นประวัติ |
| USB serial | CP2102N 10c4:ea60 บน 1-2.4 ผูกกับ ttyUSB0 ใน /sys/class/tty หมายเลข bridge ตรงกับ path ในร่าง | ไม่พบ /dev/ttyUSB0 หรือ /dev/serial/by-id ใน sandbox ไม่ยืนยันตัวแขนจาก USB bridge |
| Dobot | โปรไฟล์ระบุ Magician, ร่างเดิมบันทึกชื่อ AP-PTICEC และ firmware 3.7.0 | BLOCKED สำหรับ model, firmware, Alarm, TCP, joints, suction และ queue สด ไม่ใช้ค่าร่างแทน readback |

หลักฐานหลักอยู่ที่ `Log/OrbbecSDK.log.txt`, `log/runtime/orbbec_camera_node_3158_1797087292236.log` และ USB sysfs บันทึก node พบการเปิดสตรีมเวลา 19:36 น. และ SDK ยังเขียนระหว่างตรวจ ไม่คัดลอก log ขนาดใหญ่เข้าระบบควบคุมเวอร์ชัน

## Runtime Verification และสิทธิ์

| ช่องทาง | ผล |
|---|---|
| ผู้ใช้ | jetson UID 2002 ใน sandbox เห็นข้อมูล Host บางส่วน ไม่มีสิทธิ์ออกไปใช้ Host session โดยตรง |
| Systemd และ runtime | user bus ถูกปฏิเสธ, journal ใน sandbox ไม่มีรายการ เห็น control.sock โหมด 0600 แต่ connect ถูกปฏิเสธ ไม่สรุปว่าบริการหยุด |
| USB และ GPIO | เห็น sysfs แต่ไม่มี /dev/bus/usb, ttyUSB หรือ gpiochip ใน sandbox การไม่เห็นอุปกรณ์ไม่พิสูจน์ว่าไม่ได้ติดตั้ง |
| DDS | ทดสอบ node/topic/service list ที่ domain 41 และ LOCALHOST พบ getifaddrs และ UDP socket ถูกปฏิเสธ รายการระบบพื้นฐานหรือ exit 0 จึงไม่ยืนยัน graph |
| TCP/UDP/HTTP/WS | สร้างทั้ง SOCK_STREAM และ SOCK_DGRAM ไม่ได้ (EPERM) ทดสอบ HTTP และ WebSocket upgrade บน loopback :8080 ไม่สำเร็จ ยังไม่ได้ตรวจจาก LAN จริง |
| Local configuration | อ่านได้ ตรวจ SHA-256 ก่อนและหลังตรงกันทั้ง 9 ไฟล์ ได้แก่ YAML สถานี ร่าง ตัวอย่าง observed กล้อง presets สองชุด สี 4 รายการและไฟล์โมเดล |
| Git Index | .git ถูก mount แบบ ro สร้าง index.lock ไม่ได้ มี staged deletions ของ Log สองไฟล์อยู่ก่อนรอบนี้ |

**SHA-256** จาก `source_version()` ก่อนแก้คือ `34137a8ae064bbd5b7f62e7a701e7533680fd22a10bb08b0f44014331037aaae` ตรงกับ FINAL_VALIDATION_REPORT.md หลังแก้ Dashboard คือ `9d3c5ccc2fe8249c3fbcfa3a99029dce1f083603e28bf4c207f0ebe5d6f7818c` ค่า runtime ยัง UNKNOWN ไม่มีหลักฐานสรุปว่าเป็นรุ่นเก่าหรือใหม่

## Dobot Native Alarm Verification

ตรวจเส้นทาง Magician.alarm_bits → exchange(20, size=16) และ status/alarms ตามซอร์สปัจจุบัน คำสั่งใช้ checksum และตรวจขนาด payload ตัวแสดงเลขบิตเริ่มจากบิตต่ำสุดของไบต์แรก ค่าที่ไม่เป็นศูนย์ทำให้ Alarm active ส่วนอ่านล้มเหลวไม่ถือว่า clear การทดสอบ mock ครอบคลุม timeout, USB หลุด, fault ที่ยังค้างหลังอ่านได้ปกติ, คิว 64 บิต และ STOP UNCONFIRMED ข้าม restart

**BLOCKED** ไม่สามารถตรวจ GetAlarmsState กับแขนจริงหรือดึงคู่มือผู้ผลิตผ่านเว็บได้ เอกสาร PDF ใน config เป็น Product Overview จึงยังยืนยันความยาว bitmap และชื่อแต่ละบิตสำหรับ firmware จริงไม่ได้ ต้องเทียบคู่มือโปรโตคอลที่ตรงรุ่นกับผลอ่านสดโดยไม่ก่อ Alarm จริง คิวจาก ID 84/246 มีเฉพาะเมื่อ backend ติดตามคำสั่งเดิม ค่า null ไม่ยืนยันว่าคิวว่าง ห้ามสร้างการเคลื่อนที่เพื่อให้มีข้อมูลคิว

ปรับเฉพาะ `dobot_vision/dashboard.html` และเพิ่มการตรวจใน `tests/dashboard_smoke.py` เพราะข้อความเดิมรวมสัญญาณขาดกับข้อมูลเก่าไว้แบบเดียวกัน ใน Diagnostics ช่อง Alarm แสดง NORMAL หรือ ALARM ACTIVE พร้อมข้อมูลดิบเมื่อสดเท่านั้น แยก COMMUNICATION LOST, FEEDBACK STALE, DISCONNECTED และ UNKNOWN ช่อง Robot Health แสดง STOP UNCONFIRMED หรือ FAULT ค้างแยกต่างหาก จึงเห็น Alarm สดและข้อขัดข้องเดิมพร้อมกันได้ NORMAL ในช่อง Alarm ไม่อนุมัติ Motion เมื่อขาดการติดต่อ Dashboard ทั้งหมด ไม่มีสถานะสดให้วินิจฉัย Dobot จึงไม่ควรตีความว่าเป็นการขาด serial โดยอัตโนมัติ

## Configuration Inventory และ Missing Parameters

`config/station.yaml` มี motion เป็น null ไม่พบ station.local.yaml ร่าง `config/station.commissioning.local.yaml` revision 2 ยังไม่ผ่านการอนุมัติ ไม่มี reviews และ payload_scale_confirmed เป็น false ตรวจพบว่ารุ่นกล้อง serial firmware ความละเอียด RGB และตัวระบุ USB bridge บันทึกตรงอยู่แล้ว **ไม่มีช่องว่างที่เติมได้จากหลักฐานสดรอบนี้** จึงไม่แก้ร่าง อัตรา FPS จาก SDK และขนาด raw depth ไม่ควรเขียนทับค่า synchronized/registered ของ ROS

| กลุ่ม | งานที่เหลือ |
|---|---|
| Auto Detectable | ยืนยัน robot serial, device name, firmware, TCP bias, TCP/joints, alarm, CameraInfo, optical frame, registered depth และ RGB-D FPS ผ่าน backend สด ใช้ข้อมูลที่ตรงอยู่แล้ว ไม่ต้องกรอกใหม่ |
| Automatically Calculated | ตรวจ kinematics_mm, joint_map, elbow_branch และ joint_2_minus_3_limits_deg ที่ยังว่าง เทียบตัวอย่างท่ากับหลักฐานโมเดล ตรวจ workspace_mm ที่ได้กับสถานีจริง shoulder_above_mount_mm ขึ้นกับวิธีอ้างอิง datum ร่างมี measured_table_z_mm แล้ว ภายหลังต้องวัด Jacobian และบันทึก resolution, radius และทิศทาง |
| Manufacturer Reference | ตรวจข้อจำกัดรายแกนและพิกัด payload 500 g ในร่างกับรุ่นจริง น้ำหนักกล้องตามสเปกไม่ยืนยันน้ำหนักชุดติดตั้ง ข้อมูลผู้ผลิตไม่ใช่ผลตรวจรับ |
| Physical Measurement | รายการด้านล่าง ค่า tracking_axes และ pid_gains ที่ว่างให้ตรวจตาม controller และวิธีสอบเทียบที่ใช้ ไม่ต้องเดาค่าล่วงหน้า |
| Safety Verification | ยังไม่มี feedback_path, stop_verified, verified, tracking_axes_verified, tracking_verified, hand_eye_verified และ approach_verified ที่ผ่านการรับรอง ตรวจเฉพาะรายการที่ใช้ในโหมดนั้น |

### Required Physical Measurements

| ลำดับงาน / ค่าที่ยังต้องวัดหรือยืนยัน | หน่วย | วิธีตรวจสอบโดยผู้รับผิดชอบสถานี | เหตุผล |
|---|---|---|---|
| ก่อน Auto Jacobian · tool_mass_g และจุดศูนย์ถ่วง | g, mm | ชั่งชุดกล้อง ขายึด หัวดูดและอุปกรณ์ที่ติดตั้งรวมกันตามแบบฟอร์มเดิม ตรวจตำแหน่งศูนย์ถ่วงและแรงบิดตามข้อกำหนดรุ่น ไม่ต้องกรอกส่วนย่อยซ้ำเมื่อผลรวมได้รับการยืนยัน | ตรวจภาระที่ข้อมือ |
| assembly_drop_mm | mm | วัดแนวดิ่งจาก TCP ถึงส่วนต่ำสุดของชุดติดตั้งรวมขายึดและสาย หรือยืนยันจากขอบเขตติดตั้งที่สำรวจและตรวจสอบแล้ว | ตรวจว่าชุดติดตั้งไม่ชนโต๊ะ |
| ระดับโต๊ะและระยะเผื่อ | mm | ตรวจ datum และการวัดเดิม −138 mm กับกรอบพิกัดที่ใช้ ตรวจ clearance ในร่าง 10 mm ว่าเหมาะกับความคลาดเคลื่อนจริง ไม่กรอกซ้ำหากมีหลักฐานเพียงพอ | กำหนดขอบเขต Z |
| workspace_mm และข้อจำกัดข้อต่อร่วม | mm, ° | สำรวจระยะถึงสิ่งกีดขวาง ขอบโต๊ะ สาย และพื้นที่รอบท่าสังเกตการณ์ เทียบขีดจำกัดรายแกนและ J2−J3 กับข้อมูลผู้ผลิตและโมเดล ไม่หาขีดจำกัดด้วยการขับไปชน | ตรวจทุก segment และบริเวณ probe |
| ท่าสังเกตการณ์และกล้อง | mm, °, px | เทียบ TCP/J1–J4 และ tool bias สดกับท่าที่บันทึก ตรวจว่ากล้องยึดแน่นและเป้าสีอยู่ในภาพ ตรวจขอบเขต probe เดิม 2 mm ทั้งสองทิศของแต่ละแกนแบบ offline ก่อนตรวจรับ | ป้องกันการใช้กรอบอ้างอิงหรือท่าที่เปลี่ยนไป |
| ระบบหยุดและสัญญาณอนุญาต | ms, mm และผลตรวจรับ | ใช้ผลทดสอบจากผู้ตรวจรับภายใต้ขั้นตอนความปลอดภัยสถานี ตรวจเวลาตอบสนอง ระยะหยุด การขาดสัญญาณและการคงหยุด กำหนดเกณฑ์จากการประเมินความเสี่ยง | timeout ของแอปไม่รับรองการหยุดจริง |
| เฉพาะ Continuous Tracking · Jacobian และทิศแกน | px/mm, px, mm | หลังผ่านการตรวจรับก่อนเคลื่อนที่ ให้ผู้ควบคุมตรวจผลสอบเทียบ แกน X/Y ความละเอียดและช่วงใช้งานตามขั้นตอนเดิม | ป้องกันการแก้ตำแหน่งผิดทิศ |
| เฉพาะหยิบ · tool_from_camera, cup_z_offset_mm และน้ำหนักชิ้นงาน | mm, quaternion ไม่มีหน่วย, g | สอบเทียบ hand-eye ด้วยจุดตรวจแยก วัดระยะหัวดูดและยืนยันน้ำหนักชิ้นงานที่ระบุในร่าง | แปลงตำแหน่ง 3D และตรวจ payload รวม |
| เฉพาะหยิบ · pick_xy_mm, pick_surface_z_mm, place_pose_mm_deg, clearance_mm, safe_z_mm | mm, ° | สำรวจพื้นที่หยิบ ระดับผิว ท่าวางและแนวยก ตรวจ approach และสัญญาณ vacuum จริงแยกตามแผนตรวจรับ | ป้องกันชนและการปล่อยชิ้นงานผิดตำแหน่ง |

## Safety Provider Status

ไม่พบ mapping ใน config/dashboard.env หรือ feedback_path ในร่าง ไม่ทราบว่ามีวงจรจริงติดตั้งหรือไม่ ตรวจหน้างานและการกำหนดค่าที่ service ใช้จริงก่อนสรุป Monitor, diagnostics, simulation และการเตรียมร่างไม่ต้องใช้ GPIO ส่วนการเปิด Motion ต้องมีระบบป้องกันและวงจรหยุดอิสระจาก Jetson ที่ตรวจรับแล้ว

ใช้ GPIO เดิมหรือผู้เผยแพร่จากระบบภายนอกที่ผ่านการตรวจรับผ่าน path เดิมหรือ DOBOT_VISION_INTERLOCK_FILE อย่างใดอย่างหนึ่ง คงการตรวจ path, ชนิดไฟล์, อายุข้อมูลที่กำหนด 0.25 s ในร่าง, identity และหลักฐาน operator การค้นพบไฟล์ไม่พิสูจน์ความปลอดภัย ไม่สร้างไฟล์ permit ไม่ใช้ Alarm clear แทนวงจรจริง RGB tracking ไม่ต้องมี hand-eye เต็มรูปแบบ และยกเว้น vacuum ได้เฉพาะเมื่อมีหลักฐานอนุมัติ tracking_without_vacuum สำหรับฮาร์ดแวร์ชุดนั้นและหัวดูดปิด งาน approach/grab ยังคงต้องใช้ vacuum feedback จริง

## RoboDK Dependency Analysis

| ประเภท | หลักฐานและข้อสรุป |
|---|---|
| Optional Dependency | robot_model.py import robodk.robolink/robomath ภายในฟังก์ชัน reference.py เรียก model_reference แบบ background หากขาดโมดูลแสดง ROBODK_UNAVAILABLE ยังอ่านสถานะและสร้างร่างทั่วไปได้ |
| Conditional Runtime Dependency | commissioning.py ตรวจหลักฐาน model และ collision แล้วคง robot_model_sha256 ของโปรไฟล์ไว้ station.py สร้าง ModelPathCheck เมื่อมี hash ส่วน magician.py ตรวจท่าอีกครั้งหลังตรวจเส้นทาง โปรไฟล์ที่พึ่งโมเดลต้องใช้ SDK และ simulator ที่ใช้งานได้ ห้ามลบ hash เพื่อผ่าน gate |
| Reference Model | config/Dobot-Magician.robot และแหล่งอ้างอิงใน draft ใช้ประกอบ geometry และ collision ไม่ใช่หลักฐานสถานีจริง |
| Development / tests | tests/test_automatic_station.py ตรวจ model extraction และปฏิเสธ collision ผ่าน doubles ส่วน dashboard_smoke.py ตรวจข้อความอ้างอิง ชื่อ robot_model ใน preset, lan_direct.py และ test fixtures เป็นข้อมูลเครื่อง ไม่ใช่การ import SDK |
| Deployment / unused | ไม่มีการติดตั้งหรือเปิด RoboDK เป็นบริการบังคับใน launch, start.sh หรือ systemd มีข้อความ provenance ใน __main__.py และ Dashboard ไม่พบเหตุให้ลบ dependency ใด |

หลัง source ROS และ camera overlay แล้วไม่พบโมดูล robodk หรือคำสั่ง RoboDK ใน PATH ไม่ได้ติดตั้งอะไรเพิ่ม ยังไม่ยืนยันการทำงานของ simulator จริงบนเครื่องนี้

## Integration Test Results

| ชุด | ผล |
|---|---|
| Pipeline, PID, Auto Jacobian, Continuous Tracking, Pick and Place จำลอง | 24 PASSED |
| Automatic station และ compatibility | 18 PASSED |
| Dashboard access, API, WS handler, LAN และ ownership | 15 PASSED |
| Safety provider | 12 PASSED |
| Native monitoring และ fault injection จำลอง | 12 PASSED |
| ROS Integration แบบ lan-direct และ https-accounts | 2 BLOCKED |
| รวม pytest | 81 PASSED / 83 รวม ไม่มี skip ไม่พบผลถดถอยในส่วนที่รันได้ |
| Dashboard smoke นอก pytest | PASSED รวมสถานะ Alarm, stale, disconnected, unknown และ STOP UNCONFIRMED พร้อม Alarm active |
| SHA ของ config และ git diff --check | PASSED |

pytest รายงาน FAILED 2 รายการและ exit ไม่สำเร็จ รันทั้งชุดและรัน tests/test_ros_integration.py แยกแล้วพบ PermissionError errno 1 ที่ socket.socket() ทั้งสองครั้งก่อนเริ่ม DDS จึงจัดเป็น BLOCKED ยังไม่มีผลผ่าน end-to-end และไม่มีการลดเงื่อนไขทดสอบ

## Repository Cleanup Results

Git Index มี staged deletion ของ Log/OrbbecSDK.log.1.txt และ Log/OrbbecSDK.log.txt อยู่แล้วก่อนเริ่มรอบนี้ ตรวจ git ls-files Log แล้วว่าง ไฟล์จริงยังอยู่ประมาณ 100 MiB และ 5.2 MiB ตามลำดับ ไม่ต้องใช้ git rm ซ้ำ รักษา staging เดิม ไม่มี commit, push หรือ rewrite ตรวจ git check-ignore ครอบคลุม Log/ และ log/ แล้ว

Orbbec SDK XML ระบุ MaxFileSize 100 และ MaxFileNum 3 พบ .1 จริง นโยบาย deploy/dobot-vision.logrotate ใช้กับ ROS runtime/*.log เท่านั้น ขนาด 10 MiB เก็บ 5 รอบต่อชื่อ มีความเสี่ยงข้อความสูญหายระหว่าง copytruncate ไม่พบ logrotate ใน environment นี้ ไม่ติดตั้งหรือหมุนไฟล์ขณะตรวจ

## Remaining Blockers และคำสั่งบน Host

รันใน login session ของเจ้าของ user service ชื่อ jetson ที่มี XDG_RUNTIME_DIR และ user bus ใช้งานได้ ต้องได้รับอนุญาตให้ใช้ Unix socket, TCP loopback และ DDS UDP ในเครื่อง สิทธิ์อ่าน sysfs และรายการอุปกรณ์เพียงพอสำหรับตรวจชื่อ ผู้ใช้บริการต้องมีสิทธิ์ serial/USB ที่ติดตั้งไว้เดิม ไม่ต้องเปิด serial โดยตรง ไม่ใช้ sudo กับ user service

```bash
cd /home/jetson/dobot_vision_ws
source /opt/ros/jazzy/setup.bash
source install/camera/local_setup.bash
export ROS_DOMAIN_ID=41 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
systemctl --user status dobot-vision.service --no-pager
journalctl --user -u dobot-vision.service -g 'source SHA-256' -n 3 --no-pager
lsusb
ls -l /dev/serial/by-id/ /dev/ttyUSB* /dev/bus/usb/
ros2 node list --no-daemon
ros2 topic list --no-daemon
ros2 service list --no-daemon
python3 -B check_dobot_station.py
python3 -B -m dobot_vision status
python3 -B -c 'from dobot_vision.__main__ import source_version; print(source_version())'
curl --noproxy '*' --max-time 3 -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
git diff --cached --name-status
git ls-files Log
ls -lh Log/OrbbecSDK.log*.txt
```

เทียบ source_sha256 จาก status กับค่าใน workspace ตรวจ robot_feedback_fresh, robot, camera_info, camera_metrics, camera_controls, controller_queue, fault_reason และ stop_unconfirmed หลายตัวอย่าง ถ้า runtime เก่าอาจไม่มีฟิลด์ใหม่ จากเครื่องใน allowlist เดิม 172.30.10.102 ใช้เบราว์เซอร์เปิด http://172.30.10.101:8080/ และตรวจ Network → WS → /ws/status ว่าได้ 101 และ JSON ต่อเนื่อง ไม่กดปุ่มควบคุม หากไม่ตรงกับ network ที่ตรวจรับให้หยุดตรวจและรายงาน ไม่แก้ allowlist

ทดสอบใน session ทดสอบแยกที่อนุญาต TCP/UDP และ Unix sockets ใช้ domain 147 ว่างตาม test fixture ตรวจว่าไม่มีระบบใช้งาน domain นี้ก่อนเริ่ม การทดสอบใช้พอร์ตชั่วคราวและ serial path ที่ไม่มีจริง ห้ามชี้ไปอุปกรณ์จริง

```bash
cd /home/jetson/dobot_vision_ws
source /opt/ros/jazzy/setup.bash
source install/camera/local_setup.bash
python3 -B -m pytest -p no:cacheprovider -q tests/test_ros_integration.py
python3 -B -m pytest -p no:cacheprovider -q tests
python3 -B tests/dashboard_smoke.py
```

หาก SHA ไม่ตรง ให้ตรวจ working directory ของ unit และซอร์สที่อนุมัติ สำรอง config และหลักฐาน ตรวจผลทดสอบ กำหนดช่วง maintenance ที่ได้รับอนุญาตและยืนยันสภาพหยุดของสถานีก่อนให้ผู้รับผิดชอบนำรุ่นใหม่ขึ้นบริการ จากนั้นเทียบ SHA, HTTP/WS, ROS และ feedback ซ้ำแบบอ่านอย่างเดียว ไม่สั่ง restart ในรอบตรวจนี้ การตรวจ staged diff ใช้สิทธิ์อ่าน ส่วนการ commit ในภายหลังต้องมีสิทธิ์เขียน Git Index และตรวจรายการ staged ที่มีอยู่ก่อน
