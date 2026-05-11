from flask import Flask, request, jsonify, send_from_directory
import psycopg2
import psycopg2.extras
import os
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__, static_folder='static')
DATABASE_URL = os.environ.get('DATABASE_URL', '')


def get_db():
    conn = psycopg2.connect(DATABASE_URL)
    return conn


def row_to_dict(row):
    if row is None:
        return None
    d = {}
    for key, value in row.items():
        if isinstance(value, datetime):
            d[key] = value.isoformat()
        else:
            d[key] = value
    return d


def rows_to_list(rows):
    return [row_to_dict(row) for row in rows]


def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS lots (
            id SERIAL PRIMARY KEY,
            lot_no TEXT UNIQUE NOT NULL,
            product TEXT NOT NULL,
            qty INTEGER NOT NULL,
            status TEXT DEFAULT 'PK',
            qc_status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS transfers (
            id SERIAL PRIMARY KEY,
            lot_no TEXT NOT NULL,
            from_dept TEXT NOT NULL,
            to_dept TEXT NOT NULL,
            scanned_by TEXT,
            transferred_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS daily_counts (
            id SERIAL PRIMARY KEY,
            lot_no TEXT NOT NULL,
            system_qty INTEGER,
            actual_qty INTEGER,
            dept TEXT,
            signed_by TEXT,
            counted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()


# Initialize DB on module load (for Vercel serverless)
if DATABASE_URL:
    try:
        init_db()
    except Exception as e:
        print(f"DB init: {e}")


# ---- Lot Management ----

@app.route('/api/lots', methods=['GET'])
def get_lots():
    conn = get_db()
    c = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    dept = request.args.get('dept', '')
    qc_status = request.args.get('qc_status', '')
    query = 'SELECT * FROM lots WHERE 1=1'
    params = []
    if dept:
        query += ' AND status=%s'
        params.append(dept)
    if qc_status:
        query += ' AND qc_status=%s'
        params.append(qc_status)
    query += ' ORDER BY created_at DESC'
    c.execute(query, params)
    lots = c.fetchall()
    conn.close()
    return jsonify(rows_to_list(lots))


@app.route('/api/lots', methods=['POST'])
def create_lot():
    data = request.json
    lot_no = data.get('lot_no', '').strip()
    product = data.get('product', '').strip()
    qty = data.get('qty', 0)
    if not lot_no or not product or not qty:
        return jsonify({'error': 'กรุณากรอกข้อมูลให้ครบ'}), 400
    conn = get_db()
    c = conn.cursor()
    try:
        c.execute('INSERT INTO lots (lot_no, product, qty) VALUES (%s, %s, %s)', (lot_no, product, qty))
        conn.commit()
        return jsonify({'success': True, 'message': f'สร้าง Lot {lot_no} สำเร็จ'})
    except psycopg2.IntegrityError:
        conn.rollback()
        return jsonify({'error': f'Lot {lot_no} มีในระบบแล้ว (Duplicate)'}), 409
    finally:
        conn.close()


@app.route('/api/scan', methods=['POST'])
def scan_lot():
    data = request.json
    lot_no = data.get('lot_no', '').strip()
    action = data.get('action', '')
    scanned_by = data.get('scanned_by', 'unknown')

    conn = get_db()
    c = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    c.execute('SELECT * FROM lots WHERE lot_no=%s', (lot_no,))
    lot = c.fetchone()

    if not lot:
        conn.close()
        return jsonify({'error': f'ไม่พบ Lot {lot_no} ในระบบ', 'type': 'not_found'}), 404

    lot = row_to_dict(lot)

    if lot['qc_status'] in ('hold', 'reject') and action != 'qc_pass':
        conn.close()
        return jsonify({'error': f'Lot {lot_no} มีสถานะ {lot["qc_status"].upper()} — ห้าม Transfer', 'type': 'blocked'}), 403

    uc = conn.cursor()
    dc = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    if action == 'pk_to_qc':
        if lot['status'] != 'PK':
            conn.close()
            return jsonify({'error': f'Lot {lot_no} ไม่ได้อยู่ที่ PK (สถานะปัจจุบัน: {lot["status"]})', 'type': 'wrong_status'}), 400
        dc.execute('SELECT * FROM transfers WHERE lot_no=%s AND to_dept=%s', (lot_no, 'QC'))
        dup = dc.fetchone()
        if dup:
            dup = row_to_dict(dup)
            conn.close()
            return jsonify({'error': f'Lot {lot_no} ถูกส่ง QC ไปแล้วเมื่อ {dup["transferred_at"]}', 'type': 'duplicate'}), 409
        uc.execute('UPDATE lots SET status=%s, qc_status=%s WHERE lot_no=%s', ('QC', 'pending', lot_no))
        uc.execute('INSERT INTO transfers (lot_no, from_dept, to_dept, scanned_by) VALUES (%s,%s,%s,%s)', (lot_no, 'PK', 'QC', scanned_by))
        conn.commit()
        conn.close()
        return jsonify({'success': True, 'message': f'ส่ง Lot {lot_no} ไป QC สำเร็จ'})

    elif action == 'qc_pass':
        uc.execute('UPDATE lots SET qc_status=%s WHERE lot_no=%s', ('pass', lot_no))
        conn.commit()
        conn.close()
        return jsonify({'success': True, 'message': f'Lot {lot_no} ผ่าน QC'})

    elif action == 'qc_fail':
        uc.execute('UPDATE lots SET qc_status=%s WHERE lot_no=%s', ('hold', lot_no))
        conn.commit()
        conn.close()
        return jsonify({'success': True, 'message': f'Lot {lot_no} ถูก Hold'})

    elif action == 'qc_to_fg':
        if lot['status'] != 'QC':
            conn.close()
            return jsonify({'error': f'Lot {lot_no} ไม่ได้อยู่ที่ QC', 'type': 'wrong_status'}), 400
        if lot['qc_status'] != 'pass':
            conn.close()
            return jsonify({'error': f'Lot {lot_no} ยังไม่ผ่าน QC (สถานะ: {lot["qc_status"]})', 'type': 'blocked'}), 403
        dc.execute('SELECT * FROM transfers WHERE lot_no=%s AND to_dept=%s', (lot_no, 'FG'))
        dup = dc.fetchone()
        if dup:
            conn.close()
            return jsonify({'error': f'Lot {lot_no} ถูกส่ง FG ไปแล้ว', 'type': 'duplicate'}), 409
        uc.execute('UPDATE lots SET status=%s WHERE lot_no=%s', ('FG', lot_no))
        uc.execute('INSERT INTO transfers (lot_no, from_dept, to_dept, scanned_by) VALUES (%s,%s,%s,%s)', (lot_no, 'QC', 'FG', scanned_by))
        conn.commit()
        conn.close()
        return jsonify({'success': True, 'message': f'รับ Lot {lot_no} เข้า FG สำเร็จ'})

    elif action == 'fg_receive':
        if lot['status'] != 'FG':
            conn.close()
            return jsonify({'error': f'Lot {lot_no} ไม่ได้อยู่ที่ FG', 'type': 'wrong_status'}), 400
        conn.close()
        return jsonify({'success': True, 'lot': lot, 'message': f'ยืนยัน Lot {lot_no} ใน FG'})

    conn.close()
    return jsonify({'error': 'action ไม่ถูกต้อง'}), 400


@app.route('/api/daily-count', methods=['POST'])
def daily_count():
    data = request.json
    records = data.get('records', [])
    signed_by = data.get('signed_by', '')
    dept = data.get('dept', 'FG')
    if not signed_by:
        return jsonify({'error': 'กรุณาระบุชื่อหัวหน้าที่ Sign Off'}), 400
    conn = get_db()
    c = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    uc = conn.cursor()
    discrepancies = []
    for r in records:
        lot_no = r.get('lot_no')
        actual_qty = r.get('actual_qty', 0)
        c.execute('SELECT * FROM lots WHERE lot_no=%s AND status=%s', (lot_no, dept))
        lot = c.fetchone()
        if not lot:
            discrepancies.append({'lot_no': lot_no, 'error': 'ไม่พบ Lot ในระบบ'})
            continue
        system_qty = dict(lot)['qty']
        uc.execute('INSERT INTO daily_counts (lot_no, system_qty, actual_qty, dept, signed_by) VALUES (%s,%s,%s,%s,%s)',
                   (lot_no, system_qty, actual_qty, dept, signed_by))
        if system_qty != actual_qty:
            discrepancies.append({'lot_no': lot_no, 'system_qty': system_qty, 'actual_qty': actual_qty})
    conn.commit()
    conn.close()
    if discrepancies:
        return jsonify({'success': False, 'discrepancies': discrepancies, 'message': 'พบความไม่ตรงกัน ห้าม Confirm'}), 200
    return jsonify({'success': True, 'message': f'Daily Count ผ่าน — {signed_by} Sign Off เรียบร้อย'})


@app.route('/api/stats', methods=['GET'])
def get_stats():
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT COUNT(*) FROM lots')
    total = c.fetchone()[0]
    c.execute('SELECT COUNT(*) FROM lots WHERE status=%s', ('PK',))
    pk = c.fetchone()[0]
    c.execute('SELECT COUNT(*) FROM lots WHERE status=%s', ('QC',))
    qc = c.fetchone()[0]
    c.execute('SELECT COUNT(*) FROM lots WHERE status=%s', ('FG',))
    fg = c.fetchone()[0]
    c.execute('SELECT COUNT(*) FROM lots WHERE qc_status=%s', ('hold',))
    hold = c.fetchone()[0]
    c.execute('SELECT COUNT(*) FROM transfers WHERE DATE(transferred_at)=CURRENT_DATE')
    transfers_today = c.fetchone()[0]
    conn.close()
    return jsonify({
        'total': total, 'pk': pk, 'qc': qc, 'fg': fg,
        'hold': hold, 'transfers_today': transfers_today,
    })


@app.route('/api/transfers', methods=['GET'])
def get_transfers():
    conn = get_db()
    c = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    c.execute('SELECT * FROM transfers ORDER BY transferred_at DESC LIMIT 50')
    transfers = c.fetchall()
    conn.close()
    return jsonify(rows_to_list(transfers))


@app.route('/')
def index():
    return send_from_directory('static', 'index.html')


if __name__ == '__main__':
    init_db()
    print("FG Lot Barcode System running at http://localhost:5000")
    app.run(debug=True, port=5000)
