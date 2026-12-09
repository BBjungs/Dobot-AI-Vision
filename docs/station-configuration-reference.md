# Dobot Magician AI Vision — ที่มาและการตรวจรับ

เมื่อเริ่มบริการ ระบบโหลดโปรไฟล์ประจำสถานี อ่านสถานะ Dobot ผ่าน serial แบบอ่านอย่างเดียว และรับภาพกับ CameraInfo จาก Orbbec ปุ่ม **ตั้งค่าสถานีอัตโนมัติ** อ่านอุปกรณ์อีกครั้ง ตรวจกรอบพิกัด และบันทึกร่างที่ `config/station.commissioning.local.yaml` ผลที่ผ่านการเทียบโมเดลบันทึกได้อัตโนมัติระหว่างเปิดหน้าตั้งค่า ผู้ปฏิบัติงานตรวจท่าสังเกตการณ์และค่าที่ยังขาดในขั้นที่สอง จากนั้นใช้ Guided Auto Jacobian เมื่อได้รับสิทธิ์ Operation Mode การอนุมัติโปรไฟล์ใช้คอนโซล Jetson

## หลักฐานรายพารามิเตอร์

รายการค่าจริงพร้อมหน่วยและหน้าที่อ้างอิงอยู่ใน [manufacturer preset](../config/presets/dobot_magician_v2.yaml) และ [station preset](../config/presets/dobot_station_open.yaml) ผลลัพธ์หลังรวมร่างและอ่านอุปกรณ์อยู่ใน `GET /api/commissioning-reference` ที่ `inventory.fields` และใน `parameter_metadata` ของร่างที่บันทึก

| กลุ่ม | แหล่งข้อมูล | สถานะการตรวจสอบ |
|---|---|---|
| ผู้ผลิต รุ่น จำนวนแกน มวล ฐาน ระยะเอื้อม payload repeatability ไฟฟ้า อุณหภูมิ หัวดูด ช่วงและความเร็วข้อต่อ | D240730 หน้า 2 Product Specifications ตามข้อมูลที่ผู้ใช้ถอดจาก be96e575-cdb6-4a4f-b5a7-b62ed6dafe8f.pdf | เทียบค่าหลักกับ [Dobot Specifications](https://www.dobot-robots.com/products/education/magician.html) แล้ว ยังไม่มีไฟล์ PDF ต้นฉบับสำหรับตรวจหน้าและ checksum |
| ลิงก์ 135/147 mm และช่วงภาพ 180° | D240730 หน้า 2 Workspace Diagram ตามโจทย์ ดูภาพประกอบใน [แค็ตตาล็อก Dobot หน้า 22](https://a.storyblok.com/f/320061/x/a61dfd93d7/educational-robot-product-brochure.pdf#page=22) | มุมในภาพใช้แสดงพื้นที่ทำงาน |
| ช่วงข้อต่อสำหรับร่าง | V2.3.1 ตาราง 2.2 หน้าเอกสาร 9–10 | J1 ±90°, J2 0…85°, J3 −10…90°, J4 ±90° ใช้ช่วงซ้อนทับกับค่าที่แคบกว่าในสถานี และตรวจช่วง J2−J3 แยก [คู่มือ](https://download.dobot.cc/DobotStudio-pro/20230816/Dobot%20Magician%20V2%20User%20Guide%20%28DobotLab-based%29%20V2.3.1.pdf#page=14) |
| หัวไหล่ 138 mm และปลายยึด M4, 20 × 41 mm | V2.3.1 รูป 2.9–2.10, PDF หน้า 15–16 รูป 3.4/3.5 และ 3.9/3.10 เป็นเลขในคู่มือรุ่นก่อน | มิติอ้างอิง การติดตั้งต้องตรวจกรอบ GetPose และรุ่นจริง [คู่มือรุ่นก่อน](https://download.dobot.cc/product-manual/dobot-magician/pdf/V1.7.0/en/Dobot-Magician-User-Guide-V1.7.0.pdf#page=31) · [ภาพประกอบที่ผู้ใช้ให้](https://www.chegg.com/homework-help/questions-and-answers/describe-specify-robot-o-define-robot-type-o-outline-payload-operational-workspace-reach-a-q94736210) |
| สถานี โต๊ะ กล้อง เครื่องมือ น้ำหนักชิ้นงาน เครือข่ายและ Jetson | ข้อมูลผู้ใช้ใน station preset | USER_PROVIDED กล้องรวมขายึด 2 g และชิ้นงาน 2 g รวมส่วนที่ทราบ 4 g ต้องชั่งชุดกล้อง หัวดูด และอุปกรณ์ประกอบก่อนอนุมัติ |
| TCP, joints, firmware, alarms, TCP bias | GetPose, GetDeviceVersion, GetAlarmsState, GetEndEffectorParams ใน magician.py | ใช้ข้อมูลสดจาก serial reader เท่านั้น ค่า zBias เป็นส่วนของ TCP offset |
| กล้องและ depth | Orbbec GetDeviceInfo, registered Images, CameraInfo ตัวขับ OrbbecSDK_ROS2 commit 0ea4ab68f5b8ddf22998b7c45d251dc58ea2779e, ob_camera_node.cpp | ตัวขับแปลง depth ด้วย getValueScale ก่อน publish ค่า mm/unit ที่หน้าเว็บเป็นหน่วยภาพ ROS ชื่อ SDK SV1301S_U3 ตรงตาราง 10, ขนาดตัวกล้อง 65.3 × 22.5 × 12.3 mm ดู [รูป 8A, PDF หน้า 17](https://www.sodavision.com/wp-content/uploads/2023/12/2023.07-astra-stereo-s-u3-datasheet-_v2.0_en.pdf#page=17) |
| Geometry, FK, IK, ขอบเขต และ collision | Dobot-Magician.robot ใน config/ หรือรากโปรเจกต์, robot_model.py | ยังไม่มีไฟล์จริงและ RoboDK ในสภาพแวดล้อมที่ทดสอบ โปรแกรมแสดงสถานะไฟล์และตรวจ SHA ของโมเดลที่ใช้ |
| Slow tracking, Jacobian, approach และ lift | MOVL ใน magician.py และ cycle.py, packet 81 และ 83 | ฐาน 10 mm/s, 20 mm/s² และ ratio ร่าง 10% ให้คำขอ 1 mm/s และ 2 mm/s² ค่าความเร็วข้อต่อ 10°/s และความเร่ง 20°/s² เป็นข้อมูลร่างสำหรับทบทวน ตัวขับ MOVL ใช้พารามิเตอร์ Cartesian คำสั่ง JUMP 20/150 mm เก็บเฉพาะตัวอย่าง [โปรโตคอล §1.10](https://download.dobot.cc/product-manual/dobot-magician/pdf/en/Dobot-Communication-Protocol-V1.1.5.pdf#page=33) |
| Vision | พารามิเตอร์ร่างใน preset ทั้งสอง และ vision.py | 640×480 เป็นความละเอียดที่ต้องการ ใช้ความละเอียดจริงจากกล้อง Deadband 2% ต่อแกน, กลาง 5 เฟรม, นิ่ง 2 s, ROI 10×10, median, valid fraction 0.8, skew สูงสุด 50 ms, ปฏิเสธ grasp เมื่อ depth ใช้ไม่ได้, retry 0 |

## โมเดลและการวัด

เทียบแนวแกนและความยาวกับ [magician_ros2 FK ที่ 6d322f4cc2d752f6bb59c67b4cdb09317a287721](https://github.com/jkaniuka/magician_ros2/blob/6d322f4cc2d752f6bb59c67b4cdb09317a287721/dobot_kinematics/dobot_kinematics/dobot_forward_kin.py) ตรวจสมมติฐาน offset ของ [pydobotlab ที่ 4b09b2306736491cd6a7471dda33a40fab4c519a](https://github.com/taleylon/pydobotlab/blob/4b09b2306736491cd6a7471dda33a40fab4c519a/pydobotlab/simulator.py) และพฤติกรรมรอเป้านิ่ง/ROI ของ [JetArm ที่ c7edece7caf8009ecb34c27b196d9a5f394aac15](https://github.com/Hiwonder/JetArm-ROS/blob/c7edece7caf8009ecb34c27b196d9a5f394aac15/src/example/example/rgbd_function/include/track_and_grab.py)

การเทียบกรอบต้องมีท่านิ่งอย่างน้อยสามท่าโดย J2 และ J3 เปลี่ยนอิสระ ใช้ FK/IK, joint feedback และ TCP bias ตรงกัน จึงคำนวณ Z โต๊ะจากระดับหัวไหล่และมิติฐาน ค่า −138 mm อยู่ในช่อง candidate จนตรวจสำเร็จ จุด workspace เป็นจุดตัวอย่างในโมเดล ขอบ min/max เป็นขอบของจุดตัวอย่าง การเคลื่อนแบบใช้โมเดลตรวจ MOVL ตลอดช่วง รวมข้อต่อ ขีดจำกัดร่วม พื้นโต๊ะ และ collision pairs ที่ตรวจได้ การติดกล้อง สาย และขายึดต้องมีขอบเขตชุดประกอบที่วัดจริงและตรวจ clearance หน้างาน

สำหรับ 3D ผู้ใช้แนบผลวัด JSON ที่มี robot_serial, camera_serial, optical_frame, tool_bias_mm, tolerance_mm, fit_pairs_mm และ check_pairs_mm แต่ละคู่เป็น [ตำแหน่ง XYZ ในกรอบ optical, ตำแหน่ง XYZ ในกรอบ TCP] หน่วย mm ใช้อย่างน้อยสามคู่ที่กระจายสองทิศทางและจุดตรวจอิสระอีกหนึ่งคู่ ระบบคำนวณ rigid transform และตรวจ residual ก่อนเก็บร่าง ท่าวางจับจาก TCP จริง ระดับยกใช้ค่าสูงสุดที่จำเป็นของจุดสังเกต จุดวาง และพื้นผิวหยิบรวม cup offset กับระยะเผื่อภายใน workspace การติดตามสีใช้การตรวจรับ Image Jacobian แยกจากผลสอบเทียบสำหรับหยิบ

## สถานะและการนำขึ้น Jetson

จำนวนค่าที่ยังขาดคำนวณจากสถานะจริงและร่างล่าสุด ขั้นตรวจรับมีทางลัดไปยังช่องวัดที่เกี่ยวข้องใน Advanced Settings การติดตามสีใช้โปรไฟล์สีและ Jacobian ที่ตรวจรับแล้ว ข้อมูลสอบเทียบหยิบสามมิติอยู่ในส่วนการหยิบ

```bash
cd /home/jetson/dobot_vision_ws
bash deploy/studio_release.sh
```

สคริปต์รัน JavaScript smoke และ Python tests รวม ROS integration ก่อนถาม SAFE ผู้ปฏิบัติงานตรวจสภาพจริงและพิมพ์ยืนยันเอง จากนั้นสคริปต์สำรอง ตรวจ hash และอ่านข้อมูลอุปกรณ์ ให้ตรวจผลจากเครื่องควบคุมที่เมนูตั้งค่าสถานีด้วย

```bash
systemctl --user status dobot-vision.service --no-pager
ss -ltnp '( sport = :8080 )'
curl --noproxy '*' -fsS http://127.0.0.1:8080/api/status | /usr/bin/python3 -m json.tool
/usr/bin/python3 -B -c 'from dobot_vision.__main__ import source_version; print(source_version())'
```

ต้องเห็น runtime source_sha256 ตรงกับ source_version สถานะ IDLE, motion_active เป็น false และค่าร่างบน Dashboard การใช้งาน Continuous Color Tracking และ 3D Track and Grab ยังรอการตรวจรับสถานีจริง

ผลทดสอบย้อนหลังวันที่ 8 ธันวาคม 2026: Python ผ่าน 42 จาก 44 รายการ ROS integration ทั้ง lan-direct และ https-accounts ถูก sandbox ปฏิเสธการเปิด AF_INET socket ที่ tests/test_ros_integration.py บรรทัด 56 ทดสอบ JavaScriptCore ผ่านทั้งการโหลดร่างจาก API และการเติมฟอร์ม ระบบ sandbox เข้า systemd user bus และ HTTP บนโฮสต์ไม่ได้ จึงยังไม่มีผล deploy, runtime hash หรือผลทดสอบ Motion จริงสำหรับซอร์ส SHA-256 `e21d363fbb32bf82932dd5fd1694288ce8e1ebce384447627f8a778a9d573361`

## ผลตรวจวันที่ 9 ธันวาคม 2026

ซอร์สแอปและ preset ให้ SHA-256 `d8c66a5395facee4d32eb0b30bd3f33342f268481ea06d297ac0af05588d3e88` ร่างที่บันทึกเวลา 22:26 มีสถานะ unverified มี firmware 3.7.0, TCP, มุมข้อต่อทั้งสี่, tool bias [0, 0, 0] mm และกล้อง SV1301S_U3 ผลคำนวณย้อนหลังโดยใช้ข้อมูลที่บันทึกมีค่า 101 จาก 139 ช่อง รวม 17 ช่องจาก Dobot/Orbbec/ROS เมื่อรันตัวสร้างร่างโดยไม่มีอุปกรณ์สด มีค่า 83 จาก 138 ช่อง ความต่างของจำนวนช่องทั้งหมดมาจากการเพิ่มมิติตัวกล้องเมื่อจับคู่รุ่นได้

preset อ้าง D240730 ตามข้อมูลที่ผู้ใช้ให้ 21 ช่อง โมเดลที่สกัดจริง 0 ช่อง ค่าคำนวณ 5 ช่อง ข้อมูลผู้ใช้ 19 ช่อง รายการติดตามที่ต้องวัดหรือกำหนดมี 14 รายการ สำหรับหยิบ 3D เพิ่ม 7 รายการ และยังรอตรวจรับ 9 กลุ่ม ระดับโต๊ะและ workspace ยังรอหลักฐานแยกอีก 2 รายการ

Python ผ่าน 46 จาก 48 รายการ การทดสอบ ROS LAN Direct และ HTTPS ติดข้อจำกัด AF_INET ของ sandbox ทั้งคู่ JavaScriptCore smoke ผ่านครบ ตรวจ checksum ของ backup วันที่ 8 ธันวาคมผ่าน การตรวจรอบนี้เข้า systemd user bus, netlink และ HTTP localhost ของ Jetson ไม่ได้ จึงยังยืนยัน runtime SHA หรือความพร้อมใช้งานจริงไม่ได้ สคริปต์ release รัน tests แม้ source SHA ตรงกับ runtime และอ่านสถานะ IDLE / suction ใหม่ก่อน restart เมื่อมีบริการเดิมตอบอยู่
