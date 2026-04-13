from flask import Blueprint, render_template, request, session, redirect, url_for, flash
from db import get_conn
from datetime import datetime
from functools import wraps

user_bp = Blueprint('user', __name__)

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session or session.get('is_admin'):
            return redirect(url_for('user.login'))
        return f(*args, **kwargs)
    return decorated

@user_bp.route('/')
def index():
    if 'user_id' in session:
        if session.get('is_admin'):
            return redirect(url_for('admin.dashboard'))
        return redirect(url_for('user.select_dates'))
    return redirect(url_for('user.login'))

@user_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        conn = get_conn()
        cur = conn.cursor(dictionary=True)
        cur.execute(
            "SELECT * FROM users WHERE username=%s AND password=%s AND is_active=1",
            (username, password)
        )
        user = cur.fetchone()
        cur.close()
        conn.close()

        if user:
            session['user_id'] = user['user_id']
            session['username'] = user['username']
            session['is_admin'] = bool(user['is_admin'])
            if user['is_admin']:
                return redirect(url_for('admin.dashboard'))
            return redirect(url_for('user.select_dates'))
        else:
            flash('Wrong username or password')

    return render_template('login.html')

@user_bp.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('user.login'))

@user_bp.route('/select_dates', methods=['GET', 'POST'])
@login_required
def select_dates():
    if request.method == 'POST':
        check_in  = request.form.get('check_in', '').strip()
        check_out = request.form.get('check_out', '').strip()
        if not check_in or not check_out or check_in >= check_out:
            flash('Please select valid check-in and check-out dates')
            return redirect(url_for('user.select_dates'))
        return redirect(url_for('user.rooms', check_in=check_in, check_out=check_out))

    return render_template('user/select_dates.html')

@user_bp.route('/rooms')
@login_required
def rooms():
    check_in  = request.args.get('check_in', '').strip()
    check_out = request.args.get('check_out', '').strip()

    if not check_in or not check_out or check_in >= check_out:
        flash('Please select valid dates first')
        return redirect(url_for('user.select_dates'))

    conn = get_conn()
    cur = conn.cursor(dictionary=True)

    # Get all rooms with current price and type info
    cur.execute("""
        SELECT r.room_id, r.room_number, r.status, r.floor_no, r.current_price,
               rt.type_id, rt.type_name, rt.base_price
        FROM rooms r
        JOIN room_types rt ON r.type_id = rt.type_id
        ORDER BY rt.type_name, r.room_number
    """)
    all_rooms = cur.fetchall()

    # Check which rooms are already booked for these dates
    cur.execute("""
        SELECT DISTINCT room_id FROM bookings
        WHERE status = 'confirmed'
          AND check_in < %s
          AND check_out > %s
    """, (check_out, check_in))
    booked_ids = {row['room_id'] for row in cur.fetchall()}

    cur.close()
    conn.close()

    # Attach price and availability to each room
    for room in all_rooms:
        room['date_price'] = float(room['current_price'])
        room['date_booked'] = room['room_id'] in booked_ids
        room['bookable'] = room['status'] == 'available' and not room['date_booked']
        
        # Calculate the multiplier so the HTML template can show demand tags
        room['multiplier'] = room['date_price'] / float(room['base_price']) if room['base_price'] else 1.0

    return render_template('user/rooms.html',
        rooms=all_rooms,
        check_in=check_in,
        check_out=check_out
    )

@user_bp.route('/book', methods=['GET', 'POST'])
@login_required
def book():
    if request.method == 'POST':
        room_id   = request.form.get('room_id')
        check_in  = request.form.get('check_in')
        check_out = request.form.get('check_out')

        conn = get_conn()
        cur = conn.cursor()
        # The 'book_room' procedure in schema.sql handles recalculation internally
        cur.callproc('book_room', [
            session['user_id'],
            int(room_id),
            check_in,
            check_out,
            0, '' # OUT parameters for booking_id and message
        ])
        conn.commit()
        
        # Retrieve OUT parameters (index 4 and 5 correspond to booking_id and message)
        cur.execute("SELECT @_book_room_4, @_book_room_5")
        result = cur.fetchone()
        booking_id = result[0]
        message    = result[1]
        cur.close()
        conn.close()

        flash(message)
        if booking_id and int(booking_id) > 0:
            return redirect(url_for('user.my_bookings'))
        return redirect(url_for('user.rooms', check_in=check_in, check_out=check_out))

    # GET — Show Booking Confirmation Page
    room_id   = request.args.get('room_id')
    check_in  = request.args.get('check_in')
    check_out = request.args.get('check_out')

    if not all([room_id, check_in, check_out]):
        return redirect(url_for('user.select_dates'))

    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    # Fetch room details, current price, and base price
    cur.execute("""
        SELECT r.room_id, r.room_number, r.current_price, r.floor_no,
               rt.type_name, rt.base_price
        FROM rooms r
        JOIN room_types rt ON r.type_id = rt.type_id
        WHERE r.room_id = %s
    """, (room_id,))
    room = cur.fetchone()
    cur.close()
    conn.close()

    if not room:
        flash('Room not found')
        return redirect(url_for('user.select_dates'))

    # Prepare data for the template
    room['date_price'] = float(room['current_price'])
    room['multiplier'] = room['date_price'] / float(room['base_price']) if room['base_price'] else 1.0

    # Calculate stay duration
    nights = (datetime.strptime(check_out, '%Y-%m-%d') - datetime.strptime(check_in, '%Y-%m-%d')).days
    total = room['date_price'] * nights

    return render_template('user/book.html',
        room=room,
        check_in=check_in,
        check_out=check_out,
        nights=nights,
        total=total
    )

@user_bp.route('/my_bookings')
@login_required
def my_bookings():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT b.booking_id, r.room_number, rt.type_name,
               b.check_in, b.check_out, b.total_amount,
               b.status as booking_status, b.booked_at,
               p.status as payment_status, p.payment_id
        FROM bookings b
        JOIN rooms r  ON b.room_id  = r.room_id
        JOIN room_types rt ON r.type_id = rt.type_id
        LEFT JOIN payments p ON b.booking_id = p.booking_id
        WHERE b.user_id = %s
        ORDER BY b.booked_at DESC
    """, (session['user_id'],))
    bookings = cur.fetchall()
    cur.close()
    conn.close()
    return render_template('user/my_bookings.html', bookings=bookings)

@user_bp.route('/cancel', methods=['POST'])
@login_required
def cancel():
    booking_id = request.form.get('booking_id')
    conn = get_conn()
    cur = conn.cursor()
    cur.callproc('cancel_booking', [int(booking_id), session['user_id'], ''])
    conn.commit()
    cur.execute("SELECT @_cancel_booking_2")
    flash(cur.fetchone()[0])
    cur.close()
    conn.close()
    return redirect(url_for('user.my_bookings'))

@user_bp.route('/pay', methods=['POST'])
@login_required
def pay():
    payment_id = request.form.get('payment_id')
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        UPDATE payments p
        JOIN bookings b ON p.booking_id = b.booking_id
        SET p.status = 'paid', p.paid_at = NOW()
        WHERE p.payment_id = %s AND b.user_id = %s AND p.status = 'pending'
    """, (payment_id, session['user_id']))
    affected = cur.rowcount
    conn.commit()
    cur.close()
    conn.close()
    flash('Payment successful' if affected > 0 else 'Payment failed')
    return redirect(url_for('user.my_bookings'))