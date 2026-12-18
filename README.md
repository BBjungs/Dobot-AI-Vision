# Dobot AI Vision

ระบบใหม่สำหรับ Jetson Orin Nano, ROS 2 Jazzy, Dobot Magician และ Orbbec Gemini (USB depth VID:PID `2bc5:0614`). อ้างอิงลำดับงาน JetArm `Jetson_nano_ros2` ที่ commit `c7edece7caf8009ecb34c27b196d9a5f394aac15` โดยเขียนโค้ดควบคุมและประมวลผลใหม่ เก็บซอร์สอ้างอิงไว้ที่ `dependencies/JetArm-reference`. ไดรเวอร์ Orbbec SDK v1 อยู่ที่ `dependencies/OrbbecSDK_ROS2` commit `0ea4ab68f5b8ddf22998b7c45d251dc58ea2779e`.

กล้องส่งภาพสี, depth ที่ลงทะเบียนเข้ากับภาพสี และ CameraInfo ผ่าน ROS. การตรวจสี LAB และการเลือกเป้าหมายทำงานต่อเนื่อง รวมถึงในช่วงที่เป้าอยู่กลางภาพ. หลังเป้านิ่ง ใช้ค่ามัธยฐาน depth ที่วัดได้ภายใน contour และ intrinsics จาก CameraInfo เพื่อแปลงเป็นพิกัด TCP และฐานแขน. ตัวควบคุมตรวจเส้นทางแบบ Cartesian ตั้งแต่เข้าแตะ ยก เคลื่อนย้าย วาง และกลับจุดสังเกต ก่อนเริ่มส่งคำสั่งชุดแรก. การตรวจพิกัดคำนึงถึง joint feedback, alarm, workspace และระยะสูงสุดต่อคำสั่ง.

## เริ่มบริการและตรวจสถานะ

เปิด Dashboard ที่ `http://jetson-dobot:8080` หรือ `http://172.30.10.101:8080` จากเครื่องที่อยู่ใน allowlist โดยใช้ LAN Direct Control ผ่าน HTTP Session ของเบราว์เซอร์สร้างอัตโนมัติเพื่อจัดสิทธิ์ Motion และตรวจ CSRF

| โหมด | การทำงาน |
| --- | --- |
| Monitor Mode | ภาพ RGB และ Depth, feedback ที่มีอยู่, Diagnostics, Tracking Trace และ Stop |
| Commissioning Mode | เพิ่ม Connect แบบอ่านอย่างเดียว, สอนและบันทึกสี, ตั้งกล้อง, Capture Observation Pose และบันทึกร่างสถานี |
| Operation Mode | เพิ่มการอนุมัติ Observation Pose, Auto Jacobian, Save Jacobian, Continuous Tracking, supervised approach และ Track and Grab ตามเงื่อนไขของแต่ละคำสั่ง |

ทุกครั้งที่เริ่มบริการ ระบบอยู่ใน **Commissioning Mode / IDLE / Disarmed** และยังไม่เปิด serial ค่า `DOBOT_VISION_MONITOR_ONLY=1` เป็นตัวระงับ Motion เพิ่มเติมหากตั้งไว้โดยตั้งใจ Unit รุ่นนี้ใช้การอนุญาตจากคอนโซลและเริ่มแบบ disarmed ทุกครั้ง

## ตั้งค่า LAN และ Deploy บน Jetson

ตรวจ subnet ที่ผูกกับ `172.30.10.101` บน Host ด้วย `ip -4 -o addr show` และยืนยัน IP เครื่องผู้ควบคุมกับผู้ดูแลเครือข่าย เพิ่ม IP/CIDR ที่ตรวจแล้วใน `web.lan_allowlist` ของโปรไฟล์ที่ใช้งาน หรือกำหนดใน `config/dashboard.env` ด้วย `DOBOT_VISION_LAN_ALLOWLIST` เป็นรายการคั่นด้วย comma ใช้ CIDR /32 เมื่อต้องการอนุญาตเป็นรายเครื่อง ค่าเริ่มต้นอนุญาต loopback เท่านั้น การตรวจใช้ TCP peer address ของคำขอ และจำกัดการ bind ไว้ที่ IP ส่วนตัวที่ระบุในโปรไฟล์ ให้พอร์ต 8080 เข้าถึงได้เฉพาะเครือข่ายควบคุม และตรวจว่า gateway หรือ firewall ไม่มี port forwarding จากอินเทอร์เน็ต

หลังผู้ปฏิบัติงานยืนยันว่าแขนหยุดนิ่ง พื้นที่ปลอดคน ไม่มีชิ้นงานค้างที่หัวดูด และปุ่มหยุดฉุกเฉินพร้อมใช้งาน ให้รันบน Jetson ด้วยบัญชีบริการ จาก SSH ที่เชื่อมตรงเข้า `172.30.10.101` คำสั่งจะเพิ่มเฉพาะ IP ต้นทางของการเชื่อมต่อนั้นเป็น `/32` ในโปรไฟล์ที่ใช้งาน

```bash
cd /home/jetson/dobot_vision_ws
/usr/bin/python3 -m deploy.lan_direct --station-safe
```

ถ้ารันที่คอนโซล Jetson หรือเชื่อมต่อเข้ามาคนละเครือข่าย ให้เพิ่ม `--verified-lan-ip` ตามด้วย IP ฝั่ง LAN ของเครื่องควบคุมที่ตรวจสอบแล้ว คำสั่งติดตั้ง unit, reload, restart และตรวจ Runtime SHA-256 กับสถานะเริ่มต้นผ่าน loopback จากนั้นรอ RGB-D อ่าน TCP แบบอ่านอย่างเดียว และปิดการเชื่อมต่อ serial ที่เปิดเพื่อทดสอบ

ตรวจเส้นทาง LAN จริงจากเครื่องที่เพิ่มสิทธิ์โดยเปิด `http://172.30.10.101:8080` ตรวจภาพสีและภาพความลึกสด กด **เชื่อมต่อ** และ **อ่านค่า TCP** แล้วตรวจค่าที่แสดง เปิด Guided Commissioning และทดลองเลือกหรือสอนสีในโหมดตั้งค่าและทดสอบ ปุ่มบันทึกสีจะพร้อมเมื่อกล้องตรวจพบเส้นขอบของสีที่เพิ่งสอนในภาพล่าสุด เปรียบเทียบ `source_sha256` ที่ `http://172.30.10.101:8080/api/status` กับค่าที่คำสั่ง deploy รายงาน

ตรวจว่า Unit ใช้ `ROS_DOMAIN_ID=41` และ `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` ตรวจไฟล์ environment และ drop-in เดิมด้วย หากมี `DOBOT_VISION_MONITOR_ONLY=1` ที่ตั้งใจคงไว้ Operation Mode จะถูกปฏิเสธ ดู log การเลือกโหมดและการส่งคำสั่งด้วย `journalctl --user -u dobot-vision.service`

### Dashboard สำหรับผู้ดูผ่าน LAN และ Tailscale

Service เลือก `config/station.local.yaml` เมื่อมีไฟล์นี้ และใช้ `config/station.yaml` เมื่อไม่มี ตรวจ unit ด้วย `systemctl --user cat dobot-vision.service` และดูพาธที่โหลดจริงจากบรรทัด `Loaded station profile` ใน journal เมื่อตรวจคำขอที่ถูกปฏิเสธ ให้เปิด Dashboard จากเครื่องนั้นแล้วดู `client_ip`, `http_status` และ `reason` ใน `journalctl --user -u dobot-vision.service -f` ค่า IP มาจาก TCP peer โดยตรง

เพิ่ม IP ที่ยืนยันแล้วของผู้ดูแต่ละเครื่องเป็น `/32` ใน `web.viewer_allowlist` ของโปรไฟล์ที่โหลดจริง สิทธิ์ผู้ดูมีผลแม้ IP จะอยู่ในช่วงของ `web.lan_allowlist` ด้วย ผู้ดูเปิด Dashboard, ภาพ และ WebSocket สถานะได้ คำสั่ง POST และการดาวน์โหลดสำหรับผู้ปฏิบัติงานต้องใช้สิทธิ์ควบคุมผ่าน LAN

สำหรับ Tailscale ให้ตรวจ IP ของ Jetson และเครื่องผู้ดูด้วย `tailscale ip -4` บนแต่ละเครื่อง ตั้ง `web.tailscale_bind` เป็น IP ของ Jetson และใส่ IP ของเครื่องผู้ดูใน `web.viewer_allowlist` จากนั้นใช้ IP Tailscale ของ Jetson เปิด Dashboard ที่พอร์ต `8080` โดยเชื่อมต่อโดยตรง ให้ Tailnet ACL อนุญาตเฉพาะเครื่องที่ได้รับสิทธิ์เข้าพอร์ตนี้ และใช้ TCP peer จริงในการตรวจสิทธิ์

เมื่อผู้ปฏิบัติงานยืนยันสภาพสถานีตามขั้นตอนข้างต้น ให้รัน `systemctl --user restart dobot-vision.service` จากเครื่อง Jetson ทดสอบจากเครื่องผู้ดูทั้งสองเส้นทาง โดยเปิดหน้าเว็บและตรวจว่า `GET /api/session` ตอบ `200` พร้อม `read_only: true` ในเครื่องมือนักพัฒนาเบราว์เซอร์ ตรวจ `/ws/status` ว่าได้ `101` และมีข้อความสถานะต่อเนื่อง ตรวจ IP และสถานะใน journal จาก Jetson และทดสอบจากเครื่องนอก allowlist ว่าได้ `403` หากเครือข่ายยอมให้คำขอถึง Dashboard

## อนุญาต Motion ที่สถานี

เมื่อโปรไฟล์สถานีผ่านการตรวจรับและทดสอบ physical stop แล้ว ให้ผู้ปฏิบัติงานที่สถานีใช้คอนโซล Jetson ที่ผูกกับ active logind seat โดยตรง เช่น HDMI และคีย์บอร์ดบน virtual terminal แล้วรัน

```bash
cd /home/jetson/dobot_vision_ws
/usr/bin/python3 -m dobot_vision operation
```

Unix control socket ตรวจ process ต้นทางกับ logind คำสั่ง `operation` จะถูกปฏิเสธจาก SSH และเมื่อสถานีหรือ interlock ยังไม่พร้อม การเลือก Operation Mode ยังต้องกดยืนยันการเริ่มแต่ละครั้งบน Dashboard เบราว์เซอร์แรกที่ส่งคำสั่ง Motion หรืออนุมัติการวัดสำเร็จจะถือสิทธิ์ควบคุม ใช้ **Stop Tracking** จาก Dashboard ใดก็ได้ใน allowlist หรือใช้ physical stop ที่สถานี หลังแขนหยุดให้ผู้ถือสิทธิ์กด **Release Motion Control** เพื่อส่งต่อ การเลือก `commissioning` หรือ `monitor` ทาง Unix socket ยกเลิกสิทธิ์เดิมและร้องขอหยุด Motion

## โปรไฟล์สถานี

1. เปิด Guided Commissioning ในโหมด Commissioning และกด **เชื่อมต่อ** ระบบอ่าน USB identity, firmware, TCP และข้อต่อจาก Dobot และอ่าน camera identity, optical frame, RGB resolution, intrinsics และหน่วย depth จากกล้อง เลือก **Custom** สำหรับวัตถุเหลืองเขียวเดิม ตรวจ contour, target lock และ PID Preview ขณะ disarmed
2. กด **บันทึกท่าสังเกตการณ์จาก TCP** ที่ท่าซึ่งมองเห็นพื้นที่ทำงานและมีระยะปลอดภัย ระบบจะแสดง XYZ/R และมุมข้อต่อทั้งสี่เป็นฉบับร่าง กรอกขอบเขตที่ตรวจจริง ขีดจำกัด J1–J4, ขนาดกลไกและทิศ/ค่าศูนย์ของ encoder, motion limits, มวลเครื่องมือ และระยะ probe XY ที่ปลอดภัยทั้งสี่ทิศ วัดจากสถานีจริงและเทียบคู่มือหรือข้อมูลผู้ติดตั้ง ค่า probe ต้องมากกว่า 1.6 mm และไม่เกิน tracking step ตรวจว่าแนวกล้องไม่เปลี่ยนในช่วงเคลื่อนที่ที่อนุมัติ
3. กรอกพาธ feedback จากวงจรจริงและอายุสูงสุดที่อนุญาต ตัวเชื่อมสถานีต้องเขียน JSON แบบ atomic โดยให้ `permit` สะท้อนวงจรอิสระ และ `vacuum` สะท้อนสวิตช์หัวดูด อายุที่ใช้ได้สูงสุด 0.5 วินาที ตรวจ interlock, E-stop, การหยุดของตัวควบคุม, clearance และ payload จริงก่อนอนุมัติ การกด **บันทึกการตั้งค่าสถานีฉบับร่าง** เขียนเฉพาะ `config/station.commissioning.local.yaml` และยังไม่มีสิทธิ์ Motion
4. ที่คอนโซลจริงของ Jetson ใช้ `/usr/bin/python3 -m dobot_vision approve-profile` อ่านค่าฉบับร่างที่แสดง ตรวจว่าค่าตรงกับที่วัด แล้วพิมพ์ `APPROVE` ขณะอยู่ Commissioning และเชื่อมต่อ Dobot แบบอ่านอย่างเดียว ระบบตรวจ identity/firmware, frame/resolution, TCP/joints และ feedback สดก่อนบันทึกโปรไฟล์ที่อนุมัติเป็น `config/station.local.yaml` สำหรับการติดตั้งมาตรฐาน โหลดทันทีและยัง disarmed การอนุมัติขั้นนี้ไม่ได้อนุมัติท่าสังเกตการณ์
5. เมื่อได้รับอนุญาตทดสอบ Motion ให้เลือก **Operation Mode** จากคอนโซลตามหัวข้อก่อนหน้า ตรวจภาพและความปลอดภัยของท่าที่จับไว้ แล้วกด **อนุมัติท่าสังเกตการณ์** บน Dashboard ระบบตรวจ feedback และเส้นทาง probe ตามโปรไฟล์อีกครั้ง กด **วัดจาโคเบียนอัตโนมัติ** ขณะที่เป้านิ่ง ระบบวัด TCP กับ pixel shift ตาม ±X/±Y สองรอบ ตรวจทิศ, rank, condition number และความซ้ำได้ กด **อนุมัติและบันทึกจาโคเบียน** เพื่อใช้ matrix และขอบเขตที่ระบบวัดเอง โดยไม่ต้องกรอก matrix หรือทำ hand-eye สำหรับ Color Tracking
6. ใช้ **ทดสอบการติดตามแกน X**, **แกน Y**, แล้ว **เริ่มติดตาม** ภายใต้การกำกับ ยืนยันว่าที่กลางภาพระบบหยุดชดเชยแต่ยังตรวจเป้าต่อ ขยับเป้าอีกครั้งเพื่อตรวจความทำซ้ำ แล้วทดสอบนำเป้าออกและยืนยันการหยุด หลังจบให้กลับ Commissioning จากคอนโซลด้วย `/usr/bin/python3 -m dobot_vision commissioning` และเชื่อมต่อแบบอ่านอย่างเดียวอีกครั้ง หากจะตรวจรับสำหรับ 3D ให้ติ๊กผลทดสอบ Tracking ในร่างและอนุมัติที่คอนโซลในรอบบริการเดียวกัน ระบบตรวจว่าทั้งสามโหมดได้แก้ตำแหน่งด้วย feedback จริงในโปรไฟล์นี้

**3D Track and Grab** ใช้ผลสอบเทียบจาก optical frame ไป TCP ที่วัดจริง ใส่ translation (mm) และ quaternion (X/Y/Z/W) ในแบบฟอร์ม ระบบแปลงเป็น rigid transform ให้เอง ตรวจหัวดูด ระยะเยื้อง ขอบเขตหยิบ ช่วงความสูงผิวหยิบ ท่าวาง ระยะยก และน้ำหนักชิ้นงาน ให้เลือกสีชิ้นงานที่บันทึกไว้และตรวจ RGB-D จากนั้นยืนยันผลสอบเทียบ 3D ในร่างและอนุมัติจากคอนโซล เมื่อผล Tracking ได้รับการอนุมัติแล้ว ให้ทดสอบ **เข้าหาโดยปิดแรงดูด** จนกลับและยืนยันการหยุด แล้วกลับ Commissioning เพื่อบันทึกและอนุมัติผล approach จากคอนโซลในรอบบริการเดียวกัน ก่อนอนุญาตทดลองหยิบจริง โปรไฟล์เดิมและผลที่ตรวจรับแล้วสามารถใช้ซ้ำได้เมื่อฮาร์ดแวร์ ขอบเขต และค่าที่รับรองยังตรงกัน

## ตรวจซอฟต์แวร์

```bash
source /opt/ros/jazzy/setup.bash
colcon build --base-paths dependencies/OrbbecSDK_ROS2 --packages-up-to orbbec_camera \
  --build-base build/camera --install-base install/camera --executor sequential \
  --cmake-args -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
/usr/bin/python3 -m pytest -q tests
```

Software tests ใช้ภาพสังเคราะห์และ serial จำลอง ส่วน integration ส่งภาพผ่าน DDS ไปยัง HTTP/WebSocket จริง บน Host ให้ตรวจแยกจากเครื่องในและนอก allowlist รวมถึง Connect, อ่าน TCP/joints, Teach/Save Color, ดาวน์โหลดร่าง และการแย่งสิทธิ์ Motion ระหว่างสองเบราว์เซอร์ ทดสอบ Auto Jacobian, Tracking และ Track and Grab กับฮาร์ดแวร์เมื่อผ่านการตรวจรับตามขั้นตอนของแต่ละโหมด ตรวจว่า interlock เปิดแล้วเริ่ม Motion ไม่ได้ และปุ่ม Stop ทำงานจากอีกเบราว์เซอร์ใน allowlist

- [JetArm-ROS](https://github.com/Hiwonder/JetArm-ROS/tree/Jetson_nano_ros2)
- [Orbbec ROS 2 SDK v1](https://github.com/orbbec/OrbbecSDK_ROS2/tree/main)
- [Dobot Magician Communication Protocol](https://download.dobot.cc/product-manual/dobot-magician/pdf/en/Dobot-Communication-Protocol-V1.1.5.pdf)
- [Dobot Magician specifications](https://www.dobot-robots.com/products/education/magician.html)

## Dobot AI Vision Studio

ขั้น **ตั้งค่าสถานี** แสดงค่าจากคู่มือ Magician V2, แบบร่างความเร็ว, ตัวคำนวณน้ำหนัก และ Workspace Preview. ตรวจชื่อรุ่นจากอุปกรณ์หรือป้ายตัวเครื่องก่อนใช้มิติอ้างอิง และใช้ค่าที่วัดจริงสำหรับ workspace, ขีดจำกัดร่วม J2−J3, พิกัดหัวจับ และความปลอดภัย. [แหล่งอ้างอิงและข้อจำกัด](docs/verified-parameter-reference.md)

แถบด้านบนมี **ควบคุม**, **ตั้งค่าสถานี** และ **วินิจฉัยระบบ**. หน้าแรกใช้ปุ่มเชื่อมต่อเพียงปุ่มเดียวเพื่ออ่านข้อมูลแขนแบบเรียลไทม์ แสดงภาพ RGB เป็นค่าเริ่มต้น และเปิด Depth เมื่อเลือกดู. ใน Wizard สถานะผ่านมาจากข้อมูลสดและโปรไฟล์ที่อนุมัติแล้ว. ปุ่ม **STOP** ส่งคำขอหยุดผ่านซอฟต์แวร์ได้จากทุกหน้า LAN Direct ตรวจผลการหยุดจากสถานะของสถานีและใช้ปุ่มหยุดฉุกเฉินจริงตามขั้นตอนของสถานี

### ตรวจบน Jetson ก่อน Deploy

รันในเทอร์มินัลของบัญชีบริการบน Jetson Host. เทียบค่า Source SHA-256 ที่พิมพ์กับ source_sha256 ใน Runtime. ถ้าตรงกันและหน้าทำงานปกติ ให้ข้ามการ Deploy

```bash
cd /home/jetson/dobot_vision_ws
/usr/bin/python3 -B -c 'from dobot_vision.__main__ import source_version; print(source_version())'
systemctl --user show dobot-vision.service -p ActiveState -p MainPID -p NRestarts
ss -ltnp '( sport = :8080 )'
curl --noproxy '*' -fsS http://127.0.0.1:8080/api/status | /usr/bin/python3 -m json.tool
```

เมื่อผู้ปฏิบัติงานอนุญาต ยืนยันสถานีว่าหยุดนิ่งและปลอดภัย และยืนยันว่า 172.30.10.102 คือ IP LAN ของเครื่องควบคุม ให้โหลดซอร์สใหม่ด้วยคำสั่งเดิมเมื่อ SHA ต่างกัน

```bash
/usr/bin/python3 -m deploy.lan_direct --station-safe --verified-lan-ip 172.30.10.102
```

เทียบ Runtime SHA อีกครั้งและตรวจว่า service active กับ startup Commissioning / IDLE / Disarmed. เปิดหน้าใหม่จากเครื่องที่อนุญาตผ่าน HTTP ตรวจเมนูทั้งสาม ภาพ RGB และ Depth แล้วกด **เชื่อมต่อหุ่นยนต์** และตรวจ TCP กับข้อต่อในหน้าวินิจฉัย. ใช้ **Custom** กับชิ้นงานเหลืองเขียวเพื่อยืนยันกรอบเป้า. ทดสอบ wizard และการสอนสีแบบ disarmed ตามขั้นตอนตรวจรับ. กด F5 และทดสอบตัดการเชื่อมต่อของ browser เพื่อยืนยันว่าปุ่มเริ่มงานปิดเมื่อสถานะขาดหาย. การทดสอบ UI ใช้สถานีขณะพัก

### ย้อนกลับ Dashboard Studio

สำรองที่ `backups/pre-studio-runtime/` ครบทั้งสามไฟล์ runtime ที่เปลี่ยน ตรวจ SHA ของเวอร์ชันเดิมแล้วเป็น `558fb9492bbf7da13db771c61e06d2df2b7dde6afad7a7115b1e35f1bb7b7576`. เมื่อผู้ปฏิบัติงานอนุญาตให้ย้อนกลับและยืนยันความปลอดภัยของสถานี ให้เก็บไฟล์เวอร์ชันปัจจุบัน แล้วคืนไฟล์จากสำรอง ไม่ต้องย้อนโปรไฟล์สถานีหรือการตั้งค่า LAN

```bash
cd /home/jetson/dobot_vision_ws
studio_saved=$(mktemp -d backups/studio-replaced.XXXXXX)
cp -p dobot_vision/{dashboard.html,__main__.py,cycle.py} "$studio_saved/"
cp -p backups/pre-studio-runtime/{dashboard.html,__main__.py,cycle.py} dobot_vision/
/usr/bin/python3 -B -c 'from dobot_vision.__main__ import source_version; print(source_version())'
```

ถ้า Source SHA เป็นค่าเวอร์ชันเดิมตามข้างต้น ให้ใช้คำสั่ง deploy เดิมหลังยืนยัน IP เครื่องควบคุม จากนั้นเช็ก Runtime SHA, รูปแบบหน้าเดิม และ startup Disarmed อีกครั้ง
# Dobot-AI-Vision
# Dobot-AI-Vision

### การอ่านสถานะและการตรวจรับสัญญาณภายนอก

โปรแกรมอ่าน Alarm จาก Dobot ซ้ำหลังตั้งค่าการเคลื่อนที่ก่อนเปิดคิว และหลังตรวจเส้นทางก่อนส่ง MOVL แต่ละช่วง หากพบ Alarm หรืออ่านไม่ได้ โปรแกรมจะไม่ส่งคำสั่งนั้น เมื่ออ่านผ่านแล้วจะตรวจเงื่อนไขของสถานีอีกครั้ง ค่า Alarm เป็นศูนย์บอกเพียงว่าตัวควบคุมไม่รายงานข้อขัดข้อง จึงยังต้องมีสัญญาณอนุญาตจากวงจรภายนอก

หน้าวินิจฉัยแยก Robot Health, Physical Safety และสิทธิ์เริ่มงานของแต่ละโหมดออกจากกัน การอ่านสถานะและการเตรียมร่างทำได้โดยไม่มี GPIO ตามสิทธิ์เดิม ค่า Alarm แสดงข้อมูลดิบ 16 ไบต์และตำแหน่งบิตนับจากบิตต่ำสุดของไบต์แรก คำสั่งหัวดูดไม่ยืนยันว่าจับชิ้นงานได้ คิว Dobot แสดงดัชนีจากรอบ MOVL ล่าสุดระหว่างควบคุมแขน ส่วนคิวแอปแสดงจำนวนคำสั่งที่รอในโปรแกรม

- ระบบ GPIO เดิมใช้ `DOBOT_VISION_INTERLOCK_GPIO` และไดเรกทอรี runtime ของ systemd
- ระบบภายนอกที่ตรวจรับแล้วใช้ `motion.feedback_path` เดิมได้ หรือกำหนด `DOBOT_VISION_INTERLOCK_FILE` เป็นพาธสัมบูรณ์ของไฟล์สถานะจากอุปกรณ์จริงเพื่อให้ค้นพบขณะสร้างร่าง ห้ามตั้งสองแหล่งพร้อมกัน พาธที่กำหนดต้องตรงกับโปรไฟล์ที่อนุมัติ
- ใช้ไฟล์ปกติในไดเรกทอรีที่ควบคุมสิทธิ์ผู้เขียน ไม่ใช้ symlink ผู้เผยแพร่ต้องเปลี่ยนไฟล์แบบ atomic หลังอ่านอุปกรณ์จริง ข้อมูล JSON ต้องไม่เกิน 1024 ไบต์ มี `permit` เป็น boolean ไม่มี `error` และสดตาม `feedback_max_age_s` ไม่เกิน 0.5 วินาที การหยิบและการทดลองเข้าหาต้องมี `vacuum` จากเซนเซอร์จริง การติดตามโดยไม่มีเซนเซอร์นี้ยังต้องมีผลตรวจรับเฉพาะตามเดิม
- การค้นพบแหล่งข้อมูลไม่อนุมัติการเคลื่อนที่ ต้องคงวงจรหยุดฉุกเฉินอิสระจาก Jetson และตรวจรับที่สถานีเมื่อเปลี่ยนแหล่งข้อมูล

เมื่อบริการครอบครองแขนเพื่อเริ่มงาน ระบบสร้าง `motion-pending.local` ข้างโปรไฟล์ และนำออกเมื่อยืนยันการหยุดและปิดพอร์ตสำเร็จ หากพบไฟล์นี้เมื่อเริ่มบริการ ระบบจะค้างที่ STOP UNCONFIRMED ให้ผู้รับผิดชอบตรวจสอบสถานีและบันทึกผลตามกระบวนการตรวจรับก่อนจัดการไฟล์ค้างขณะบริการหยุด ห้ามใช้การลบไฟล์หรือเริ่มบริการใหม่แทนการตรวจรับ

Orbbec SDK จัดการการหมุนไฟล์ของตนใน `Log/` ส่วน `deploy/dobot-vision.logrotate` เป็นนโยบายเสริมสำหรับ ROS runtime ที่ผู้ดูแลเครื่องติดตั้งกับ logrotate ได้หลังตรวจพาธและบัญชีผู้ใช้ การใช้ copytruncate อาจทำให้เสียข้อความระหว่างการคัดลอกและตัดไฟล์ ควรแยกเก็บหลักฐานการตรวจรับไว้ต่างหาก
