-- Canonical Hotel Reservation System schema (ER-01) for SQL Server.
-- Idempotent: creates tables only when missing. Does not drop operational data.

IF OBJECT_ID(N'dbo.RoomType', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.RoomType (
        room_type_id BIGINT IDENTITY(1,1) NOT NULL,
        name VARCHAR(120) NOT NULL,
        description VARCHAR(500) NOT NULL,
        capacity INT NOT NULL,
        base_rate DECIMAL(12,2) NOT NULL,
        CONSTRAINT PK_RoomType PRIMARY KEY (room_type_id),
        CONSTRAINT ck_roomtype_capacity CHECK (capacity >= 1),
        CONSTRAINT ck_roomtype_base_rate CHECK (base_rate >= 0)
    );
END

IF OBJECT_ID(N'dbo.Room', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Room (
        room_id BIGINT IDENTITY(1,1) NOT NULL,
        room_type_id BIGINT NOT NULL,
        room_number VARCHAR(20) NOT NULL,
        floor INT NOT NULL,
        room_status VARCHAR(32) NOT NULL,
        CONSTRAINT PK_Room PRIMARY KEY (room_id),
        CONSTRAINT uk_room_number UNIQUE (room_number),
        CONSTRAINT fk_room_roomtype FOREIGN KEY (room_type_id) REFERENCES dbo.RoomType (room_type_id),
        CONSTRAINT ck_room_status CHECK (room_status IN ('AVAILABLE','OCCUPIED','MAINTENANCE','OUT_OF_SERVICE'))
    );
END

IF OBJECT_ID(N'dbo.RatePlan', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.RatePlan (
        rate_plan_id BIGINT IDENTITY(1,1) NOT NULL,
        room_type_id BIGINT NOT NULL,
        name VARCHAR(120) NOT NULL,
        description VARCHAR(500) NOT NULL,
        discount_percentage DECIMAL(5,2) NOT NULL,
        CONSTRAINT PK_RatePlan PRIMARY KEY (rate_plan_id),
        CONSTRAINT fk_rateplan_roomtype FOREIGN KEY (room_type_id) REFERENCES dbo.RoomType (room_type_id),
        CONSTRAINT ck_rateplan_discount CHECK (discount_percentage >= 0 AND discount_percentage <= 100)
    );
END

IF OBJECT_ID(N'dbo.SeasonalRate', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.SeasonalRate (
        seasonal_rate_id BIGINT IDENTITY(1,1) NOT NULL,
        room_type_id BIGINT NOT NULL,
        start_date DATE NOT NULL,
        end_date DATE NOT NULL,
        rate_multiplier DECIMAL(8,4) NOT NULL,
        CONSTRAINT PK_SeasonalRate PRIMARY KEY (seasonal_rate_id),
        CONSTRAINT fk_seasonal_roomtype FOREIGN KEY (room_type_id) REFERENCES dbo.RoomType (room_type_id),
        CONSTRAINT ck_seasonal_dates CHECK (end_date >= start_date),
        CONSTRAINT ck_seasonal_multiplier CHECK (rate_multiplier > 0)
    );
END

IF OBJECT_ID(N'dbo.Guest', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Guest (
        guest_id BIGINT IDENTITY(1,1) NOT NULL,
        first_name VARCHAR(80) NOT NULL,
        last_name VARCHAR(80) NOT NULL,
        email VARCHAR(160) NOT NULL,
        phone VARCHAR(40) NOT NULL,
        address VARCHAR(250) NOT NULL,
        CONSTRAINT PK_Guest PRIMARY KEY (guest_id)
    );
END

IF OBJECT_ID(N'dbo.Reservation', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Reservation (
        reservation_id BIGINT IDENTITY(1,1) NOT NULL,
        guest_id BIGINT NOT NULL,
        room_id BIGINT NOT NULL,
        rate_plan_id BIGINT NOT NULL,
        check_in_date DATE NOT NULL,
        check_out_date DATE NOT NULL,
        booking_status VARCHAR(32) NOT NULL,
        nightly_rate DECIMAL(12,2) NOT NULL,
        total_amount DECIMAL(12,2) NOT NULL,
        version INT NOT NULL,
        CONSTRAINT PK_Reservation PRIMARY KEY (reservation_id),
        CONSTRAINT fk_res_guest FOREIGN KEY (guest_id) REFERENCES dbo.Guest (guest_id),
        CONSTRAINT fk_res_room FOREIGN KEY (room_id) REFERENCES dbo.Room (room_id),
        CONSTRAINT fk_res_rateplan FOREIGN KEY (rate_plan_id) REFERENCES dbo.RatePlan (rate_plan_id),
        CONSTRAINT ck_res_dates CHECK (check_out_date > check_in_date),
        CONSTRAINT ck_res_status CHECK (booking_status IN ('PENDING','CONFIRMED','CHECKED_IN','CHECKED_OUT','CANCELLED')),
        CONSTRAINT ck_res_version CHECK (version >= 0)
    );
END

IF OBJECT_ID(N'dbo.Invoice', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Invoice (
        invoice_id BIGINT IDENTITY(1,1) NOT NULL,
        reservation_id BIGINT NOT NULL,
        invoice_date DATE NOT NULL,
        subtotal DECIMAL(12,2) NOT NULL,
        tax_amount DECIMAL(12,2) NOT NULL,
        total_amount DECIMAL(12,2) NOT NULL,
        invoice_status VARCHAR(32) NOT NULL,
        CONSTRAINT PK_Invoice PRIMARY KEY (invoice_id),
        CONSTRAINT uk_invoice_reservation UNIQUE (reservation_id),
        CONSTRAINT fk_inv_res FOREIGN KEY (reservation_id) REFERENCES dbo.Reservation (reservation_id),
        CONSTRAINT ck_inv_status CHECK (invoice_status IN ('UNPAID','PARTIALLY_PAID','PAID','CANCELLED'))
    );
END

IF OBJECT_ID(N'dbo.InvoiceLineItem', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.InvoiceLineItem (
        invoice_line_item_id BIGINT IDENTITY(1,1) NOT NULL,
        invoice_id BIGINT NOT NULL,
        description VARCHAR(250) NOT NULL,
        quantity INT NOT NULL,
        unit_price DECIMAL(12,2) NOT NULL,
        amount DECIMAL(12,2) NOT NULL,
        CONSTRAINT PK_InvoiceLineItem PRIMARY KEY (invoice_line_item_id),
        CONSTRAINT fk_line_invoice FOREIGN KEY (invoice_id) REFERENCES dbo.Invoice (invoice_id),
        CONSTRAINT ck_line_qty CHECK (quantity >= 1)
    );
END

IF OBJECT_ID(N'dbo.Payment', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Payment (
        payment_id BIGINT IDENTITY(1,1) NOT NULL,
        invoice_id BIGINT NOT NULL,
        amount DECIMAL(12,2) NOT NULL,
        payment_method VARCHAR(40) NOT NULL,
        payment_status VARCHAR(32) NOT NULL,
        payment_date DATETIME NOT NULL,
        transaction_reference VARCHAR(80) NOT NULL,
        CONSTRAINT PK_Payment PRIMARY KEY (payment_id),
        CONSTRAINT fk_pay_invoice FOREIGN KEY (invoice_id) REFERENCES dbo.Invoice (invoice_id),
        CONSTRAINT ck_pay_amount CHECK (amount > 0),
        CONSTRAINT ck_pay_status CHECK (payment_status IN ('PENDING','SUCCESSFUL','FAILED','REFUNDED'))
    );
END

IF OBJECT_ID(N'dbo.[User]', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[User] (
        user_id BIGINT IDENTITY(1,1) NOT NULL,
        username VARCHAR(80) NOT NULL,
        password_hash VARCHAR(128) NOT NULL,
        display_name VARCHAR(120) NOT NULL,
        user_role VARCHAR(32) NOT NULL,
        active BIT NOT NULL,
        CONSTRAINT PK_User PRIMARY KEY (user_id),
        CONSTRAINT uk_user_username UNIQUE (username),
        CONSTRAINT ck_user_role CHECK (user_role IN ('ADMIN','MANAGER','USER'))
    );
END

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_reservation_room_status' AND object_id = OBJECT_ID('dbo.Reservation'))
BEGIN
    CREATE INDEX ix_reservation_room_status ON dbo.Reservation (room_id, booking_status, check_in_date, check_out_date);
END
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_room_type_status' AND object_id = OBJECT_ID('dbo.Room'))
BEGIN
    CREATE INDEX ix_room_type_status ON dbo.Room (room_type_id, room_status);
END
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_seasonal_room_type' AND object_id = OBJECT_ID('dbo.SeasonalRate'))
BEGIN
    CREATE INDEX ix_seasonal_room_type ON dbo.SeasonalRate (room_type_id, start_date, end_date);
END
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_payment_invoice_status' AND object_id = OBJECT_ID('dbo.Payment'))
BEGIN
    CREATE INDEX ix_payment_invoice_status ON dbo.Payment (invoice_id, payment_status);
END
