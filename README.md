# Hotel Booking System v2 — Dual Login (User + Admin) with Matplotlib Dashboard

## Folder Structure

```
hotel_v2/
├── app.py
├── user_routes.py
├── admin_routes.py
├── db.py
├── requirements.txt
├── schema.sql
├── static/
│   └── style.css
└── templates/
    ├── login.html          ← shared login page
    ├── user/
    │   ├── rooms.html
    │   ├── book.html
    │   └── my_bookings.html
    └── admin/
        ├── dashboard.html  ← matplotlib charts embedded here
        ├── bookings.html
        ├── rooms.html
        ├── room_types.html
        ├── users.html
        └── pricing_log.html
```

---

## Setup

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Load schema into MySQL
```bash
mysql -u root -p < schema.sql
```

### 3. Edit db.py with your MySQL password
```python
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': 'YOUR_PASSWORD',
    'database': 'hotel_db',
    'port': 3306,
}
```

### 4. Run the app
```bash
python app.py
```

Visit: http://localhost:5000

---

## Login Accounts

| Username | Password  | Role  |
|----------|-----------|-------|
| admin    | admin123  | Admin |
| alice    | pass123   | User  |
| bob      | pass123   | User  |
| charlie  | pass123   | User  |

Both roles use the same login page at `/login`.
Admin accounts are automatically redirected to `/admin/dashboard`.
User accounts go to `/rooms`.

---

## User Features

- View all available rooms with current dynamic prices
- Book a room (select check-in / check-out)
- View own bookings
- Simulate payment (mark as paid)
- Cancel own bookings

## Admin Features

### Dashboard (`/admin/dashboard`)
- 8 stat cards: total rooms, booked rooms, occupancy %, active bookings, bookings today, revenue collected, revenue pending, total users
- 4 matplotlib charts rendered as PNG images:
  - Room Occupancy by Type (grouped bar chart)
  - Revenue by Room Type (grouped bar chart — paid vs pending)
  - Bookings Trend last 7 days (line chart)
  - Payment Distribution (pie chart)
- Occupancy summary table
- Last 10 bookings table

### Bookings (`/admin/bookings`)
- View all bookings across all users
- Filter by confirmed / cancelled
- Admin cancel any booking
- Mark payment as paid
- Mark payment as refunded

### Rooms (`/admin/rooms`)
- View all rooms with current vs base price
- Override price manually (logs to pricing_logs)
- Toggle room to maintenance / available
- Delete room (only if not booked)
- Add new room
- Trigger price recalculation for any room

### Room Types (`/admin/room_types`)
- View all room types
- Edit base price and total room count
- Add new room type

### Users (`/admin/users`)
- View all users with booking count
- Add new user (user or admin)
- Enable / disable user account
- Reset user password

### Pricing Log (`/admin/pricing_log`)
- Full history of all price changes
- Shows old price, new price, change delta, reason, timestamp

---

## How Dynamic Pricing Works

All pricing logic lives entirely in MySQL stored procedures and triggers. Python never calculates a price.

**Trigger flow:**
1. User books a room → `after_booking_insert` trigger fires → calls `recalculate_price(room_id)`
2. User cancels → `after_booking_cancel` trigger fires → calls `recalculate_price(room_id)`

**`recalculate_price` procedure logic:**
- Counts confirmed bookings for the room type → calculates occupancy %
- Sets base multiplier by occupancy band (1.0x / 1.1x / 1.3x / 1.5x)
- Adds demand boost if recent bookings in last 24h (+0.05 or +0.15)
- Subtracts cancellation penalty if many cancellations in last 7 days (-0.10)
- Clamps multiplier between 0.8x and 2.0x
- Updates `rooms.current_price` and writes to `pricing_logs`

**View:** Python always reads from `available_rooms_view` — never the raw table.
