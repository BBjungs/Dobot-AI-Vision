# Dobot and Orbbec hardware diagnostics · 4 ธ.ค. 2026

## Dobot Magician

Backend เปิด serial ด้วยสิทธิ์ของกลุ่ม plugdev ผ่านลิงก์ `/dev/serial/by-id/` ที่ชี้ไป `/dev/ttyUSB0`. USB bridge คือ Silicon Labs CP2102N (`10c4:ea60`). ใช้ 115200 8N1, ปิด software และ hardware flow control, DTR/RTS ต่ำ และเปิดพอร์ตแบบ exclusive. คำสั่งที่ใช้ตรวจเป็น read-only และบริการยังตั้ง `DOBOT_VISION_MONITOR_ONLY=1`.

GetPose ส่ง `AA AA 02 0A 00 F6` และเฟรมจริงตอบ 38 bytes โดย checksum ผ่าน. GetPose payload เป็น little-endian float32 แปดค่า โดย X/Y/Z เป็น mm และ R/Joint เป็นองศา. เฟิร์มแวร์เครื่องนี้ตอบ GetDeviceVersion ด้วย payload 14 bytes จึงอ่าน version triplet สาม byte แรกและเก็บ extension ดิบไว้ใน diagnostic. ชื่ออุปกรณ์ `AP-PTICEC`, firmware `3.7.0`, alarm bitmap เป็นศูนย์และหัวดูดรายงานปิด.

การทดสอบก่อนเพิ่มการรอเฟรมแรกได้ 138/147 เฟรมใน 30 วินาที และ timeout แบบไม่มี RX 9 ครั้ง. การทดสอบรอบแก้ไขพบคำตอบแรกหลัง retry 16 ครั้ง. จากนั้นอ่านต่อ 30.03 วินาทีได้ 150/150 เฟรม, latency เฉลี่ย 9.49 ms, timeout 0 และ packet ผิด 0. ยังไม่มีหลักฐานว่าความล่าช้าหลังเปิดพอร์ตเกิดจากซอฟต์แวร์ USB bridge หรือเฟิร์มแวร์ส่วนใด. การรอเฟรมแรกจะลองซ้ำเฉพาะเมื่อไม่มี RX ภายใต้ deadline และใช้ GetPose เท่านั้น.

Backend รุ่นล่าสุดผ่าน Test Connection จริงทุกคำสั่งที่แสดงบน Dashboard. TCP XYZ/R ประมาณ `194.64, 0.00, 160.69 mm / 0.00°` และ Joint 1–4 `0.00°, 22.73°, −14.24°, 0.00°`. `fuser` ยืนยันว่า backend เป็นเจ้าของ serial เพียง process เดียว. ค่าที่อ่านได้ยังไม่มีการรับรองเป็น observation pose.

ไดเรกทอรี driver เดิมทั้งสองตำแหน่งไม่อยู่บนโฮสต์ และ archive ที่ตรวจไม่พบ Dobot communication layer ที่นำกลับมารันได้. เทียบการเปิดพอร์ตและการส่ง GetPose กับ [ซอร์ส magician_ros2 ที่เผยแพร่](https://github.com/jkaniuka/magician_ros2/blob/6d322f4cc2d752f6bb59c67b4cdb09317a287721/dobot_driver/dobot_driver/interface.py) และ [Dobot Communication Protocol V1.1.5](https://download.dobot.cc/product-manual/dobot-magician/pdf/en/Dobot-Communication-Protocol-V1.1.5.pdf#page=15).

หลักฐาน [แพ็กเก็ตจริงและ benchmark](evidence/hardware-diagnostics-2026-12-04/serial-acquired.jsonl) และ [สถานะ backend](evidence/hardware-diagnostics-2026-12-04/backend-status.json).

## Orbbec RGB-D

Real SDK อ่านอุปกรณ์ `SV1301S_U3` firmware RD3013 ผ่าน SDK 1.10.37. SDK ยืนยันอ่าน/เขียน exposure 1–5000, gain 0–100, white balance 2800–6500, brightness −64–64, gamma 72–500, contrast 0–64, saturation 0–128 และ power-line mode 0–2. รายการตัวเลขเป็นหน่วยของ SDK. กล้องอ่านค่า exposure 157, gain 0, white balance 4600 และเปิด AE/AWB. ทดสอบเปิด AE/AWB ผ่าน ROS service ของ driver และได้รับ success รวมถึง AWB readback=1. กำหนดให้ startup เปิดโหมดอัตโนมัติทั้งคู่ และ Dashboard แสดง live control replies.

RGB ดิบจาก ROS มีความสว่างเฉลี่ย 2.59/255 ในภาพตัวอย่าง และ JPEG จาก Dashboard 2.73/255. ภาพทั้งสองมี p95 เท่ากับ 4/255 จึงพบอาการมืดก่อนถึงตัวแสดงเว็บ. การลองเปิด exposure priority ใช้ค่าที่ SDK ยืนยันว่ารองรับ แต่ไม่ได้เพิ่มความสว่าง และ paired FPS ลดจาก 15.44 เป็น 9.56 จึงคืน priority เป็น false.

ทดลอง manual exposure 314 และ gain 25 ภายในช่วงที่ SDK อ่านได้. Readback ตรงกับที่ตั้ง. Mean เพิ่มจาก 2.57 เป็น 3.90/255 และ p95 เพิ่มจาก 4 เป็น 7/255 โดยพื้นที่มืดยังเกือบ 100%. คืน exposure/gain เดิมและเปิด auto exposure กลับ ผลหลังคืนค่า mean 2.68/255 และยังรับ RGB-D ได้. ไม่บันทึกค่า manual ที่ยังใช้ตรวจเป้าจริงไม่ได้. เก็บ [รูปหลังเพิ่ม exposure/gain](evidence/hardware-diagnostics-2026-12-04/manual-trial-rgb.jpg) และ [รูปหลังคืนค่า auto](evidence/hardware-diagnostics-2026-12-04/manual-restored-auto-rgb.jpg).

| การวัดจาก ROS จริง | ค่าอัตโนมัติเดิม | ทดลอง exposure priority |
|---|---:|---:|
| RGB-D pairs | 300 | 300 |
| RGB/depth skew median · p95 · max | 14.27 · 40.24 · 43.54 ms | 23.71 · 42.47 · 44.64 ms |
| Paired FPS | 15.44 | 9.56 |
| ความสว่างเฉลี่ยของภาพ มัธยฐาน | 2.62/255 | 2.31/255 |
| Invalid depth มัธยฐาน | 44.93% | 44.97% |
| RGB/depth ที่ subscriber รับแต่ไม่ได้จับคู่ | 73 / 87 | 15 / 382 |
| ช่วงระหว่างเฟรม RGB/depth เกิน 50 ms | 121 / 113 | 314 / 182 |

กล้องรายงาน RGB `rgb8`, depth `16UC1` หน่วย mm และใช้ optical frame เดียวกันที่ 640 × 480. Intrinsics และ distortion ตรงกันทุกคู่ที่เก็บในแต่ละรอบ. จำนวน unmatched และ cadence gaps เป็นค่าที่ subscriber เห็นระหว่างการเก็บข้อมูล. ยังแยกจำนวนเฟรมที่เซนเซอร์ทิ้งออกจาก transport และการจับคู่ไม่ได้.

Teach Color ใช้ pixel จากเฟรม RGB จริงที่แช่ไว้สำหรับเลือกจุด ตัวประมวลผลใช้ BGR → LAB และช่วงค่าจากเปอร์เซ็นไทล์รอบพิกเซลที่เลือก ตามแนวทาง LAB, Gaussian blur, morphology และ contour ใน [JetArm track_and_grab](https://github.com/Hiwonder/JetArm-ROS/blob/c7edece7caf8009ecb34c27b196d9a5f394aac15/src/example/example/rgbd_function/include/track_and_grab.py). Red, Green, Blue และ Custom บันทึกเป็นโปรไฟล์ preview หลังผู้ปฏิบัติงานตรวจ contour. การบันทึกไม่เปลี่ยนสิทธิ์ Motion หรือ `lab_verified`.

หลักฐาน [ภาพและข้อมูล 300 คู่ที่ค่าเดิม](evidence/hardware-diagnostics-2026-12-04/before/) · [ผลทดลอง priority](evidence/hardware-diagnostics-2026-12-04/priority/) · [ช่วงค่าจาก SDK จริง](evidence/hardware-diagnostics-2026-12-04/camera-sdk-ranges.txt).

## Acceptance

| Test | ผล | หลักฐาน |
|---|---|---|
| 01 Dobot Serial TX | PASS | ส่ง GetPose ครบ 6 bytes ที่ 115200 8N1 |
| 02 Dobot Serial RX | PASS | ได้ GetPose 38 bytes จาก controller จริงหลังรอ link |
| 03 Valid Response Packet | PASS | checksum ผ่าน และอ่าน firmware extension 14 bytes ได้ |
| 04 Real TCP Feedback | PASS | แลกเฟรมจริงและแสดง TCP บน backend |
| 05 Real Joint Feedback | PASS | ได้มุมสี่แกนจาก GetPose เดียวกัน |
| 06 Continuous TCP Reading | PASS | 150/150 ใน 30.03 วินาทีหลัง link พร้อม |
| 07 RGB Image Brightness | FAIL | ภาพ RGB ดิบและภาพเว็บยังมืดเกินใช้งาน |
| 08 Auto Exposure | PASS | Driver ยอมรับ AE/AWB และ SDK ยืนยันค่าอัตโนมัติ |
| 09 Real Depth | PASS | Orbbec เผยแพร่ registered depth จริง 16UC1 |
| 10 RGB-D Synchronization | PASS | 300 คู่จริง และตรวจค่า median/p95/max แล้ว |
| 11 LAB Color Detection | BLOCKED | ซอฟต์แวร์ผ่าน regression แต่ภาพฮาร์ดแวร์ยังมืด |
| 12 Red Object Detection | BLOCKED | ยังไม่มีตัวอย่างบล็อกแดงที่ตรวจรับได้ในภาพจริง |
| 13 Target Lock | BLOCKED | ต้องตรวจบล็อกจริงขณะย้ายตำแหน่ง |
| 14 Valid Depth ROI | BLOCKED | ต้องตรวจ ROI บนขอบชิ้นงานจริง |
| 15 Dashboard Hardware Diagnostics | PASS | การ์ดแสดง TCP, joints, firmware, alarms, TX/RX และค่า Orbbec จริง พร้อม guard ปิด Motion |

ผลซอฟต์แวร์แยกจากหลักฐานฮาร์ดแวร์. Unit/Integration ผ่าน 10 รายการ รวม firmware response แบบขยายและ Teach Color จาก ROS สังเคราะห์. การตรวจ Red, Target Lock และ ROI ยังต้องใช้แสงเพียงพอและชิ้นงานจริงที่สถานี.
