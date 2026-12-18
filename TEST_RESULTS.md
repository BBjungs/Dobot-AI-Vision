# ผลทดสอบ Dobot AI Vision บน Jetson วันที่ 18 ธันวาคม 2026

**ผลล่าสุด [Phase 2 วันที่ 18 ธันวาคม 2026](PHASE2_REPORT.md)** ผ่าน 141/141 ทดสอบ GetPose ดิบ 236/236 แพ็กเก็ต ภาพใหม่มี XYZ 1,099/1,103 เฟรม Calibration 1/3 และ Motion BLOCKED

---

## บันทึกก่อน Phase 2

**pytest ผ่าน 130 จาก 130 ใน 48.90 วินาที** ชุดทดสอบจำลองการเคลื่อนที่และข้อผิดพลาดในโปรเซสทดสอบเท่านั้น การปฏิเสธคำสั่งเมื่อไม่พร้อมถือว่าผ่านการทดสอบพฤติกรรมป้องกัน สถานียังอยู่ใน Commissioning

| ชุด | ทั้งหมด | PASS | FAIL | SKIPPED | BLOCKED |
|---|---:|---:|---:|---:|---:|
| ก่อนแก้ไขบน Host | 110 | 110 | 0 | 0 | 0 |
| หลังแก้ไขบน Host | 130 | 130 | 0 | 0 | 0 |

ผลสุดท้ายจาก JUnit XML แบ่งเป็น pipeline 24, automatic station 19, self calibration 19, native monitoring 18, Dashboard access 16, interlock 12, ROS integration 2 และ readiness 20 รายการ การตรวจ Dashboard ด้วย JavaScriptCore แยกจาก pytest เช่นเดียวกับการวัดฮาร์ดแวร์ 3 ช่วง ไม่รวมเป็นจำนวนเคสเพิ่ม

## วิเคราะห์ปัญหาและการแก้ไข

| หมวดและการทดสอบ | ก่อน | สาเหตุและสิ่งที่ทำ | หลังและหลักฐาน |
|---|---|---|---|
| A ข้อมูลข้อต่อ | ข้อมูลจำนวนแกนผิดหรือ NaN อาจหลุดการเปรียบเทียบ | ตรวจขนาดและค่าจำกัดก่อนตรวจมุมและรายงานสุขภาพ | PASS ทดสอบ 3 รูปแบบ |
| A ค่าค้าง | ยังแสดงผลภาพเดิมระหว่างเปลี่ยนสี หรือเมื่อ feedback แขนเก่า | ซ่อน snapshot ระหว่าง reset และซ่อนจำนวนตัวอย่างกับ TCP offset เก่า ตรวจอายุเป้าหมายระหว่าง tracking | PASS test_readiness และ smoke |
| A การระบุ Jacobian | รูปร่างข้อมูลโพรบไม่ครบทำให้ index ผิด | ตรวจเมทริกซ์ XYZ 8×3 และ pixel 8×2 ก่อนคำนวณ | PASS ทั้งข้อมูลปกติและผิดรูป |
| A การวัด Serial | elapsed_ms เดิมวัดเพียงคำสั่งสุดท้าย | เก็บลำดับและเวลาต่อรอบ พร้อมสถิติเฟรมที่ถูกคัดทิ้ง | PASS ตรวจเฟรม checksum เสียก่อนเฟรมถูก และทดสอบ watchdog |
| B การตั้งค่า | สองเคส ROS เดิมเปิด socket ใน Sandbox ไม่ได้ | รันบน Host แยกโดเมนทดสอบ 147 จากสถานี 41 | PASS ทั้ง LAN และ HTTPS |
| C คาลิเบรตจริง | 1/3 | แสดงจำนวนท่าขาด เงื่อนไขมุม สาเหตุ และสถานะโมเดล | PENDING ขาดอีกอย่างน้อย 2 ท่า |
| D ตรวจ feedback ซ้ำ | สถานะเดียวอ่านเงื่อนไขซ้ำตามโหมด | ใช้ผลร่วมเฉพาะในคำขอสถานะเดียว แยกกรณีต้องวัด vacuum ออกจากกรณี tracking | PASS ตรวจซ้ำทุกครั้งที่ขอเริ่มจริง ไม่มี cache ข้ามคำขอ |
| E แบบจำลอง | ไม่มี RoboDK | แยก dry_run ใช้ NumPy กับ IK เดิม ปิดการนำเข้า serial, Magician, Cycle และ RoboDK ใน regression | PASS คณิตศาสตร์ ตรวจชน mesh จริงยัง BLOCKED |
| F วงจรตัดไฟ | NOT READY | เก็บรายงานผู้ใช้แยกจาก feedback, ยืนยันว่าคำสั่งถูกปฏิเสธในชุดทดสอบ | PASS การปฏิเสธ, BLOCKED สำหรับการขยับจริง |
| G การสื่อสาร | ไม่เห็นเวลาทั้งรอบและเฟรมตก | แยกช่วงเริ่มต้นกับช่วงระบบนิ่ง | PASS ช่วงนิ่ง, PENDING การเริ่มเชื่อมต่อและความต่อเนื่อง 3D |

ในระหว่างพัฒนา smoke จับอักขระ NUL ใน source ที่แก้ไข จึงแก้ escape ก่อนโหลดบริการ ส่วน regression ใหม่ 3 เคสขาด camera.error ใน fixture จึงเติมสถานะกล้องในชุดทดสอบ ไม่มีการลบเคส ข้ามเคส หรือลด assertion เดิม

## การป้องกันที่ทดสอบแยกจากฮาร์ดแวร์

| กลุ่ม | หลักฐาน | ผล |
|---|---|---|
| Alarm, USB, timeout, feedback เก่า, checksum ผิด | test_native_monitoring, test_readiness, test_pipeline | PASS |
| ขอบเขต, ระยะก้าว, มุม, ความเร็ว, ความเร่ง, queue ค้าง | test_workspace_and_segments, test_invalid_motion_limits, test_motion_deadline_with_stuck_virtual_queue | PASS ตรวจข้อจำกัดซอฟต์แวร์เท่านั้น |
| การหลุดเป้าหมาย ภาพเก่า กล้องหมดเวลา และตำแหน่งเปลี่ยนระหว่างตรวจเส้นทาง | test_old_target_denied_even_when_camera_stream_continues, test_camera_timeout_denies_idle_transition, test_unexpected_motion_during_validation | PASS กรณีทดสอบจำลอง ไม่ยืนยันการตรวจจับการเคลื่อนที่ทุกแบบ |
| Software Stop, cancel, stop ไม่ยืนยัน, แรงดูดหายระหว่างยก | test_self_calibration, test_native_monitoring, test_pipeline | PASS เฉพาะการจำลอง |
| Dashboard | smoke.log และ panel.json ใช้ข้อมูลจริงที่บันทึกไว้ | PASS การประมวลผล 15 แถว ตรวจ SHA ที่เสิร์ฟจริง ไม่ได้ตรวจหน้าตาด้วยเบราว์เซอร์ทุกขนาด |

## การวัดแบบอ่านอย่างเดียว

หน่วยเวลาเป็นมิลลิวินาที เก็บ GET /api/status ทุกประมาณ 250 ms ผ่าน loopback เฉพาะขณะ IDLE ลำดับรอบใน serial_diagnostics.poll แยกการอ่านซ้ำจาก HTTP หลายคำขอที่เห็นข้อมูลรอบเดียวกัน เวลารอบวัดการอ่าน status ของ backend ซึ่งรวม GetPose, Alarm และ Suction ไม่ได้วัดเฉพาะ GetPose

| เวลาไทย | เวลาเก็บ (s) | HTTP สำเร็จ | เฉลี่ย / P95 HTTP | รอบอ่านแขน | เฉลี่ย / P95 รอบ | Timeout เพิ่มช่วงวัด |
|---|---:|---:|---|---:|---|---|
| 21:35 ก่อน | 60.002 | 240/240 | 15.956 / 25.761 | ไม่มีเลขรอบ | ไม่ทราบ | HTTP 0, Serial ไม่ทราบ |
| 21:42 หลัง | 60.003 | 240/240 | 17.533 / 26.358 | 118/118 | 32.778 / 47.296 | 0 |
| 21:44 ซ้ำ | 60.001 | 240/240 | 17.869 / 26.984 | 118/118 | 33.657 / 48.279 | 0 |

สองช่วงหลังมีรอบที่สังเกตได้ 46–163 และ 267–384 ครบตามลำดับ เฉลี่ยรวม 33.217 ms, P95 48.086 ms มีข้อความถูกต้องเพิ่ม 351 ข้อความระหว่างตัวนับแรกและสุดท้ายของแต่ละช่วง ไม่พบ checksum เสีย, timeout หรือข้อความผิดลำดับเพิ่ม ตัวอย่างแรกอาจสะท้อนรอบที่เพิ่งจบก่อนเริ่มวัด จำนวน timeout สะสม 16 ครั้งและเฟรมไม่ตรงคำขอ 7 ครั้งมีอยู่ก่อนเริ่มทั้งสองช่วง

## Dry Run

ผลจาก endpoint จำลองและโมดูลแยกอยู่ใน simulation.json แบบฝึกหยิบ ยก เคลื่อน วาง ยก กลับจุดเริ่ม มีจุดตัวอย่าง 69 จุด ระยะก้าวสูงสุด 1.923 มม. ความคลาดเคลื่อนทางคณิตศาสตร์ FK/IK สูงสุด 7.11×10⁻¹⁴ มม. ตรวจจุดปลายเทียบระนาบสมมติได้ช่องว่างต่ำสุด 25 มม. Jacobian จำลองแนวทแยง −3 และ 2 px/mm, PID เหลือความคลาดเคลื่อน 0.0232 px หลัง 10 รอบ เป็นเส้นทางเรขาคณิต ไม่วัดไดนามิกจริง ไม่ครอบคลุมการชนของทุกลิงก์

## ทำซ้ำ

จาก workspace ที่ใช้ ROS 2 Jazzy บน Jetson ใช้คำสั่งต่อไปนี้กับบริการเดิมที่อยู่ IDLE

```bash
source /opt/ros/jazzy/setup.bash
/usr/bin/python3 check_dobot_station.py
/usr/bin/python3 -m pytest -q tests
/usr/bin/python3 tests/dashboard_smoke.py
/usr/bin/python3 -m dobot_vision.dry_run
/usr/bin/python3 audit_readback.py "log/readback-$(date +%s).jsonl"
```

หลักฐานใน `backups/readiness-iSnzFKdx/` ประกอบด้วย baseline-tests.log, final.xml, final.log, smoke.log, panel.json, before/after/repeat.json และไฟล์ .jsonl แต่ละช่วง, analysis.log, summary.log, simulation.json และ end.log บันทึกนี้แยกจากการอนุมัติ Motion
