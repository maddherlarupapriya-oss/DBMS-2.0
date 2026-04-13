-- ============================================================
-- Hotel Booking System v2 - Admin + User Dual Login
-- ============================================================

DROP DATABASE IF EXISTS hotel_db;
CREATE DATABASE hotel_db;
USE hotel_db;

CREATE TABLE IF NOT EXISTS users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(50) NOT NULL UNIQUE,
    password VARCHAR(100) NOT NULL,
    email VARCHAR(100),
    is_admin TINYINT(1) DEFAULT 0,
    is_active TINYINT(1) DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS room_types (
    type_id INT AUTO_INCREMENT PRIMARY KEY,
    type_name VARCHAR(50) NOT NULL,
    base_price DECIMAL(10,2) NOT NULL,
    total_rooms INT NOT NULL
);

CREATE TABLE IF NOT EXISTS rooms (
    room_id INT AUTO_INCREMENT PRIMARY KEY,
    room_number VARCHAR(10) NOT NULL UNIQUE,
    type_id INT NOT NULL,
    current_price DECIMAL(10,2) NOT NULL,
    status ENUM('available', 'booked', 'maintenance') DEFAULT 'available',
    floor_no INT,
    FOREIGN KEY (type_id) REFERENCES room_types(type_id)
);

CREATE TABLE IF NOT EXISTS bookings (
    booking_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    room_id INT NOT NULL,
    check_in DATE NOT NULL,
    check_out DATE NOT NULL,
    total_amount DECIMAL(10,2) NOT NULL,
    status ENUM('confirmed', 'cancelled') DEFAULT 'confirmed',
    booked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id),
    FOREIGN KEY (room_id) REFERENCES rooms(room_id)
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id INT AUTO_INCREMENT PRIMARY KEY,
    booking_id INT NOT NULL UNIQUE,
    amount DECIMAL(10,2) NOT NULL,
    status ENUM('pending', 'paid', 'refunded') DEFAULT 'pending',
    paid_at TIMESTAMP NULL,
    FOREIGN KEY (booking_id) REFERENCES bookings(booking_id)
);

CREATE TABLE IF NOT EXISTS pricing_logs (
    log_id INT AUTO_INCREMENT PRIMARY KEY,
    room_id INT NOT NULL,
    old_price DECIMAL(10,2),
    new_price DECIMAL(10,2),
    reason VARCHAR(200),
    changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (room_id) REFERENCES rooms(room_id)
);

-- ============================================================
-- VIEW
-- ============================================================

CREATE OR REPLACE VIEW available_rooms_view AS
SELECT
    r.room_id,
    r.room_number,
    rt.type_name,
    rt.type_id,
    r.floor_no,
    r.current_price,
    r.status,
    rt.base_price,
    rt.total_rooms,
    (SELECT COUNT(*) FROM bookings b
     WHERE b.room_id = r.room_id AND b.status = 'confirmed') AS active_bookings
FROM rooms r
JOIN room_types rt ON r.type_id = rt.type_id;

-- ============================================================
-- STORED PROCEDURES
-- ============================================================

DELIMITER $$

-- recalculate_price_by_type: recalculates and updates ALL rooms of a given type
-- called with a type_id so every room in the type gets the same new price
DROP PROCEDURE IF EXISTS recalculate_price_by_type$$
CREATE PROCEDURE recalculate_price_by_type(IN p_type_id INT)
BEGIN
    DECLARE v_base_price    DECIMAL(10,2);
    DECLARE v_total_rooms   INT;
    DECLARE v_booked_count  INT;
    DECLARE v_cancel_count  INT;
    DECLARE v_occupancy_rate DECIMAL(5,2);
    DECLARE v_new_price     DECIMAL(10,2);
    DECLARE v_multiplier    DECIMAL(5,2);
    DECLARE v_reason        VARCHAR(200);

    SELECT base_price, total_rooms INTO v_base_price, v_total_rooms
    FROM room_types WHERE type_id = p_type_id;

    -- confirmed bookings for this type right now
    SELECT COUNT(*) INTO v_booked_count
    FROM bookings b JOIN rooms r ON b.room_id = r.room_id
    WHERE r.type_id = p_type_id AND b.status = 'confirmed';

    -- cancellations in last 7 days for this type
    SELECT COUNT(*) INTO v_cancel_count
    FROM bookings b JOIN rooms r ON b.room_id = r.room_id
    WHERE r.type_id = p_type_id AND b.status = 'cancelled'
      AND b.booked_at >= NOW() - INTERVAL 7 DAY;

    IF v_total_rooms = 0 THEN
        SET v_occupancy_rate = 0;
    ELSE
        SET v_occupancy_rate = (v_booked_count / v_total_rooms) * 100;
    END IF;

    -- gentler multiplier steps: max +20% at full occupancy
    IF v_occupancy_rate >= 80 THEN
        SET v_multiplier = 1.20; SET v_reason = 'High occupancy (>=80%)';
    ELSEIF v_occupancy_rate >= 60 THEN
        SET v_multiplier = 1.12; SET v_reason = 'Medium-high occupancy (>=60%)';
    ELSEIF v_occupancy_rate >= 40 THEN
        SET v_multiplier = 1.06; SET v_reason = 'Medium occupancy (>=40%)';
    ELSE
        SET v_multiplier = 1.00; SET v_reason = 'Low occupancy (<40%)';
    END IF;

    -- high cancellations = low confidence, slight discount
    IF v_cancel_count >= 3 THEN
        SET v_multiplier = v_multiplier - 0.05;
        SET v_reason = CONCAT(v_reason, ' - high cancellations');
    END IF;

    -- clamp between 0.90 and 1.25 (never less than 90% or more than 125% of base)
    IF v_multiplier < 0.90 THEN SET v_multiplier = 0.90; END IF;
    IF v_multiplier > 1.25 THEN SET v_multiplier = 1.25; END IF;

    SET v_new_price = ROUND(v_base_price * v_multiplier, 2);

    -- update ALL available/booked rooms of this type to the same price
    -- log only rooms where price actually changed
    INSERT INTO pricing_logs (room_id, old_price, new_price, reason)
    SELECT room_id, current_price, v_new_price, v_reason
    FROM rooms
    WHERE type_id = p_type_id AND status != 'booked' AND current_price != v_new_price;

    -- only update rooms that are not currently booked
    UPDATE rooms SET current_price = v_new_price WHERE type_id = p_type_id AND status != 'booked';
END$$

-- recalculate_price kept as a wrapper for backward compat (trigger on cancel uses it)
DROP PROCEDURE IF EXISTS recalculate_price$$
CREATE PROCEDURE recalculate_price(IN p_room_id INT)
BEGIN
    DECLARE v_type_id INT;
    SELECT type_id INTO v_type_id FROM rooms WHERE room_id = p_room_id;
    CALL recalculate_price_by_type(v_type_id);
END$$

DROP PROCEDURE IF EXISTS book_room$$
CREATE PROCEDURE book_room(
    IN p_user_id INT, IN p_room_id INT,
    IN p_check_in DATE, IN p_check_out DATE,
    OUT p_booking_id INT, OUT p_message VARCHAR(200)
)
BEGIN
    DECLARE v_status  VARCHAR(20);
    DECLARE v_price   DECIMAL(10,2);
    DECLARE v_nights  INT;
    DECLARE v_total   DECIMAL(10,2);
    DECLARE v_type_id INT;

    SELECT status, current_price, type_id INTO v_status, v_price, v_type_id
    FROM rooms WHERE room_id = p_room_id;

    IF v_status != 'available' THEN
        SET p_booking_id = -1; SET p_message = 'Room is not available';
    ELSE
        SET v_nights = DATEDIFF(p_check_out, p_check_in);
        IF v_nights <= 0 THEN
            SET p_booking_id = -1; SET p_message = 'Invalid dates';
        ELSE
            -- charge exactly the price the user saw on the room card
            SET v_total = v_price * v_nights;
            INSERT INTO bookings (user_id, room_id, check_in, check_out, total_amount, status)
            VALUES (p_user_id, p_room_id, p_check_in, p_check_out, v_total, 'confirmed');
            SET p_booking_id = LAST_INSERT_ID();
            INSERT INTO payments (booking_id, amount, status) VALUES (p_booking_id, v_total, 'pending');
            UPDATE rooms SET status = 'booked' WHERE room_id = p_room_id;
            -- reprice ALL rooms of this type immediately so next visitor sees updated price
            CALL recalculate_price_by_type(v_type_id);
            SET p_message = 'Booking confirmed';
        END IF;
    END IF;
END$$

DROP PROCEDURE IF EXISTS cancel_booking$$
CREATE PROCEDURE cancel_booking(
    IN p_booking_id INT, IN p_user_id INT,
    OUT p_message VARCHAR(200)
)
BEGIN
    DECLARE v_room_id  INT;
    DECLARE v_bstatus  VARCHAR(20);
    DECLARE v_owner    INT;
    DECLARE v_type_id  INT;

    SELECT b.room_id, b.status, b.user_id, r.type_id
    INTO v_room_id, v_bstatus, v_owner, v_type_id
    FROM bookings b JOIN rooms r ON b.room_id = r.room_id
    WHERE b.booking_id = p_booking_id;

    IF v_owner != p_user_id THEN
        SET p_message = 'Not your booking';
    ELSEIF v_bstatus = 'cancelled' THEN
        SET p_message = 'Already cancelled';
    ELSE
        UPDATE bookings SET status = 'cancelled' WHERE booking_id = p_booking_id;
        UPDATE rooms SET status = 'available' WHERE room_id = v_room_id;
        UPDATE payments SET status = 'refunded' WHERE booking_id = p_booking_id;
        -- reprice all rooms of same type (occupancy just dropped)
        CALL recalculate_price_by_type(v_type_id);
        SET p_message = 'Booking cancelled';
    END IF;
END$$

DELIMITER ;

-- ============================================================
-- TRIGGERS
-- ============================================================

DELIMITER $$

-- after_booking_insert removed: price is recalculated inside book_room procedure BEFORE insert
-- so the user always pays the demand-adjusted price they saw on the room card

DROP TRIGGER IF EXISTS after_booking_cancel$$
CREATE TRIGGER after_booking_cancel
AFTER UPDATE ON bookings
FOR EACH ROW
BEGIN
    IF OLD.status = 'confirmed' AND NEW.status = 'cancelled' THEN
        CALL recalculate_price(NEW.room_id);
    END IF;
END$$

DELIMITER ;

-- ============================================================
-- SEED DATA
-- ============================================================

INSERT INTO users (username, password, email, is_admin, is_active) VALUES
('admin', 'admin123', 'admin@hotel.com', 1, 1),
('alice', 'pass123', 'alice@example.com', 0, 1),
('bob', 'pass123', 'bob@example.com', 0, 1),
('charlie', 'pass123', 'charlie@example.com', 0, 1);

INSERT INTO room_types (type_name, base_price, total_rooms) VALUES
('Standard', 2000.00, 5),
('Deluxe', 3500.00, 4),
('Suite', 6000.00, 3);

INSERT INTO rooms (room_number, type_id, current_price, floor_no) VALUES
('101', 1, 2000.00, 1), ('102', 1, 2000.00, 1), ('103', 1, 2000.00, 1),
('104', 1, 2000.00, 1), ('105', 1, 2000.00, 1),
('201', 2, 3500.00, 2), ('202', 2, 3500.00, 2),
('203', 2, 3500.00, 2), ('204', 2, 3500.00, 2),
('301', 3, 6000.00, 3), ('302', 3, 6000.00, 3), ('303', 3, 6000.00, 3);