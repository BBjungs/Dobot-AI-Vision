# Dobot AI Vision activation and acceptance

ผลหลังแก้การสื่อสารอยู่ใน [รายงาน Hardware Diagnostics](hardware-diagnostics.md). การเชื่อมต่อและ TCP ผ่านทั้งคู่หลังเพิ่มการรอ GetPose เฟรมแรก. ภาพ RGB ยังมืดและการตรวจเป้าจริงยังค้าง.

## ผลสลับบริการจริง · 4 ธ.ค. 2026

- ผู้ปฏิบัติงานยืนยันว่าแขนหยุดนิ่ง หัวดูดว่าง พื้นที่ปลอดคนและสิ่งกีดขวาง และระบบหยุดฉุกเฉินพร้อมใช้งาน. หยุดและ mask `dobot-eye-center-live.service` กับ `dobot-eye-center-camera.service`. เก็บลิงก์เดิมใน `backups/legacy-autostart-retired.VVZ3zZ/` และยืนยันว่า TCP 8080, serial และ USB กล้องว่างก่อนเปิดระบบใหม่.
- `dobot-vision.service` active และ enabled. PID 30963 เป็น launch, PID 30985 เป็น Orbbec จาก overlay ใหม่ และ PID 30986 เป็น dashboard. Startup อยู่ใน IDLE โดยยังไม่เปิด serial. ตั้ง `DOBOT_VISION_MONITOR_ONLY=1` ใน service เพื่อระงับคำสั่ง Motion. หน้าเว็บ LAN และ WebSocket ตอบกลับจาก process ใหม่. LAN POST ด้วยคำสั่ง status ที่ไม่มีผลต่อแขนได้ HTTP 403.
- Orbbec รายงานรุ่น SV1301S_U3, firmware RD3013, ROS wrapper 1.5.22 และ SDK v1.10.37. กล้องส่งสี 640 × 480 และ depth ต้นทาง 640 × 400. ภาพ depth ที่ลงทะเบียนแล้วมีขนาด 640 × 480, frame `camera_color_optical_frame` และ encoding `16UC1` เป็น mm. CameraInfo มี fx=fy≈453.61, cx≈326.11, cy≈244.07. ภาพ RGB และ depth ตอบกลับเป็น JPEG จาก backend ใหม่ทั้งคู่.
- ตัวอย่าง WebSocket 25 เฟรมมี timestamp ต่างกันทั้งหมด. ค่ามัธยฐาน RGB 26.98 fps, depth 22.27 fps และคู่ RGB-D 22.29 fps. Timestamp RGB–depth ต่างกัน 0.45–33.03 ms (มัธยฐาน 26.06 ms). สัดส่วน depth ใช้ไม่ได้ 43.49–43.72%. ค่านี้รวมขอบภาพจากการลงทะเบียนและพื้นที่ที่อ่านระยะไม่ได้. ยังต้องเทียบขอบวัตถุและสเกลกับชิ้นงานจริง.
- ภาพ RGB ที่บันทึกได้มืดมาก และตัวอย่าง 25 เฟรมไม่พบเป้าแดง. ความสว่าง JPEG ที่เปอร์เซ็นไทล์ 99 เท่ากับ 7/255. ไดรเวอร์รายงานเปิด auto exposure แล้ว. การตรวจบล็อกแดงรอแสงที่เพียงพอและชิ้นงานจริง.
- CP210x ยัง enumerate ที่ `/dev/ttyUSB0` และเปิดพอร์ตได้ด้วยสิทธิ์เดิม. Connect แบบอ่านอย่างเดียวรายงาน `Dobot command 10 timed out`. การตรวจเฟรม 115200 8N1 แยกต่างหากได้ 0 bytes สำหรับ GetPose (10), GetAlarmsState (20) และ GetSuctionCup (62) ทั้งสองแบบของ DTR/RTS ที่ตรวจ. ปิดพอร์ตเมื่อจบการตรวจ. ยังไม่มี TCP, joint, alarm หรือ suction feedback จาก adapter ใหม่.
- Subscriber อ่านอย่างเดียวใน ROS domain 41 รับข้อความจริงจากทั้งสาม topic และพบ publisher `/camera/camera` สำหรับแต่ละ topic. บันทึกไว้ใน [ROS graph](evidence/activation-2026-12-04/ros-graph-direct.txt). [สถานะสุดท้าย](evidence/activation-2026-12-04/final-status.json) แสดง IDLE, RGB-D พร้อม และ GetPose ยังคง timeout. SHA-256 ของซอร์สที่บริการรายงานคือ `6aaa20a76d5dd2593efe9ee0a7d27a1868d063acb08afc65879c7a420f45575e`.

## สถานะก่อนสลับบน Jetson

- ก่อนสลับ ตรวจพบว่า user systemd PID 2118 ดูแลหน่วยเดิมทั้งสองหน่วยโดยใช้ `KillMode=control-group` และ `Restart=no`.
- Ubuntu 24.04.5, Python 3.12.3 และ ROS 2 Jazzy. Overlay ของ `orbbec_camera` คือ `/home/jetson/dobot_vision_ws/install/camera/orbbec_camera` โดยใช้ซอร์ส Orbbec SDK v1 revision `0ea4ab68f5b8ddf22998b7c45d251dc58ea2779e`.
- systemd user unit `dobot-vision.service` enabled. ใช้ `deploy/start.sh`, ROS domain 41 และกล้องจาก overlay ข้างต้น. Runtime จะแสดง SHA-256 ของซอร์สแอปผ่าน `/api/status` และ log ตอนเริ่ม.
- `dobot-magician.service` disabled. เจ้าของ TCP `172.30.10.101:8080` และ `/dev/ttyUSB0` คือ PID 2282 (PPID 2118, executable `/usr/bin/python3.12`) จาก `dobot-eye-center-live.service`. CWD คือ `/home/jetson/arm_magician_ws/.hardware-only-reset` ที่ถูกลบแล้ว. คำสั่งเดิมคือ Python entry point `dobot_auto_center/auto_center --mode hardware-home`.
- USB กล้องสี `2bc5:0511` และ depth `2bc5:0614` ถูกเปิดโดย PID 3275 (PPID 2278) ใน `dobot-eye-center-camera.service`. PID 2278 เป็น Python wrapper ลูกของ user systemd PID 2118. executable ของ 3275 คือ `orbbec_camera_node` ใน install tree เดิมที่ถูกลบ. ทั้งคู่ใช้ CWD ของระบบเดิม.
- `default.target.wants` ยังมี symlink ไป `dobot-eye-center-live.service` และ live unit มี `wants` ไป camera unit. ทั้งสองยังทำงานในหน่วยที่ systemd โหลดไว้ แม้ symlink จะชี้ปลายทางที่หายไป. ROS domain 0 แสดง `/camera/camera`, `/dobot_auto_center`, `/dobot_readback`.
- `headroom-dashboard.service` ใช้สคริปต์ในต้นทางเก่า แต่เป็น PID 2285 ที่ TCP 8787. ไม่พบว่าถือพอร์ต 8080, serial หรือกล้อง. Docker ไม่มี container ที่กำลังทำงานจาก `docker ps`. บัญชี jetson ไม่มี crontab และไม่พบ autostart desktop ของบัญชีนี้.
- USB serial CP210x (`10c4:ea60`) ถูก enumerate. ลิงก์ `/dev/serial/by-id/` ชี้ไป `/dev/ttyUSB0`; udev ให้กลุ่ม plugdev. การอ่าน TCP หรือ alarm ของโปรเจกต์ใหม่ยังต้องรอเจ้าของเดิมปล่อยพอร์ต.
- รับ header ของภาพ RGB จริงจากระบบเดิมบน ROS domain 0 โดยมี frame `camera_color_optical_frame`. ไม่มี depth topic จากระบบเดิมใน graph ที่ตรวจ และการรอ depth หมดเวลา. ข้อมูลจาก domain 0 ใช้ตรวจระบบเดิมเท่านั้น.
- รับ CameraInfo 640 × 480, TCP XYZ ประมาณ [187.21, 0, 137.24] mm และ joint feedback สี่แกนจาก topic เดิมโดยไม่เปิด serial เพิ่ม. เก็บค่าที่อ่านไว้ใน `config/station.observed.yaml`. ท่า TCP ที่อ่านได้ยังไม่ผ่านการตรวจว่าเป็น observation pose ที่ปลอดภัย.
- `sha256sum -c backups/SHA256SUMS` ผ่านทั้งสี่ไฟล์. ไฟล์ซอร์สและไลบรารีเดิมไม่ครบ. การ rollback จึงคืนโปรไฟล์และรายการบริการที่สำรองได้ แต่ไม่รับรองว่า runtime เก่าสามารถบูตได้จาก backup ชุดนี้.

## ผลซอฟต์แวร์

| ประเภท | ผล | ขอบเขต |
|---|---|---|
| Build และ deployment preflight | PASS | Python compile, shell syntax, systemd unit ตรงกับไฟล์ที่ติดตั้ง, ROS launch โหลดได้ และ Orbbec overlay resolve ได้ |
| Unit | PASS · 6 | LAB และ depth ROI, stability, การตรวจเส้นทางและพิกัด, feedback, serial read-only และ stop latch |
| Simulation | PASS · 3 | หยิบวางสองรอบพร้อมเงื่อนไข vacuum, ติดตามต่อหลังอยู่กลางภาพและระงับเมื่อเป้าหาย, approach/return โดยไม่เปิดหัวดูด |
| Integration | PASS · 1 | ROS DDS จริงส่งภาพสังเคราะห์ไปยัง RGB/depth preview, HTTP และ WebSocket, ตรวจการปฏิเสธคำสั่งเมื่อ station ยังไม่พร้อม |
| Hardware ของระบบใหม่ | ทดสอบแยกด้านล่าง | ใช้ Orbbec และ serial จริงใน IDLE |

รอบวันที่ 4 ธ.ค. ตรวจเฉพาะส่วนที่เปลี่ยนเพิ่มและผ่าน 3 รายการ ได้แก่ Unit ของ depth ROI และ stability สองรายการ และ Integration ของกล้องสังเคราะห์ผ่าน DDS ไปยัง API/WebSocket หนึ่งรายการ. Integration ครอบคลุม target lock, target stability, FPS, depth unit และตรวจว่าโปรไฟล์ร่างที่ดาวน์โหลดมีข้อมูลจาก stream แต่ยังตั้ง `verified` เป็น false. ไม่ได้รันชุด Simulation เดิมซ้ำ.

Fingerprint ของชุดทดสอบซอฟต์แวร์ก่อนเพิ่ม service guard คือ `4ab7402b3cb34e87cff475a524916193e9d4adea0dfa577d49a79441e72b715a`.

## Acceptance ของฮาร์ดแวร์

| Test | ผล | หลักฐานหรือสิ่งที่ยังขาด |
|---|---|---|
| 01 Legacy Process Removed | PASS | Runtime สองหน่วย inactive, masked และ MainPID=0 |
| 02 Port 8080 Released | PASS | พอร์ตว่างก่อนเริ่มบริการใหม่ หลังสลับมีเพียง dashboard PID 30986 |
| 03 New Service Active | PASS | Unit active, enabled และแอปอยู่ใน IDLE พร้อม service guard |
| 04 New Dashboard Online | PASS | HTTP และ WebSocket บน 172.30.10.101:8080 ตอบจากแอปใหม่ และ LAN command POST ได้ 403 |
| 05 Real Orbbec RGB | PASS | ได้ RGB 640 × 480 จากไดรเวอร์ใหม่. ภาพมืดมากและยังไม่ผ่านการตรวจเป้าสี |
| 06 Real Orbbec Depth | PASS | ได้ depth จริงแบบ 16UC1 ที่ลงทะเบียน 640 × 480. การเทียบสเกลกับชิ้นงานจริงยังค้าง |
| 07 RGB-D Synchronization | PASS | ได้ 25 คู่จริงและ timestamp ต่างกัน 0.45–33.03 ms. การเทียบขอบภาพกับชิ้นงานจริงยังค้าง |
| 08 Dobot Serial Connection | PASS | รอบแก้ไขตอบกลับหลังรอ link และอ่านต่อเนื่องได้ 150/150 |
| 09 Real TCP Feedback | PASS | รอบแก้ไขอ่าน TCP และ joint จริงผ่าน backend ใน IDLE |
| 10 Color Detection | BLOCKED | ภาพมืดและยังไม่มีตัวอย่างบล็อกแดงที่ยืนยันจากสถานี |
| 11 Station Profile Validation | BLOCKED | ยังไม่มี motion profile ที่บันทึกผลตรวจจริง และ `lab_verified` ยัง false |
| 12 Verified Stop Behavior | BLOCKED | ต้องตรวจปุ่มหยุดฉุกเฉินและทดสอบ stop ของแขนภายใต้การกำกับ |
| 13 Real Motion | NOT TESTED | ยังไม่มีการสั่ง Home หรือเคลื่อนแขนจริง |
| 14 Continuous Tracking | NOT TESTED | ต้องทดสอบแกน X, Y และสองแกน หลังผ่าน 11–13 |
| 15 Target Lost Protection | NOT TESTED | ต้องปิดเป้าระหว่าง tracking จริงและตรวจ stop. มี simulation แยก |
| 16 3D Localization | BLOCKED | ต้องวัด depth จริงเทียบระยะอ้างอิง และยืนยัน Camera-to-Tool transform |
| 17 Pre-Grasp | NOT TESTED | ต้องทดสอบเส้นทาง approach และ return โดยปิดหัวดูด |
| 18 Suction Pick | NOT TESTED | ต้องยืนยันว่าจับชิ้นงานได้จาก vacuum feedback จริง |
| 19 Place | NOT TESTED | ต้องยืนยันจุดวางและการปล่อยจริง |
| 20 Continuous Cycle | NOT TESTED | ต้องรันต่อเนื่องหลายรอบ ตรวจการหยิบ วาง และกลับมาค้นหาอีกครั้ง |

## หลักฐานที่ต้องบันทึกหลังสลับ

หลังผู้ปฏิบัติงานยืนยันทั้งสี่เงื่อนไข ให้หยุด `dobot-eye-center-live.service` ก่อนและตามด้วย `dobot-eye-center-camera.service` ผ่าน user systemd เพื่อหยุด process ทั้ง cgroup. เก็บ symlink ของหน่วยเดิมและลิงก์ใน `default.target.wants` กับ `dobot-eye-center-live.service.wants` ไว้ในพื้นที่สำรองก่อนปิด autostart แล้วตรวจซ้ำว่าไม่มี supervisor เรียกกลับ. เริ่มบริการใหม่เมื่อพอร์ต 8080, serial และ USB กล้องว่างทั้งหมด.

ตรวจ `systemctl --user show dobot-vision.service`, `journalctl --user -u dobot-vision.service`, `ss`, `fuser` และ ROS graph domain 41. ยืนยัน PID dashboard และ Orbbec, overlay และ fingerprint. อ่าน `/api/status`, เชื่อม `/ws/status` และตรวจ `/frame.jpg` กับ `/depth.jpg`.

ใน IDLE ให้จัดบล็อกแดงให้เต็มกากบาทแล้ว sample, ย้ายซ้าย ขวา บน ล่าง และเปรียบเทียบ contour ใน RGB กับขอบ depth. บันทึก intrinsics, resolution, encoding, depth unit, frame rate, สัดส่วน invalid depth และ timestamp skew. เทียบตัวเลข depth/XYZ กับระยะเป้าคงที่ที่วัดจริง. จากนั้น Connect เพื่ออ่าน TCP, joints, alarm และ suction โดยยังไม่อนุญาต motion.

Guided commissioning บน Dashboard แสดงผลแต่ละขั้นและดาวน์โหลดหลักฐานจากข้อมูลสดได้. โปรไฟล์ร่างเติมเฉพาะ optical frame, serial identity และ LAB ที่ sample ได้จากภาพโดยคงสถานะการตรวจรับทั้งหมดเป็น false. หน้าเว็บและบริการยังคงใช้สิทธิ์ควบคุมผ่าน loopback และไฟล์ `config/station.local.yaml` สำหรับโปรไฟล์ที่ทบทวนแล้ว.

ค่าที่อ่านอัตโนมัติเป็นหลักฐานสำหรับตั้งค่า. ท่าสังเกต จุดวาง และระยะปลอดภัยต้องจับคู่ TCP ที่อ่านได้กับตำแหน่งจริงที่ผู้ปฏิบัติงานตรวจ. Camera-to-Tool, ระยะหัวดูด, envelope, safe Z, payload, feedback วงจร interlock และผล motion stop ต้องได้รับการยืนยันจากสถานี. ห้ามอนุมานค่าเหล่านี้จากสถานะ idle เพียงจุดเดียว.
