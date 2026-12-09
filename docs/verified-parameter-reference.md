# Dobot Magician V2 — Verified Reference Preset

[ไฟล์ preset](../config/presets/dobot_magician_v2.yaml) เก็บ metadata ต่อค่าและถูกนับใน Source SHA-256. Verified ในชื่อหมายถึงตรวจแหล่งอ้างอิงแล้ว การตรวจรับสถานียังใช้โปรไฟล์แยกและอนุมัติจากคอนโซลจริง

| ค่าที่แสดงหรือใช้ | ค่าและหน่วย | ที่มาและสถานะ | ข้อจำกัด |
|---|---|---|---|
| จำนวนแกน | 4 | [Dobot Specifications][official], MANUFACTURER_SPECIFICATION | เมื่อใช้เครื่องมือที่มี rotary servo |
| พิกัด, ระยะเอื้อม, repeatability | 500 g, 320 mm, 0.2 mm | [V2.3.1 (1 Aug 2023) §2.4.1 Table 2.2, หน้า 9–10][table], MANUFACTURER_SPECIFICATION | ไม่ยืนยันจุดศูนย์ถ่วง/แรงบิดของชุดติดกล้อง; repeatability ไม่ใช่ความคลาดเคลื่อนสัมบูรณ์ TCP |
| ลิงก์ J2/J3 | 135/147 mm | [V2.3.1 §2.3.1 Figure 2.2][workspace], [ROS FK][fk], MANUFACTURER_SPECIFICATION | ยังไม่รวม offset ของ TCP หรือหัวดูด |
| ช่วง J1/J2/J3/J4 | −90…90, 0…85, −10…90, −90…90 ° | [V2.3.1 Table 2.2][table], MANUFACTURER_SPECIFICATION | เว็บผู้ผลิตระบุ −120…120, −5…90, −15…90, −140…140 °. ใช้ช่วงคู่มือที่แคบกว่าเป็นค่าร่างอ้างอิงสำหรับ V2 |
| ความเร็วสูงสุด J1–J4 | 320/320/320/480 °/s ที่ 250 g | [V2.3.1 Table 2.2][table], MANUFACTURER_SPECIFICATION | ข้อมูลอ้างอิงเท่านั้น |
| หัวดูดมาตรฐาน | 20 mm, −35 kPa | [Dobot Specifications / Endeffectors][official], MANUFACTURER_SPECIFICATION | ตรวจรุ่นหัวดูดและ feedback สุญญากาศจริง |
| ร่าง Tracking | 10 mm/s; 20 mm/s²; step 2 mm; probe 2 mm | ENGINEERING_DRAFT จากโจทย์ | ต้องตรวจรับ. Probe ต้องมากกว่า 1.6 mm และไม่เกิน step. การวัดจริงอาจต้องปรับภายในขอบที่อนุมัติเมื่อ pixel shift ไม่ผ่าน |
| Deadband X/Y | 0.02 / 0.02 ของขนาดภาพเต็ม; 12.8/9.6 px ที่ 640×480 | [JetArm lines 75–94][jetarm], SOURCE_CODE_REFERENCE | ใช้ความละเอียดจริงและ PID เดิมของ Dobot |
| รอบภาพกลาง, เวลานิ่ง | 5 เฟรม, 2.0 s | 5 เป็น ENGINEERING_DRAFT; [JetArm lines 318–327][jetarm] รองรับเวลา 2 s, SOURCE_CODE_REFERENCE | JetArm ใช้ตัวจับเวลา; Dobot เพิ่มเงื่อนไขภาพต่อเนื่องและเสถียรภาพตำแหน่ง/ความลึก |
| ROI / depth estimator | 10×10 px, median ใน contour | [JetArm lines 322–335][jetarm] สำหรับขนาด; median เป็น implementation ของ Dobot | ตัด ROI ที่ขอบและตรวจจำนวนค่าที่ใช้ได้กับความกระจายก่อนอ่าน median |
| Valid depth / skew | ≥0.80 ภายใน contour, ≤50 ms | ENGINEERING_DRAFT | 50 ms เป็นเพดานที่ใช้เมื่ออนุมัติค่าร่าง Vision; pairing ปัจจุบันใช้ 45 ms ที่เข้มกว่า. 14.27 / 40.24 / 43.54 ms (median/P95/max) เป็น [ผลเก่า][history] |
| มวลกล้องรุ่นที่ยืนยันได้ | Astra Stereo S U3 30 ±5 g ให้ค่าร่างด้านบน 35 g; Gemini 2 98 g | [Orbbec Astra Stereo S U3][astra], [Orbbec Gemini 2][gemini], MANUFACTURER_SPECIFICATION | ต้องตรงชื่อ SKU และมี serial สด. ยังยืนยันการผูก SDK ชื่อ SV1301S_U3/USB 2bc5:0614 ในบันทึกสถานีกับ SKU น้ำหนักไม่ได้ (UNVERIFIED); จึงเว้นน้ำหนักกล้องเครื่องนี้จนชั่งจริง |
| น้ำหนักติดตั้ง | กล้อง + ขายึด + หัวจับ + อุปกรณ์ + ชิ้นงาน | CALCULATED จากค่าที่กรอกหรือค่าร่างอ้างอิงที่ระบุที่มา | ค่าว่างไม่เท่ากับ 0. หักจาก 500 g เพื่อเทียบพิกัดสินค้า; ขีดจำกัดสถานีและจุดศูนย์ถ่วง/แรงบิดต้องตรวจจริง |

[คู่มือโปรโตคอล V1.1.5][protocol] §1.10.1–1.10.4, Program 14 กำหนด packet 81 เป็น XYZ speed, R speed, XYZ acceleration, R acceleration. Driver ใช้ packet 83 ที่ 100/100 ดังนั้นฐาน 10/20 ให้คำขอ 10 mm/s และ 20 mm/s² ก่อนข้อจำกัดตัวควบคุมและค่าที่วัดจริง หากตั้ง ratio 10% กับฐานเท่าเดิม ค่าคำขอจะเป็น 1 mm/s และ 2 mm/s². ไม่เพิ่มช่อง joint speed/acceleration หรือ ratio ที่ MOVL เดิมไม่ได้ใช้. Probe สองรอบและคิวแอปหนึ่งคำสั่งมาจากซอร์สเดิม. Grasp ปฏิเสธ depth ที่ใช้ไม่ได้และไม่มี retry อัตโนมัติสำหรับการหยิบที่ fault

## Workspace และข้อต่อ

- พื้นที่ผู้ผลิตอ้างอิง [Figure 2.2–2.3][workspace]. Preview แบบ nominal คำนวณจุดข้อมือจาก FK แล้วตรวจกลับด้วย IK. Preview TCP ต้องมี geometry/offset, joint map, branch, limits รายแกน และช่วง J2−J3 ที่ตรวจจริง ผล preview ไม่เขียนเข้า workspace ของสถานี.
- [ROS FK][fk], [ROS IK][ik], [Xacro][urdf] และ [axis_limits.yaml][axes] ที่ commit 6d322f4cc2d752f6bb59c67b4cdb09317a287721 แสดง J2 จากแนวตั้ง, J3 absolute จากแนวนอน และกลไกที่แปลงเป็นมุมสัมพัทธ์ใน URDF; offset และช่วงจากโมเดลตัวอย่างไม่ใช้แทนค่าหน้างาน. [pydobotlab simulator][sim] commit 4b09b2306736491cd6a7471dda33a40fab4c519a ใช้ TCP offset สมมติเพื่อให้ reach ถึงสเปก จึงไม่ใช้ offset นั้นกับตัวควบคุม.
- [Dobot Alarm V1.0.1 §6.9–6.10][alarm] ยืนยันขีดจำกัด parallelogram แต่ไม่มีช่วงตัวเลขสำหรับสถานีนี้ (UNVERIFIED). สำหรับ mapping อ้างอิง มุม forearm เทียบ upper arm คือ J2−J3−90°. ร่างรูปแบบใหม่ต้องมีขอบ J2−J3 ที่ตรวจแล้ว ตรวจช่วงร่วมของ joints จริงและจุดที่ IK คำนวณบนช่วงเคลื่อนที่. โปรไฟล์เก่ายอมรับ schema เดิม.
- USB bridge/firmware triplet ไม่ระบุ revision. ระบบเติมช่วง/ความยาวจากชื่อ V2 ที่ตรง หรือเมื่อผู้ใช้ตรวจป้าย V2 เองใน Wizard. ตรวจ mapping, branch และ offset โดยเทียบ TCP กับ GetPose ที่หลายท่าที่ผ่านการตรวจทางกายภาพ. ข้อจำกัดเหล่านี้ยังต้องวัดและทวนสอบจริง.

## โปรไฟล์สถานีและ 3D

Robot/Camera identity, firmware, TCP, J1–J4, intrinsics, distortion, optical/depth frame, resolution, timestamps และ scale ใช้ readback สด (HARDWARE_DETECTED). ร่างเก็บ observations, provenance และน้ำหนักส่วนประกอบแยกจากโปรไฟล์อนุมัติ. Profile approval ใช้คอนโซล Jetson และตรวจ TCP/ข้อต่อ, identity, feedback permit, E-stop/stop review ตามขั้นตอนเดิม. ค่าภาพที่เลือกในร่างใช้หลังอนุมัติ. Draft, preset และ preview ไม่อนุญาต Motion.

วัด workspace รอบโต๊ะ กล้อง ขายึด หัวดูด สายไฟ และสิ่งกีดขวางจริง ตรวจ motion limits, stopping time/distance, E-stop, interlock และน้ำหนักบรรทุกจริง. เก็บผลตรวจที่ไม่ได้ใช้ใน Controller เป็นหลักฐานการตรวจรับ. สำหรับ 3D ปุ่มประเมินระนาบใช้จุด depth กลางภาพและรายงาน P90 residual ใน optical frame ผู้ปฏิบัติงานต้องยืนยันว่าพื้นผิวนั้นคือโต๊ะและตรวจผลในกรอบสถานี. ปุ่มจับท่าวางใช้ TCP สดในร่าง. Transform ต้องมีผลสอบเทียบจริง ระบบแปลง translation/quaternion เป็น matrix. ใช้ cup Z offset, pick region/surface, clearance และ safe Z ที่วัดจริงเพื่อสร้างเส้นทางตาม implementation เดิม. ไม่มีค่า lift/offset/transform ที่คัดจาก JetArm.

ตรวจ Runtime SHA และ Deploy ตาม [ขั้นตอนบน Jetson Host](../README.md#ตรวจบน-jetson-ก่อน-deploy) หลังได้รับอนุญาต. โฟลเดอร์ /home/jetson/jetson_nano_ros2 มี log; ใช้ clone ใน dependencies/JetArm-reference ที่ตรวจ commit c7edece7caf8009ecb34c27b196d9a5f394aac15 ได้.

[official]: https://www.dobot-robots.com/products/education/magician.html
[table]: https://download.dobot.cc/DobotStudio-pro/20230816/Dobot%20Magician%20V2%20User%20Guide%20%28DobotLab-based%29%20V2.3.1.pdf#page=14
[workspace]: https://download.dobot.cc/DobotStudio-pro/20230816/Dobot%20Magician%20V2%20User%20Guide%20%28DobotLab-based%29%20V2.3.1.pdf#page=10
[fk]: https://github.com/jkaniuka/magician_ros2/blob/6d322f4cc2d752f6bb59c67b4cdb09317a287721/dobot_kinematics/dobot_kinematics/dobot_forward_kin.py
[ik]: https://github.com/jkaniuka/magician_ros2/blob/6d322f4cc2d752f6bb59c67b4cdb09317a287721/dobot_kinematics/dobot_kinematics/dobot_inv_kin.py
[urdf]: https://github.com/jkaniuka/magician_ros2/blob/6d322f4cc2d752f6bb59c67b4cdb09317a287721/dobot_description/model/magician.urdf.xacro
[axes]: https://github.com/jkaniuka/magician_ros2/blob/6d322f4cc2d752f6bb59c67b4cdb09317a287721/dobot_kinematics/config/axis_limits.yaml
[sim]: https://github.com/taleylon/pydobotlab/blob/4b09b2306736491cd6a7471dda33a40fab4c519a/pydobotlab/simulator.py
[jetarm]: https://github.com/Hiwonder/JetArm-ROS/blob/c7edece7caf8009ecb34c27b196d9a5f394aac15/src/example/example/rgbd_function/include/track_and_grab.py
[history]: evidence/hardware-diagnostics-2026-12-04/before/rgbd-summary.json
[astra]: https://store.orbbec.com/products/astra-stereo-s-u3
[gemini]: https://www.orbbec.com/products/structured-light-camera/gemini-2/
[protocol]: https://download.dobot.cc/product-manual/dobot-magician/pdf/en/Dobot-Communication-Protocol-V1.1.5.pdf#page=36
[alarm]: https://download.dobot.cc/product-manual/dobot-magician/pdf/en/Dobot-Magician-ALARM-Description.pdf#page=19

## ค่าของสถานีโต๊ะเปิด

[โปรไฟล์ข้อมูลสถานี](../config/presets/dobot_station_open.yaml) เก็บข้อมูลที่ผู้ใช้แจ้ง ได้แก่ Dobot Magician, ไม่มีสิ่งกีดขวางภายนอกที่รายงาน, พื้นวางฐานระนาบเดียวกับโต๊ะ, Orbbec แบบ eye-in-hand และหัวดูดมาตรฐาน 20 mm / −35 kPa. ระบบเติม joint limits และความยาว 135/147 mm จากคู่มือ V2 เป็นร่างให้ทันที โดยยังตรวจรุ่น/firmware/mapping จากอุปกรณ์จริงก่อนอนุมัติ การระบุพื้นที่เปิดยังไม่ตัดความเสี่ยงจากกล้อง สาย และตัวแขนเอง

อ้างอิง [Dobot V2.3.1 §2.3.2 Figure 2.5][datum] พิกัดต้นกำเนิดอยู่ที่ศูนย์กลไก ไม่ใช่หน้าพื้นโต๊ะ เมื่อใช้ datum ของโมเดลที่ตรวจเทียบ GetPose แล้ว ระบบคำนวณ Z โต๊ะเป็น Z แกนหัวไหล่ในกรอบ firmware ลบความสูงอ้างอิง 138 มม. จาก Figure 2.9 เมื่อโต๊ะอยู่ระนาบเดียวกับฐาน ค่าเสนอ Z โต๊ะคือ −138 มม. เมื่อ GetPose มุมข้อต่อ FK และ Dobot-Magician.robot สอดคล้องกัน หน้าตั้งค่าสถานีจะบันทึกผลที่คำนวณได้ลงฉบับร่างอัตโนมัติ หากยืนยันกรอบไม่ได้ ให้ตรวจวัด Z โต๊ะจริงแล้วกรอกในส่วนการตั้งค่าขั้นสูง. ระยะพ้นโต๊ะของชิ้นต่ำสุดคำนวณจาก TCP Z ลบ Z โต๊ะ และลบระยะลงจาก TCP ถึงส่วนต่ำสุดของหัวดูด/กล้อง/ขายึด. โปรไฟล์ใหม่ตรวจ minimum TCP Z ที่รวมระยะเผื่อไว้ ณ ทุกจุดที่เครื่องมือตรวจเส้นทาง. ให้ใช้ระยะต่ำสุดที่แย่ที่สุดตลอดทิศและพื้นที่ที่จะใช้งาน; สูตรเป็นเงื่อนไขแนวดิ่ง ไม่ได้ตรวจการชนด้านข้าง.

กด **บันทึกตำแหน่งปัจจุบัน** ขณะแขนหยุดนิ่ง จากนั้นกด **คำนวณอัตโนมัติ** ระบบเสนอขอบเขตทดสอบรอบท่าที่บันทึก หลังผ่าน IK/mุมร่วม/ระยะจากโต๊ะ จึงไม่ต้องกรอกขอบ XYZ ซ้ำสำหรับการเริ่มทดสอบ. ผลนี้เป็นกล่องย่อยสำหรับ probe และ tracking รอบท่าที่จับไว้ ไม่ถือว่าเป็นขอบเขตการหยิบและวาง ให้ตรวจเส้นทางและอนุมัติขอบใช้จริงก่อน Motion.

ปุ่ม **อ่านค่าจากอุปกรณ์** อ่าน GetEndEffectorParams (ID 60, control 0) ตาม [Dobot Protocol V1.1.5 §1.8.1 Tables 53–54][toolbias] แสดง firmware XYZ bias; bias ไม่ได้ระบุมิติทางกายภาพปลายถ้วยดูดหรือส่วนกล้องที่ต่ำสุด. ไม่พบมวลของชุดหัวดูด Magician มาตรฐานที่ผูกกับรุ่นติดตั้งจากหน้า [Specifications][official] จึงคงน้ำหนักเป็น null และให้ชั่งจริง. กล้องพร้อมขายึด 2 g และชิ้นงาน 2 g รวมข้อมูลที่ทราบ 4 g ตามผู้ใช้แจ้ง; ยังไม่ใช้ 2 g ของกล้องเป็นมวลที่อนุมัติ. ชั่งชุดกล้องพร้อมขายึดและชุดหัวดูดจริงก่อนยืนยัน. JUMP 20 mm / Z limit 150 mm อยู่ในข้อมูลทดลองเพื่อทบทวน ระบบยังตรวจและรันแนวทาง MOVL เดิมสำหรับเส้นทางหยิบวาง ไม่มีการใช้ JUMP ใน Controller รอบนี้.

[datum]: https://download.dobot.cc/DobotStudio-pro/20230816/Dobot%20Magician%20V2%20User%20Guide%20%28DobotLab-based%29%20V2.3.1.pdf#page=11
[toolbias]: https://download.dobot.cc/product-manual/dobot-magician/pdf/en/Dobot-Communication-Protocol-V1.1.5.pdf#page=23

### ตรวจกรอบพิกัดอัตโนมัติจากเฟิร์มแวร์

ค่าจากแบบ Dobot V2.3.1 §2.4.2 Figure 2.9 คือความสูงอ้างอิง 138 mm และความกว้างฐาน 158 mm; ความยาวฐาน 158 mm ใช้ข้อมูล footprint ของผู้ผลิต. Figure 2.10 ระบุมิติช่องยึดเครื่องมือ ไม่มีมิติส่วนต่ำสุดของหัวดูด กล้อง หรือขายึดที่ติดตั้ง. ความยาวลิงก์ 135/147 mm ใช้ชื่อชิ้นส่วนตาม Figure 2.2 และ ROS FK ที่ตรวจแล้ว. [แบบผู้ผลิต Figure 2.9](https://download.dobot.cc/DobotStudio-pro/20230816/Dobot%20Magician%20V2%20User%20Guide%20%28DobotLab-based%29%20V2.3.1.pdf#page=15) · [Figure 2.10](https://download.dobot.cc/DobotStudio-pro/20230816/Dobot%20Magician%20V2%20User%20Guide%20%28DobotLab-based%29%20V2.3.1.pdf#page=16)

ใน Wizard ใช้ **อ่าน TCP offset และจับตัวอย่างกรอบพิกัด** ที่ท่าหยุดนิ่งซึ่งผู้ปฏิบัติงานจัดไว้ตามขั้นตอนของสถานีอย่างน้อยสามท่า โดย J2 และ J3 ต้องมีช่วงต่างกันอย่างน้อย 5°. ปุ่มนี้อ่านอย่างเดียว. ระบบเทียบ GetPose XYZ/R และ joints กับ FK ซึ่งรวมค่าเยื้องจาก GetEndEffectorParams (คำสั่ง 60 control 0) และกรอบศูนย์แกนมอเตอร์ตาม §2.3.2. ระบบใช้ค่าร่าง 138 mm เมื่อพิกัดขวางและแนวดิ่งตรงภายใน 1 mm มุม R ตรงภายใน 1° และ residual แนวดิ่งไม่กระจายเกิน 0.5 mm. ถ้าแกนขวางมี bias เกินความสามารถของโมเดลเชิงระนาบหรืออ่านแล้วไม่ตรง แสดงว่ากรอบยังไม่ยืนยันและให้กรอก Z โต๊ะที่วัดโดยตรงในกรอบ GetPose ผ่านรายละเอียดขั้นสูง. สูตรเมื่อผ่านคือ Z แกนหัวไหล่ที่เทียบได้ลบ 138 mm. ตอนตรวจ clearance แยก Z bias ออกจากพิกัดศูนย์กลไก; ถ้า bias เปลี่ยนจะกั้นก่อนเริ่มเคลื่อนแขนและต้องตรวจรับอีกครั้ง.

ขนาดกล้องจาก Orbbec สำหรับรุ่นที่ SDK รายงานตรงกันเก็บใน Open Workspace Preset และแสดงเป็นข้อมูลอ้างอิง. ข้อมูลทางการที่ตรวจได้ของหัวดูดมาตรฐานมีเส้นผ่านศูนย์กลางและพิกัดสุญญากาศ ยังไม่พบ CAD ผู้ผลิตที่ผูกชิ้นส่วนกล้อง ขายึด สาย และหัวดูดของสถานีนี้ไว้ด้วยกัน. ใช้ระยะต่ำสุดที่วัดจริงจนกว่าจะมีขอบเขต XYZ จาก CAD หรือการวัดจริงครบทั้งสามชุดในกรอบ flange ตั้งตรง พร้อม serial ของกล้องและ firmware bias ที่ใช้วัด. เมื่อครบ ระบบใช้ขอบ Z ต่ำสุดของทุกชิ้นแล้วหักจาก Z ของ TCP ในกรอบเดียวกัน. ตรวจการชนกับตัวแขน กล้องและหัวดูดด้วยการตรวจรับเส้นทางจริง; การตรวจระนาบโต๊ะอย่างเดียวไม่ตรวจการชนด้านข้าง.
