# Vision validation and tracking preparation · 4 ธ.ค. 2026

หลักฐานฮาร์ดแวร์ด้านล่างมาจากการรันก่อนหน้า รอบแก้ไขนี้อ่าน live ROS และ Dashboard ของสถานีไม่ได้ เซสชันถูกปฏิเสธการเปิด socket สำหรับ DDS และการเชื่อมต่อ control socket และไม่มีอุปกรณ์ USB ให้เปิดจาก `/dev` จึงยังไม่มีผลตรวจกล้องหลังการปรับแสงรอบนี้ ไม่มีการส่งคำสั่งเคลื่อนที่หรือส่งคำสั่งหัวดูด

## หลักฐานที่สถานี

อ่าน Orbbec จริง 50 คู่จาก `/camera/camera` ใน ROS domain 41. RGB ส่งเป็น `rgb8` 640 × 480 และแปลงเป็น BGR ก่อนประมวลผล OpenCV. Depth ที่ลงทะเบียนเป็น `16UC1` หน่วย mm ใน optical frame เดียวกัน. CameraInfo คงที่ทั้งชุด โดย fx/fy ≈ 453.61 px, cx ≈ 326.11 px และ cy ≈ 244.07 px. RGB–depth skew มี median 10.46 ms, P95 42.18 ms และสูงสุด 42.81 ms. Depth invalid ratio มัธยฐาน 45.18% ทั้งเฟรม. ไม่มีการสร้างค่าระยะทดแทน.

ภาพ RGB รอบแรกมืดทั้งจาก ROS และ Dashboard โดย P95 = 4/255. ต่อมาภาพจริงกลับมาสว่างโดยใช้ profile เดิม. ตรวจซ้ำ 50 คู่พบ mean RGB ดิบ 115.83–116.61/255, P95 224–225/255, underexposure 10.76–10.92% และ overexposure 0.06–0.08%. ค่ากลางช่อง R/G/B ประมาณ 118/116/112. Skew รอบสว่าง median 20.69 ms, P95 26.50 ms และสูงสุด 42.88 ms. Histogram และภาพทั้งสองเส้นทางอยู่ในหลักฐาน. AE และ AWB ยังคงเปิด. ไม่ได้เปลี่ยน exposure, gain, profile หรือการตั้งค่าไดรเวอร์ในรอบนี้. การยืนยันกระดาษขาวอ้างอิงและวัตถุแดงยังค้าง.

หลักฐาน [ข้อมูลและ histogram หลังภาพสว่าง](evidence/vision-validation-2026-12-04/lit/rgbd-summary.json) · [ภาพ ROS](evidence/vision-validation-2026-12-04/lit/rgb-ros.jpg) · [ภาพ Dashboard](evidence/vision-validation-2026-12-04/lit/rgb-dashboard.jpg).

เมื่อคำนวณจากไฟล์ JPEG ที่เก็บไว้ ภาพ ROS กับ Dashboard ก่อนปรับแสงมี luma mean 2.63 และ 2.58/255 หลังภาพสว่างตัวเลขเป็น 116.58 และ 116.54/255 ตามลำดับ ทั้งสองภาพหลังสว่างมี P95 224/255 และ underexposure 10.66% กับ 10.30% ภาพ Dashboard มีเส้น overlay และไฟล์เดิมไม่มีหลักฐานว่าเป็น timestamp เดียวกัน Snapshot สุดท้ายอ่าน exposure 157 และ gain 0 ในหน่วย driver, white balance 4600 และ AWB readback 1 ช่องภาพต้นทางเป็น `rgb8` และ CvBridge ส่ง `bgr8` ให้ OpenCV ยังไม่ได้ตรวจสิ่งบังเลนส์ด้วยตาในรอบนี้ [สถานะค่าสุดท้ายจากกล้อง](evidence/vision-validation-2026-12-04/final-status.json)

## การติดตามใน IDLE

อ้างอิง [JetArm Track and Grab](https://github.com/Hiwonder/JetArm-ROS/blob/c7edece7caf8009ecb34c27b196d9a5f394aac15/src/example/example/rgbd_function/include/track_and_grab.py) จาก clone ใน `dependencies/JetArm-reference` เนื่องจากโฟลเดอร์อ้างอิงเดิมมีเฉพาะ log. กระบวนการในโปรเจกต์นี้แปลง BGR เป็น LAB, ทำ Gaussian blur และ morphological opening, เลือก contour แรกตามตำแหน่ง แล้วจับคู่ centroid ที่ใกล้เป้าเดิมในเฟรมถัดไป. Teach Color อ่านสีจากพิกเซลในเฟรมจริงที่ผู้ใช้เลือกและบันทึกโปรไฟล์ preview ให้เลือกใช้ครั้งต่อไป. ตรวจ depth ROI ภายใน contour โดยแสดง valid fraction, median และช่วง P90–P10 ใน API และไฟล์ Live Observations. Camera XYZ ใช้ intrinsics และ distortion ที่อ่านจาก CameraInfo. Robot Base XYZ ระบุว่า unverified จนกว่าจะตรวจรับ transform.

หน้าเว็บแสดง Target ID ระหว่างล็อกเป้า, error X/Y, สถานะนิ่งและหาย, PID output และ proposed Cartesian correction. PID ใน IDLE แยก state จากตัวควบคุมแขน. เมื่อยังไม่มี Jacobian ที่ผ่านการตรวจจะแสดงเฉพาะ normalized P ในพิกัดภาพและไม่มีข้อเสนอ mm. เมื่อ Jacobian ผ่านการตรวจแล้ว ยังต้องมี TCP ล่าสุดและข้อเสนอผ่านการตรวจ workspace/joint ก่อนจะแสดงค่า XYZ. เมื่อเป้าหายหรือ depth ใช้ไม่ได้จะระงับข้อเสนอ. ตัวแสดงข้อเสนอนี้ไม่มีทางส่งคำสั่ง serial.

เมื่อ RGB ยังสดแต่ depth ใช้ไม่ได้ ระบบยังแสดง pixel error และ PID preview และเว้น Cartesian correction กับ Camera XYZ เมื่อเป้าหาย ระบบระงับทั้งสอง output และคงสถานะ Lost จนกว่าจะจับเป้าใหม่หรือรีเซ็ตการติดตาม การเคลื่อนที่ที่อนุญาตในอนาคตใช้เส้นทางควบคุมเดิมที่มีการตรวจ target และ depth ระหว่างแก้ตำแหน่ง รวมถึงตรวจ interlock และเวลาเฟรม กล้องที่รายงานคำเตือนคุณภาพภาพจะทำให้การตรวจระหว่าง motion เข้าสู่เส้นทางหยุดเดิม

ทดสอบ Teach Color กับวัตถุทรงกลมสีเหลืองเขียวจริงและบันทึกโปรไฟล์ `Custom` ที่ LAB `[198, 86, 145]–[249, 111, 177]`. ที่พิกเซล (294, 256) วัด Camera XYZ ≈ (−13.24, 5.12, 188.00) mm และ normalized P ≈ (−0.081, 0.068). ที่ (317, 239) วัด Camera XYZ ≈ (−3.71, −1.97, 188.00) mm, normalized P = (0, 0), ROI 13 × 13 ใช้ได้ 100% และช่วง P90–P10 1 mm. ใน trace 218 ตัวอย่าง เป้าที่กลางภาพยังล็อกด้วย ID เดิมและสถานะนิ่งตลอด. Snapshot ที่สองตำแหน่งมีคนละ ID. Trace จึงยังไม่ยืนยันการคง ID ขณะย้ายซ้าย–ขวาหรือการถอนเป้าในโลกจริง. ไม่มีระยะอ้างอิงจากไม้บรรทัดสำหรับตรวจความคลาดเคลื่อนสัมบูรณ์.

หลักฐาน [Teach Color จากภาพจริง](evidence/vision-validation-2026-12-04/teach-status.json) · [ROI และ Camera XYZ เมื่ออยู่กลางภาพ](evidence/vision-validation-2026-12-04/saved-color-status.json) · [trace ล็อกเป้า](evidence/vision-validation-2026-12-04/real-target-trace.jsonl).

Unit tests รอบนี้ผ่าน 11 รายการ รวม RGB-only preview, ID เดิมที่กลางภาพและหลังเป้าขยับ, Lost และระงับ output ใน IDLE ทดสอบ Teach Color เพิ่มจากภาพ JPEG จริงที่บันทึกไว้ ได้ contour ครอบจุดที่เลือกและบันทึกแล้วเรียกโปรไฟล์กลับมาใช้ได้จากไฟล์ชั่วคราว ทดสอบ commissioning draft จาก snapshot จริงที่บันทึกไว้และตรวจว่าแสดง TCP ปัจจุบันโดยปล่อย observation pose ว่าง การทดสอบ ROS/HTTP รอบเดิมผ่านด้วย RGB-D สังเคราะห์ รอบนี้เริ่มการทดสอบ ROS/HTTP ไม่ได้เพราะ sandbox ปฏิเสธการเปิด TCP socket

Dashboard แสดงรายการ blocker ของทั้งสองโหมดพร้อมสถานะ Motion, รูปแบบ/ลำดับช่องภาพ, ค่ากล้องและช่วง depth P90–P10 ไฟล์ Live Observations รวมสถานะนี้พร้อม histogram และ timestamp ส่วน commissioning draft เติม intrinsics, resolution, depth scale, firmware, TCP, joints, การเชื่อมต่อ และ RGB-D synchronization จากข้อมูลที่อ่านได้ หัวตอบกลับ `X-Frame-Stamp` ของ `/frame.jpg` และ `/depth.jpg` ใช้จับคู่ภาพ Dashboard กับ timestamp ของ RGB ต้นทางในการตรวจครั้งถัดไป

## ก่อนเริ่ม Continuous Tracking จริง

1. ใน IDLE และ Motion Disabled ตรวจว่าเลนส์ไม่มีสิ่งบัง จัดไฟและวางกระดาษขาวกับบล็อกแดง เก็บภาพ ROS และ Dashboard พร้อม timestamp, histogram, exposure, gain และ AWB สอนสีจากด้านในบล็อกแล้วบันทึกและเลือกโปรไฟล์เดิมอีกครั้ง เลื่อนเฉพาะบล็อกจากซ้ายผ่านกลางไปขวา เก็บ ID, pixel error, stability และ PID ให้ครอบคลุมช่วงที่อยู่กลางแล้วขยับซ้ำ ถอนบล็อกออกแล้วตรวจ Lost และ output ที่ถูกระงับ เก็บ ROI, Camera XYZ และระยะอ้างอิงที่วัดได้ในหลายตำแหน่ง
2. ยืนยันแนวกล้องและ signed image Jacobian สำหรับพื้นที่ติดตาม ท่า observation ที่ได้รับการอนุมัติจริง workspace/joint limits, ความเร็วและระยะสูงสุดต่อคำสั่ง, น้ำหนักหัวจับ, physical interlock และ stop behavior. คง TCP ที่อ่านได้เป็นเพียงสถานะปัจจุบันจนกว่าจะตรวจรับท่า.
3. ให้ผู้ปฏิบัติงานอนุมัติการเคลื่อนที่แยกต่างหาก. ในการทดสอบที่ได้รับอนุญาต ให้ตรวจการหยุดก่อน แล้วทดสอบการแก้ระยะที่เล็กที่สุดซึ่งผ่านการวัดในแกนเดียวและยืนยันเครื่องหมายการตอบสนอง. จากนั้นทดสอบแกนที่สอง, การคงล็อกที่กลางภาพ, การตามเมื่อเป้าขยับอีกครั้ง และการหยุดเมื่อเป้าหาย.
4. สำหรับ 3D Track and Grab ให้ตรวจเพิ่ม Camera-to-Tool, suction cup offset, พิกัด/ช่วงผิวหยิบ, safe Z และแนวทางยก, จุดวาง, น้ำหนักชิ้นงาน และการทดสอบ approach ก่อนเปิดหัวดูด. ข้อกำหนดเหล่านี้แยกจาก Color Tracking ที่ใช้ image feedback และ Jacobian ที่ตรวจรับแล้ว.

## Acceptance

| Test | ผลจากสถานี | หลักฐาน |
|---|---|---|
| 01 RGB Image Quality | PASS | ภาพ ROS และ Dashboard ใช้งานได้หลังภาพสว่าง. P95 ของ ROS 224–225/255 |
| 02 Real Red Object Detection | BLOCKED | เป้าที่ใช้จริงเป็นสีเหลืองเขียว. ยังไม่มีหลักฐานจากบล็อกแดง |
| 03 Teach Color | PASS | เลือกพิกเซลจากภาพจริงและบันทึก LAB เป็น Custom |
| 04 Automatic Target Lock | PASS | ล็อกเป้าจริงอัตโนมัติหลัง Teach และคง ID เดิม 218 ตัวอย่างเมื่อเป้านิ่ง |
| 05 Target Tracking Without Motion | BLOCKED | เคยเห็น error และ PID preview จากสองตำแหน่งจริงใน IDLE แต่ snapshot มี ID ต่างกัน จึงยังต้องทดสอบการคง ID ตลอดการย้าย |
| 06 Target Stability | PASS | trace กลางภาพ 218 ตัวอย่างมีสถานะ stable |
| 07 Target Lost Detection | BLOCKED | Integration ผ่านเมื่อถอนเป้าสังเคราะห์. ยังไม่ได้ถอนเป้าจริง |
| 08 Valid Depth ROI | PASS | ROI ของเป้าจริงใช้ได้ 100%, median 188 mm, ช่วง P90–P10 สูงสุด 1 mm ในสอง snapshot |
| 09 3D Camera Coordinates | PASS | คำนวณ Camera XYZ จากข้อมูลจริงสองตำแหน่ง. Robot Base XYZ และความคลาดเคลื่อนสัมบูรณ์ยังไม่ได้รับการยืนยัน |
| 10 PID Output | PASS | normalized P เปลี่ยนตาม error ของเป้าจริงและเป็นศูนย์ที่กลางภาพ. ข้อเสนอ mm ยังรอ Jacobian ที่ผ่านการตรวจ |
| 11 Tracking Controller Readiness | BLOCKED | ตรวจซอฟต์แวร์แล้ว. ยังปิด Motion และยังขาด Jacobian/การตรวจรับความปลอดภัย |
| 12 Station Configuration Readiness | BLOCKED | อ่าน intrinsics, resolution, depth scale, firmware, TCP และ joints ได้. ยังไม่มีโปรไฟล์ที่ตรวจรับ |

ไม่ได้ทดสอบการเคลื่อนที่จริงหรือรันชุด serial 150 ครั้งซ้ำ. ผลสถานะสุดท้ายอยู่ใน [Dashboard API snapshot](evidence/vision-validation-2026-12-04/final-status.json).

## Continuous Tracking · ผลตรวจรอบล่าสุด

โฟลเดอร์อ้างอิง `/home/jetson/jetson_nano_ros2` มี log จึงใช้อิมพลีเมนเทชัน Color Tracker และ Track and Grab จาก clone ที่เก็บไว้ใน workspace พฤติกรรมเป้ากลางภาพใช้ deadband ร่วมกับการรีเซ็ต PID โดยยังตรวจเฟรมต่อเนื่อง เมื่อเป้าขยับออกจาก deadband ระบบคำนวณใหม่จาก TCP และเฟรมหลังคำสั่งก่อนหน้าจบ เมื่อสูญเสีย ID เดิมให้หยุดและรายงานผลอ่าน TCP/joints หลังหยุด กดเริ่มใหม่เมื่อสถานีพร้อมและได้รับอนุญาต

การตรวจ preflight ยืนยันว่า unit ที่ติดตั้งตรงกับ `deploy/dobot-vision.service` และตั้ง `DOBOT_VISION_MONITOR_ONLY=1` คำสั่ง systemd ฝั่ง user bus และ DDS ถูกปฏิเสธจากเซสชันนี้ และเข้าถึง TCP 8080 กับอุปกรณ์ USB ไม่ได้ จึงยังไม่ได้สลับบริการ ผลรุ่นที่รันจริงและผลฮาร์ดแวร์หลังอัปเดตยังค้าง

เมื่อได้รับอนุมัติให้สลับบริการจาก Jetson ให้ตรวจว่าแขนหยุดนิ่ง บริการอยู่ใน IDLE และหน่วยเดิมไม่ครองพอร์ต ใช้คำสั่งข้างล่างเพื่อเริ่มใน monitor-only และเทียบ hash ของ Runtime กับซอร์สใน workspace ตัวแอปถูกเรียกด้วย `python3 -m dobot_vision` จาก workspace ส่วน camera overlay ใช้กับไดรเวอร์กล้อง

```bash
cd /home/jetson/dobot_vision_ws
source /opt/ros/jazzy/setup.bash
systemctl --user show dobot-vision.service -p Environment -p ExecStart
systemctl --user restart dobot-vision.service
expected=$(/usr/bin/python3 -c 'from dobot_vision.__main__ import source_version; print(source_version())')
curl -fsS http://127.0.0.1:8080/api/status |
  /usr/bin/python3 -c 'import json,sys; s=json.load(sys.stdin); assert s["source_sha256"]==sys.argv[1] and s["phase"]=="IDLE" and s["monitor_only"] and not s["motion_active"]; print(s["source_sha256"], "IDLE, Motion Disabled")' "$expected"
```

ช่วงวัดเป้าใช้โปรไฟล์ `Custom` ของวัตถุสีเหลืองเขียวที่บันทึกไว้ เลื่อนซ้าย กลาง ขวา แล้วถอนออกใน monitor-only เก็บภาพ, Target ID, error, stability, PID, depth ROI และ Camera XYZ จาก Dashboard เมื่อผ่านการตรวจ workspace, observation pose, ขอบเขตและระยะ probe, motion limits, physical interlock และการหยุดจริงแล้ว ผู้ปฏิบัติงานจึงอนุมัติเปิดสิทธิ์ทดสอบ motion ของบริการและอนุมัติ Auto Jacobian แยก ใช้เป้าที่นิ่งที่ระนาบทำงานจริง วัดทั้งสอง Signed XY รอบ แล้วทดสอบติดตามทีละแกนภาพก่อนทดสอบสองแกนภายในขอบเขตที่วัด เก็บ `journalctl --user -u dobot-vision.service` กับ Live Observations เพื่อเทียบ proposed TCP, actual TCP, pixel error และผล stop

| TEST | ผลฮาร์ดแวร์ | หลักฐานหรือเงื่อนไขที่ยังขาด |
|---|---|---|
| 01 Latest Source Deployed | BLOCKED | systemd/DDS ใช้งานไม่ได้จากเซสชันนี้ ยังไม่มี runtime hash หลัง restart |
| 02 Real Target Detection | PASS | หลักฐานรอบก่อนตรวจพบวัตถุสีเหลืองเขียวด้วย LAB ที่สอน |
| 03 Teach Color | PASS | โปรไฟล์ `Custom` ถูกบันทึกจากภาพจริงและใช้ตรวจซ้ำ |
| 04 Target ID Continuity | BLOCKED | trace ยืนยัน ID เดิมขณะนิ่ง 218 ตัวอย่าง ยังขาดการย้ายต่อเนื่อง |
| 05 Real Target Lost | BLOCKED | ยังขาดการถอนวัตถุจริงขณะบันทึก |
| 06 PID Preview | PASS | หลักฐานจริงรอบก่อนแสดงค่าเมื่ออยู่นอกกลางและศูนย์ใน deadband |
| 07 Station Safety Validation | BLOCKED | ต้องตรวจรับ workspace, pose, motion limits และ physical interlock ที่สถานี |
| 08 Verified Stop Behavior | NOT TESTED | ยังไม่มีผล stop และ TCP/joint หลังหยุดจากการทดสอบรอบนี้ |
| 09 Signed Image Jacobian | NOT TESTED | ยังไม่มีตัวอย่าง TCP/pixel จากการขยับจริง |
| 10 Single-Axis Tracking | NOT TESTED | รอผลตรวจรับความปลอดภัย, Jacobian และอนุมัติทดสอบ |
| 11 Two-Axis Tracking | NOT TESTED | รอผ่านการทดสอบทีละแกนภาพ |
| 12 Centered Tracking | NOT TESTED | ยังไม่ยืนยันการคงล็อกขณะเปิด Motion และอยู่กลางภาพ |
| 13 Continuous Target Following | NOT TESTED | ยังไม่มีภาพและ TCP trace จากการขยับแขน |
| 14 Target Lost Motion Stop | NOT TESTED | ยังไม่มี stop/TCP log จากการถอนเป้าระหว่างแขนเคลื่อน |
| 15 Tracking Repeatability | NOT TESTED | ยังไม่มีรอบทดสอบแขนจริงให้เปรียบเทียบ |

Unit tests ใช้ข้อมูลทดสอบเพื่อตรวจ signed matrix, การตอบสนองซ้ำ, ขอบเขต XY, การแยก RGB ออกจากเงื่อนไข grasp และการค้าง FAULT หาก TCP ยังขยับหลัง stop ack ผลนี้ใช้ตรวจซอฟต์แวร์เท่านั้น
