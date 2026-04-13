from flask import Blueprint, render_template, request, session, redirect, url_for, flash, send_file
from db import get_conn
from functools import wraps
import io


import matplotlib.pyplot as plt


admin_bp = Blueprint('admin', __name__, url_prefix='/admin')


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session or not session.get('is_admin'):
            return redirect(url_for('user.login'))
        return f(*args, **kwargs)
    return decorated


# ── Dashboard ────────────────────────────────────────────────

@admin_bp.route('/dashboard')
@admin_required
def dashboard():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)

    cur.execute("SELECT COUNT(*) as total FROM rooms")
    total_rooms = cur.fetchone()['total']

    cur.execute("SELECT COUNT(*) as total FROM rooms WHERE status='booked'")
    booked_rooms = cur.fetchone()['total']

    cur.execute("SELECT COUNT(*) as total FROM bookings WHERE status='confirmed'")
    active_bookings = cur.fetchone()['total']

    cur.execute("SELECT COUNT(*) as total FROM bookings WHERE DATE(booked_at)=CURDATE()")
    bookings_today = cur.fetchone()['total']

    cur.execute("SELECT IFNULL(SUM(amount),0) as total FROM payments WHERE status='paid'")
    total_revenue = cur.fetchone()['total']

    cur.execute("SELECT IFNULL(SUM(amount),0) as total FROM payments WHERE status='pending'")
    pending_revenue = cur.fetchone()['total']

    cur.execute("SELECT COUNT(*) as total FROM users WHERE is_admin=0")
    total_users = cur.fetchone()['total']

    cur.execute("""
        SELECT rt.type_name,
               COUNT(CASE WHEN r.status='booked' THEN 1 END) as booked,
               COUNT(CASE WHEN r.status='available' THEN 1 END) as available,
               COUNT(CASE WHEN r.status='maintenance' THEN 1 END) as maintenance,
               rt.total_rooms
        FROM rooms r
        JOIN room_types rt ON r.type_id = rt.type_id
        GROUP BY rt.type_id, rt.type_name, rt.total_rooms
    """)
    occupancy = cur.fetchall()

    cur.execute("""
        SELECT DATE(booked_at) as day, COUNT(*) as cnt
        FROM bookings
        WHERE booked_at >= NOW() - INTERVAL 7 DAY
        GROUP BY DATE(booked_at)
        ORDER BY day
    """)
    booking_trend = cur.fetchall()

    cur.execute("""
        SELECT b.booking_id, u.username, r.room_number, rt.type_name,
               b.check_in, b.check_out, b.total_amount, b.status, b.booked_at
        FROM bookings b
        JOIN users u ON b.user_id = u.user_id
        JOIN rooms r ON b.room_id = r.room_id
        JOIN room_types rt ON r.type_id = rt.type_id
        ORDER BY b.booked_at DESC LIMIT 10
    """)
    recent_bookings = cur.fetchall()

    cur.close()
    conn.close()

    occupancy_pct = 0
    if total_rooms > 0:
        occupancy_pct = round((booked_rooms / total_rooms) * 100, 1)

    return render_template('admin/dashboard.html',
        total_rooms=total_rooms,
        booked_rooms=booked_rooms,
        active_bookings=active_bookings,
        bookings_today=bookings_today,
        total_revenue=total_revenue,
        pending_revenue=pending_revenue,
        total_users=total_users,
        occupancy_pct=occupancy_pct,
        occupancy=occupancy,
        booking_trend=booking_trend,
        recent_bookings=recent_bookings,
    )


# ── Chart helpers ─────────────────────────────────────────────

def make_png(fig):
    """Render figure to PNG bytes and close it cleanly."""
    buf = io.BytesIO()
    try:
        fig.savefig(buf, format='png', dpi=100, bbox_inches='tight')
    finally:
        plt.close(fig)
    buf.seek(0)
    return send_file(buf, mimetype='image/png')


# ── Chart endpoints (matplotlib → PNG) ───────────────────────

@admin_bp.route('/chart/occupancy')
@admin_required
def chart_occupancy():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT rt.type_name,
               COUNT(CASE WHEN r.status='booked' THEN 1 END) as booked,
               rt.total_rooms
        FROM rooms r
        JOIN room_types rt ON r.type_id = rt.type_id
        GROUP BY rt.type_id, rt.type_name, rt.total_rooms
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    labels = [r['type_name'] for r in rows]
    booked = [int(r['booked']) for r in rows]
    free   = [int(r['total_rooms']) - int(r['booked']) for r in rows]
    x      = list(range(len(labels)))

    fig, ax = plt.subplots(figsize=(6, 4))
    fig.patch.set_facecolor('#f5f5f5')
    ax.set_facecolor('#ffffff')

    bars1 = ax.bar(x,               booked, width=0.4, label='Booked',    color='#1a5276')
    bars2 = ax.bar([i+0.4 for i in x], free, width=0.4, label='Available', color='#aed6f1')

    ax.set_xticks([i+0.2 for i in x])
    ax.set_xticklabels(labels, fontsize=10)
    ax.set_ylabel('Rooms', fontsize=10)
    ax.set_title('Room Occupancy by Type', fontsize=12, fontweight='bold')
    ax.legend(fontsize=9)
    ax.yaxis.set_major_locator(plt.MaxNLocator(integer=True))
    ax.set_ylim(0, max(max(booked, default=0) + max(free, default=0), 1) + 1)

    for bar in bars1 + bars2:
        h = int(bar.get_height())
        ax.text(bar.get_x() + bar.get_width()/2, h + 0.05,
                str(h), ha='center', va='bottom', fontsize=9)

    return make_png(fig)


@admin_bp.route('/chart/revenue')
@admin_required
def chart_revenue():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT rt.type_name,
               IFNULL(SUM(CASE WHEN p.status='paid'    THEN p.amount END), 0) as paid,
               IFNULL(SUM(CASE WHEN p.status='pending' THEN p.amount END), 0) as pending
        FROM room_types rt
        LEFT JOIN rooms    r ON r.type_id    = rt.type_id
        LEFT JOIN bookings b ON b.room_id    = r.room_id AND b.status = 'confirmed'
        LEFT JOIN payments p ON p.booking_id = b.booking_id
        GROUP BY rt.type_id, rt.type_name
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    labels  = [r['type_name'] for r in rows]
    paid    = [float(r['paid'])    for r in rows]
    pending = [float(r['pending']) for r in rows]
    x       = list(range(len(labels)))

    fig, ax = plt.subplots(figsize=(6, 4))
    fig.patch.set_facecolor('#f5f5f5')
    ax.set_facecolor('#ffffff')

    ax.bar(x,               paid,    width=0.4, label='Paid',    color='#1e8449')
    ax.bar([i+0.4 for i in x], pending, width=0.4, label='Pending', color='#f39c12')

    ax.set_xticks([i+0.2 for i in x])
    ax.set_xticklabels(labels, fontsize=10)
    ax.set_ylabel('Amount (\u20b9)', fontsize=10)
    ax.set_title('Revenue by Room Type', fontsize=12, fontweight='bold')
    ax.legend(fontsize=9)
    ax.yaxis.set_major_locator(plt.MaxNLocator(integer=True))

    return make_png(fig)


@admin_bp.route('/chart/bookings_trend')
@admin_required
def chart_bookings_trend():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT DATE(booked_at) as day, COUNT(*) as cnt
        FROM bookings
        WHERE booked_at >= NOW() - INTERVAL 7 DAY
        GROUP BY DATE(booked_at)
        ORDER BY day
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    if rows:
        labels = [str(r['day']) for r in rows]
        counts = [int(r['cnt']) for r in rows]
    else:
        labels = ['Today']
        counts = [0]

    # line chart needs numeric x axis — use index positions
    x = list(range(len(labels)))

    fig, ax = plt.subplots(figsize=(6, 4))
    fig.patch.set_facecolor('#f5f5f5')
    ax.set_facecolor('#ffffff')

    ax.plot(x, counts, marker='o', color='#1a5276', linewidth=2, markersize=7)
    ax.fill_between(x, counts, alpha=0.12, color='#1a5276')
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8, rotation=25, ha='right')
    ax.set_ylabel('Bookings', fontsize=10)
    ax.set_title('Bookings \u2014 Last 7 Days', fontsize=12, fontweight='bold')
    ax.yaxis.set_major_locator(plt.MaxNLocator(integer=True))
    ax.set_ylim(0, max(counts) + 1)

    for xi, yi in zip(x, counts):
        ax.text(xi, yi + 0.1, str(yi), ha='center', va='bottom', fontsize=9)

    return make_png(fig)


@admin_bp.route('/chart/payment_status')
@admin_required
def chart_payment_status():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT status, IFNULL(SUM(amount), 0) as total
        FROM payments
        GROUP BY status
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    color_map = {'paid': '#1e8449', 'pending': '#f39c12', 'refunded': '#7f8c8d'}
    labels = [r['status'].capitalize() for r in rows]
    sizes  = [float(r['total']) for r in rows]
    clrs   = [color_map.get(r['status'], '#aaa') for r in rows]

    if not sizes or sum(sizes) == 0:
        labels = ['No data']
        sizes  = [1]
        clrs   = ['#cccccc']

    fig, ax = plt.subplots(figsize=(5, 4))
    fig.patch.set_facecolor('#f5f5f5')

    ax.pie(sizes, labels=labels, colors=clrs,
           autopct='%1.1f%%', startangle=90,
           textprops={'fontsize': 10},
           wedgeprops={'linewidth': 1, 'edgecolor': 'white'})
    ax.set_title('Payment Distribution (by Amount)', fontsize=11, fontweight='bold')

    return make_png(fig)


# ── Bookings Management ───────────────────────────────────────

@admin_bp.route('/bookings')
@admin_required
def bookings():
    status_filter = request.args.get('status', 'all')
    conn = get_conn()
    cur = conn.cursor(dictionary=True)

    query = """
        SELECT b.booking_id, u.username, r.room_number, rt.type_name,
               b.check_in, b.check_out, b.total_amount,
               b.status as booking_status, b.booked_at,
               p.status as payment_status, p.payment_id
        FROM bookings b
        JOIN users u ON b.user_id = u.user_id
        JOIN rooms r ON b.room_id = r.room_id
        JOIN room_types rt ON r.type_id = rt.type_id
        LEFT JOIN payments p ON b.booking_id = p.booking_id
    """
    if status_filter != 'all':
        query += f" WHERE b.status = '{status_filter}'"
    query += " ORDER BY b.booked_at DESC"

    cur.execute(query)
    all_bookings = cur.fetchall()
    cur.close()
    conn.close()
    return render_template('admin/bookings.html', bookings=all_bookings, status_filter=status_filter)


@admin_bp.route('/cancel_booking', methods=['POST'])
@admin_required
def cancel_booking():
    booking_id = request.form.get('booking_id')
    # admin cancels - use booking's own user_id
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT user_id FROM bookings WHERE booking_id=%s", (booking_id,))
    row = cur.fetchone()
    if not row:
        flash('Booking not found')
        cur.close()
        conn.close()
        return redirect(url_for('admin.bookings'))

    cur2 = conn.cursor()
    cur2.callproc('cancel_booking', [int(booking_id), row['user_id'], ''])
    conn.commit()
    cur2.execute("SELECT @_cancel_booking_2")
    result = cur2.fetchone()
    flash(result[0])
    cur2.close()
    cur.close()
    conn.close()
    return redirect(url_for('admin.bookings'))


@admin_bp.route('/pay_booking', methods=['POST'])
@admin_required
def pay_booking():
    payment_id = request.form.get('payment_id')
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "UPDATE payments SET status='paid', paid_at=NOW() WHERE payment_id=%s AND status='pending'",
        (payment_id,)
    )
    conn.commit()
    flash('Payment marked as paid' if cur.rowcount > 0 else 'Already processed')
    cur.close()
    conn.close()
    return redirect(url_for('admin.bookings'))


@admin_bp.route('/refund_booking', methods=['POST'])
@admin_required
def refund_booking():
    payment_id = request.form.get('payment_id')
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "UPDATE payments SET status='refunded' WHERE payment_id=%s AND status='paid'",
        (payment_id,)
    )
    conn.commit()
    flash('Payment refunded' if cur.rowcount > 0 else 'Cannot refund')
    cur.close()
    conn.close()
    return redirect(url_for('admin.bookings'))


# ── Room Management ───────────────────────────────────────────

@admin_bp.route('/rooms')
@admin_required
def rooms():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM available_rooms_view ORDER BY type_name, room_number")
    all_rooms = cur.fetchall()
    cur.execute("SELECT * FROM room_types")
    room_types = cur.fetchall()
    cur.close()
    conn.close()
    return render_template('admin/rooms.html', rooms=all_rooms, room_types=room_types)


@admin_bp.route('/add_room', methods=['POST'])
@admin_required
def add_room():
    room_number = request.form.get('room_number', '').strip()
    type_id = request.form.get('type_id')
    floor_no = request.form.get('floor_no')

    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT base_price FROM room_types WHERE type_id=%s", (type_id,))
    rt = cur.fetchone()
    if not rt:
        flash('Invalid room type')
        cur.close(); conn.close()
        return redirect(url_for('admin.rooms'))

    try:
        cur2 = conn.cursor()
        cur2.execute(
            "INSERT INTO rooms (room_number, type_id, current_price, floor_no) VALUES (%s,%s,%s,%s)",
            (room_number, type_id, rt['base_price'], floor_no)
        )
        conn.commit()
        flash(f'Room {room_number} added')
    except Exception as e:
        flash(f'Error: {str(e)}')
    finally:
        cur.close(); conn.close()

    return redirect(url_for('admin.rooms'))


@admin_bp.route('/set_maintenance', methods=['POST'])
@admin_required
def set_maintenance():
    room_id = request.form.get('room_id')
    new_status = request.form.get('new_status')
    if new_status not in ('available', 'maintenance'):
        flash('Invalid status')
        return redirect(url_for('admin.rooms'))
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("UPDATE rooms SET status=%s WHERE room_id=%s AND status != 'booked'", (new_status, room_id))
    conn.commit()
    flash('Room status updated' if cur.rowcount > 0 else 'Cannot change status of a booked room')
    cur.close(); conn.close()
    return redirect(url_for('admin.rooms'))


@admin_bp.route('/override_price', methods=['POST'])
@admin_required
def override_price():
    room_id = request.form.get('room_id')
    new_price = request.form.get('new_price')
    try:
        new_price = float(new_price)
        if new_price <= 0:
            raise ValueError
    except (ValueError, TypeError):
        flash('Invalid price')
        return redirect(url_for('admin.rooms'))

    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT current_price FROM rooms WHERE room_id=%s", (room_id,))
    row = cur.fetchone()
    old_price = row['current_price'] if row else 0

    cur2 = conn.cursor()
    cur2.execute("UPDATE rooms SET current_price=%s WHERE room_id=%s", (new_price, room_id))
    cur2.execute(
        "INSERT INTO pricing_logs (room_id, old_price, new_price, reason) VALUES (%s,%s,%s,'Admin manual override')",
        (room_id, old_price, new_price)
    )
    conn.commit()
    flash('Price updated')
    cur.close(); cur2.close(); conn.close()
    return redirect(url_for('admin.rooms'))


@admin_bp.route('/delete_room', methods=['POST'])
@admin_required
def delete_room():
    room_id = request.form.get('room_id')
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT status FROM rooms WHERE room_id=%s", (room_id,))
    row = cur.fetchone()
    if row and row['status'] == 'booked':
        flash('Cannot delete a booked room')
    else:
        cur2 = conn.cursor()
        cur2.execute("DELETE FROM pricing_logs WHERE room_id=%s", (room_id,))
        cur2.execute("DELETE FROM rooms WHERE room_id=%s", (room_id,))
        conn.commit()
        flash('Room deleted')
        cur2.close()
    cur.close(); conn.close()
    return redirect(url_for('admin.rooms'))


# ── Room Types Management ────────────────────────────────────

@admin_bp.route('/room_types')
@admin_required
def room_types():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM room_types")
    types = cur.fetchall()
    cur.close(); conn.close()
    return render_template('admin/room_types.html', room_types=types)


@admin_bp.route('/add_room_type', methods=['POST'])
@admin_required
def add_room_type():
    type_name = request.form.get('type_name', '').strip()
    base_price = request.form.get('base_price')
    total_rooms = request.form.get('total_rooms')
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO room_types (type_name, base_price, total_rooms) VALUES (%s,%s,%s)",
            (type_name, float(base_price), int(total_rooms))
        )
        conn.commit()
        flash(f'Room type "{type_name}" added')
    except Exception as e:
        flash(f'Error: {str(e)}')
    cur.close(); conn.close()
    return redirect(url_for('admin.room_types'))


@admin_bp.route('/edit_room_type', methods=['POST'])
@admin_required
def edit_room_type():
    type_id = request.form.get('type_id')
    base_price = request.form.get('base_price')
    total_rooms = request.form.get('total_rooms')
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "UPDATE room_types SET base_price=%s, total_rooms=%s WHERE type_id=%s",
        (float(base_price), int(total_rooms), type_id)
    )
    conn.commit()
    flash('Room type updated')
    cur.close(); conn.close()
    return redirect(url_for('admin.room_types'))


# ── User Management ──────────────────────────────────────────

@admin_bp.route('/users')
@admin_required
def users():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT u.*, COUNT(b.booking_id) as total_bookings
        FROM users u
        LEFT JOIN bookings b ON u.user_id = b.user_id
        GROUP BY u.user_id
        ORDER BY u.created_at DESC
    """)
    all_users = cur.fetchall()
    cur.close(); conn.close()
    return render_template('admin/users.html', users=all_users)


@admin_bp.route('/add_user', methods=['POST'])
@admin_required
def add_user():
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '').strip()
    email = request.form.get('email', '').strip()
    is_admin = 1 if request.form.get('is_admin') else 0
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO users (username, password, email, is_admin) VALUES (%s,%s,%s,%s)",
            (username, password, email, is_admin)
        )
        conn.commit()
        flash(f'User "{username}" added')
    except Exception as e:
        flash(f'Error: {str(e)}')
    cur.close(); conn.close()
    return redirect(url_for('admin.users'))


@admin_bp.route('/toggle_user', methods=['POST'])
@admin_required
def toggle_user():
    user_id = request.form.get('user_id')
    new_status = request.form.get('new_status')
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("UPDATE users SET is_active=%s WHERE user_id=%s AND is_admin=0",
                (new_status, user_id))
    conn.commit()
    flash('User status updated')
    cur.close(); conn.close()
    return redirect(url_for('admin.users'))


@admin_bp.route('/reset_password', methods=['POST'])
@admin_required
def reset_password():
    user_id = request.form.get('user_id')
    new_pass = request.form.get('new_password', '').strip()
    if not new_pass:
        flash('Password cannot be empty')
        return redirect(url_for('admin.users'))
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("UPDATE users SET password=%s WHERE user_id=%s", (new_pass, user_id))
    conn.commit()
    flash('Password reset')
    cur.close(); conn.close()
    return redirect(url_for('admin.users'))


# ── Pricing Log ───────────────────────────────────────────────

@admin_bp.route('/pricing_log')
@admin_required
def pricing_log():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT pl.log_id, r.room_number, rt.type_name,
               pl.old_price, pl.new_price, pl.reason, pl.changed_at
        FROM pricing_logs pl
        JOIN rooms r ON pl.room_id = r.room_id
        JOIN room_types rt ON r.type_id = rt.type_id
        ORDER BY pl.changed_at DESC LIMIT 100
    """)
    logs = cur.fetchall()
    cur.close(); conn.close()
    return render_template('admin/pricing_log.html', logs=logs)


@admin_bp.route('/recalc_price', methods=['POST'])
@admin_required
def recalc_price():
    room_id = request.form.get('room_id')
    conn = get_conn()
    cur = conn.cursor()
    cur.callproc('recalculate_price', [int(room_id)])
    conn.commit()
    cur.close(); conn.close()
    flash('Price recalculated')
    return redirect(url_for('admin.pricing_log'))