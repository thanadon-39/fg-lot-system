# FG Lot Barcode System
ระบบตรวจสอบ Lot — PK → QC → FG

## วิธีติดตั้งและรันระบบ

### ขั้นตอนที่ 1: ติดตั้ง Python (ถ้ายังไม่มี)
ดาวน์โหลดจาก https://python.org (Python 3.8+)

### ขั้นตอนที่ 2: ติดตั้ง Flask
เปิด Terminal หรือ Command Prompt แล้วพิมพ์:
```
pip install flask
```

### ขั้นตอนที่ 3: รันระบบ
```
cd fg_lot_system
python app.py
```

### ขั้นตอนที่ 4: เปิดเบราว์เซอร์
ไปที่: http://localhost:5000

---

## ฟีเจอร์ที่มี

1. **Dashboard** — สถิติ Lot แต่ละแผนก + Transfer ล่าสุด
2. **สร้าง Lot** — PK สร้าง Lot ใหม่พร้อม Label
3. **สแกน Barcode** — ทุกขั้นตอน PK→QC→FG พร้อม Scan Log
4. **รายการ Lot** — ดู/ค้นหา/กรอง Lot ทั้งหมด
5. **Daily Count** — นับยอดประจำกะ + หัวหน้า Sign Off
6. **ประวัติ** — ดู Transfer ทั้งหมด

## System Logic (Block อัตโนมัติ)

| เงื่อนไข | ผล |
|---|---|
| Lot ซ้ำ (Duplicate) | Block ทันที + แจ้งเวลาที่รับไปแล้ว |
| Lot สถานะ Hold/Reject | Block Transfer ทุกขั้นตอน |
| ยอด FG ไม่ตรง | ล็อก ห้าม Confirm |

## ฐานข้อมูล
ใช้ SQLite — ไฟล์ `fg_lot.db` จะถูกสร้างอัตโนมัติในโฟลเดอร์เดียวกับ app.py
