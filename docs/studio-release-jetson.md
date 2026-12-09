# Deploy Dobot AI Vision Studio ไปยัง Jetson

รันชุดคำสั่งเดียวต่อไปนี้จาก Jetson Host ด้วยบัญชีบริการ. เมื่อระบบถามให้ตรวจว่าแขนหยุดนิ่ง หัวดูดว่างและปุ่มหยุดฉุกเฉินพร้อม พร้อมยืนยัน IP จากเครื่องควบคุมจริงก่อนพิมพ์ SAFE

```bash
cd /home/jetson/dobot_vision_ws && bash deploy/studio_release.sh
```

คำสั่งตรวจ route, user service และ Source/Runtime SHA. เมื่อ hash ตรงกันจะข้าม restart. ถ้าต่างกันจะรันชุด regression, ตรวจสถานะก่อน restart, สำรองและตรวจ SHA ของไฟล์ แล้วเรียก deploy.lan_direct ด้วย IP 172.30.10.102. ผลตรวจหลัง restart รวม startup Commissioning / IDLE / Disarmed, TCP, joints, firmware tool bias, registered RGB-D และข้อมูล preset จาก backend; ตามด้วยสถานะ systemd, port และ Runtime SHA. หากแขนหรือกล้องยังตอบไม่ครบ คำสั่งจะรายงานข้อผิดพลาดโดยไม่ restart ซ้ำ

จากเครื่องควบคุม 172.30.10.102 เปิด Dashboard ตามเดิม. ตรวจว่าเข้าได้โดยไม่ต้อง Login เห็นภาพ RGB และ Depth และกด **เชื่อมต่อหุ่นยนต์** ขณะ disarmed. ขั้น **ตั้งค่าสถานี** ต้องแสดง Dobot Magician V2, พื้นที่เปิด, หัวดูดมาตรฐาน, ค่าอ้างอิง 138 มม. และ TCP offset. ตรวจว่าตัวเลขกล้องพร้อมขายึด 2 กรัมแสดงเป็นข้อมูลรายงาน ช่องชั่งจริงยังเว้นว่าง. ใช้ **Custom** กับวัตถุเหลืองเขียว. หากผู้ปฏิบัติงานอนุญาตให้เขียนข้อมูล ให้ทดสอบสอนสีและบันทึกร่าง จากนั้นตรวจว่าโปรไฟล์อนุมัติและสิทธิ์ Motion ยังไม่ได้เปลี่ยน. การตรวจครั้งนี้ไม่เริ่ม Auto Jacobian หรือ Motion

## ย้อนกลับ

ไฟล์สำรองที่ยืนยัน SHA ก่อนเปลี่ยนซอร์สครั้งนี้คือ `backups/pre-deploy.Hm6r0I`. Source SHA ของสำรองเป็น `0c5191944999ac4cd4d57ebfc3c453457691514ee1eafb4cdef37270893a4b56`. สำรองนี้คือซอร์สก่อนแก้รอบนี้ ไม่ทราบว่าเป็น SHA ของ process ที่กำลังทำงานบน Host. สคริปต์จะบันทึก Runtime SHA ก่อน Deploy เมื่ออ่านได้; หากต้องการกลับไปเวอร์ชันที่รันก่อน Deploy ให้เลือกสำรองหรือ checkout ที่ Source SHA ตรงกับค่าดังกล่าว

เมื่อผู้ปฏิบัติงานอนุญาตและตรวจว่าปลอดภัยแล้ว ให้ตรวจ manifest และคืนเฉพาะไฟล์ซอร์สที่แก้ในรอบนี้เพื่อย้อนกลับไปรุ่นก่อนการแก้ครั้งนี้ โดยคง approved profile และ LAN ไว้

```bash
cd /home/jetson/dobot_vision_ws
(cd backups/pre-deploy.Hm6r0I && sha256sum -c SHA256SUMS) &&
tar -xzf backups/pre-deploy.Hm6r0I/workspace.tar.gz \
  dobot_vision/cycle.py dobot_vision/dashboard.html dobot_vision/reference.py \
  config/presets/dobot_station_open.yaml deploy/lan_direct.py
/usr/bin/python3 -B -c 'from dobot_vision.__main__ import source_version; print(source_version())'
```

หลังตรวจ SHA ตรงกับสำรองแล้ว ใช้ขั้นตอน deploy.lan_direct เดิมโดยระบุ controller ที่ตรวจแล้ว และตรวจ Runtime SHA กับ startup disarmed. ใช้ไฟล์ unit ที่สำรองไว้เฉพาะกรณีที่ unit บน Host ต้องย้อนจริง
