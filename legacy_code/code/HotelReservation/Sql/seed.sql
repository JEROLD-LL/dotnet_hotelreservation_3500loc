-- Demo staff (SHA-256 hex of admin123 / manager123 / user123) and bootstrap inventory.

IF NOT EXISTS (SELECT 1 FROM dbo.[User] WHERE username = 'admin')
BEGIN
    INSERT INTO dbo.[User] (username, password_hash, display_name, user_role, active) VALUES
    ('admin', '240be518fabd2724ddb6f04eeb1da5967448d7e831c08c8fa822809f74c720a9', 'Hotel Admin', 'ADMIN', 1),
    ('manager', '866485796cfa8d7c0cf7111640205b83076433547577511d81f8030ae99ecea5', 'Revenue Manager', 'MANAGER', 1),
    ('user', 'e606e38b0d8c19b24cf0ee3808183162ea7cd63ff7912dbb22b5e803286b4446', 'Front Desk', 'USER', 1);
END

IF NOT EXISTS (SELECT 1 FROM dbo.RoomType)
BEGIN
    INSERT INTO dbo.RoomType (name, description, capacity, base_rate) VALUES
    ('Standard', 'One queen bed, city view', 2, 100.00),
    ('Deluxe', 'King bed, extra space', 2, 160.00),
    ('Suite', 'Living area plus bedroom', 4, 250.00);

    INSERT INTO dbo.Room (room_type_id, room_number, floor, room_status) VALUES
    (1, '101', 1, 'AVAILABLE'),
    (1, '102', 1, 'AVAILABLE'),
    (1, '103', 1, 'OCCUPIED'),
    (1, '104', 1, 'MAINTENANCE'),
    (2, '201', 2, 'AVAILABLE'),
    (2, '202', 2, 'AVAILABLE'),
    (3, '301', 3, 'AVAILABLE');

    INSERT INTO dbo.RatePlan (room_type_id, name, description, discount_percentage) VALUES
    (1, 'Rack Standard', 'No discount', 0.00),
    (1, 'Member Standard', 'Ten percent off', 10.00),
    (2, 'Rack Deluxe', 'No discount', 0.00),
    (3, 'Rack Suite', 'No discount', 0.00);

    INSERT INTO dbo.SeasonalRate (room_type_id, start_date, end_date, rate_multiplier) VALUES
    (1, '2026-12-20', '2026-12-31', 1.2500),
    (1, '2026-07-01', '2026-08-31', 1.1000),
    (2, '2026-12-20', '2026-12-31', 1.3000);

    INSERT INTO dbo.Guest (first_name, last_name, email, phone, address) VALUES
    ('Ada', 'Lovelace', 'ada@example.com', '555-0101', '12 Algorithm Lane'),
    ('Grace', 'Hopper', 'grace@example.com', '555-0102', '44 Compiler Ave'),
    ('Alan', 'Turing', 'alan@example.com', '555-0103', '7 Enigma Road');
END
