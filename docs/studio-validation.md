# Dobot AI Vision Studio — ผลทดสอบรุ่น Dashboard

## ผลใน Workspace

| ระดับ | ผล | สิ่งที่ตรวจ |
|---|---|---|
| Frontend · smoke test | PASS | JavaScriptCore รันสคริปต์จาก HTML จริงกับ DOM และ transport จำลอง ตรวจ ID, เมนู 3 หน้า, Wizard 5 ขั้น, RGB ค่าเริ่มต้น, การเปิด Depth เมื่อร้องขอ, การย้ายชุดภาพเดียวกันเข้า Wizard, Next Action, Fault, เส้นทาง STOP, ข้อมูลหมดอายุ, reconnect, การคลิกภาพสอนสีและเงื่อนไขบันทึก, การส่งร่าง |
| Python syntax | PASS | โมดูล runtime และไฟล์ทดสอบคอมไพล์ได้ |
| Backend / simulation | **22 ผ่าน** | ชุดทดสอบเดิมรวม LAN Direct, session, Origin/CSRF, STOP, read-only serial, authorization, ร่างสถานี, Tracking และ Grasping แบบจำลอง รวมการยกเลิก Teach จากเซสชันเดิมและสิทธิ์ดาวน์โหลดที่เพิ่ม |
| ROS/HTTP integration | **2 BLOCKED** | LAN Direct และ HTTPS ถูกปฏิเสธตอนเปิด TCP socket ด้วย PermissionError [Errno 1] ก่อนเข้าถึง DDS/HTTP |
| Browser layout / screenshots | BLOCKED | WebKit มีในเครื่อง แต่ตัวแสดงผล headless เปิด Wayland socket ไม่ได้ และ X display เปิดไม่ได้ จึงยังไม่ได้วัด layout จาก browser จริงหรือเก็บภาพหน้าจอ |
| Jetson Host / real hardware | ยังไม่ได้ทดสอบสด | systemd user bus และ TCP ถูก Sandbox ปิดกั้น ไม่มีการ Deploy, รีสตาร์ต, เปิดสิทธิ์ Motion หรือส่งคำสั่งเคลื่อนแขน |

Frontend รองรับ breakpoint เดสก์ท็อปและหน้าจอแคบจาก CSS. ให้ยืนยันหน้าจอจริงอย่างน้อย 1366×768, 1920×1080, tablet และ mobile ใน browser ของเครื่องควบคุมตามขั้นตอนด้านล่าง

## ตรวจรับบน Host หลังได้รับอนุญาตให้ Deploy

1. เทียบ Source SHA-256 กับ Runtime SHA-256 และตรวจ startup Commissioning / IDLE / Disarmed. ใช้คำสั่งใน [Deployment และ Rollback](../README.md#ตรวจบน-jetson-ก่อน-deploy)
2. บนเครื่องใน allowlist เปิดหน้า HTTP ผ่าน IP และ hostname. ตรวจว่าเข้าได้ทันที มีสามเมนู และปุ่ม STOP ที่อธิบายว่าเป็นการหยุดผ่านซอฟต์แวร์อยู่ในมุมที่เข้าถึงได้. ตรวจที่ความละเอียดข้างต้น รวมถึงปุ่มเริ่มทั้งสองและ Next Action ที่ 1366×768
3. ขณะ disarmed ตรวจ RGB, Depth, Both และ fullscreen. กด **เชื่อมต่อหุ่นยนต์** แล้วเช็ก TCP/joints/alarms ใน Diagnostics. ตรวจสี **Custom** กับวัตถุเหลืองเขียว ตรวจภาพที่ใช้สอนและกรอบสดก่อนบันทึก. บันทึกสีหรือร่างเมื่อได้รับอนุญาตให้เขียนค่า
4. เดิน Wizard 1–5, Refresh ที่แต่ละขั้น, ตรวจว่าร่างยังอยู่และขั้นที่ยังขาดยังแสดงไม่ผ่าน. ทดสอบเบราว์เซอร์หยุดรับ WebSocket เพื่อยืนยันว่าภาพเก่าถูกซ่อน ปุ่มเริ่มปิด และข้อมูลอัปเดตอีกครั้งหลัง reconnect. ตรวจว่าความพร้อม Tracking ไม่ขึ้นกับ Depth เมื่อ RGB และเงื่อนไข Tracking อื่นครบ
5. เก็บภาพหน้าควบคุมและ Wizard 1–5 จาก browser จริง. ทดสอบการหยุดและการเคลื่อนที่เฉพาะในรอบตรวจรับ Motion ที่ได้รับอนุญาตแยกต่างหาก
