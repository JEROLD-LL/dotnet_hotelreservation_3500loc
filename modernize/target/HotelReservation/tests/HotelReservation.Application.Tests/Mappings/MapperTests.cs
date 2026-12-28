using HotelReservation.Application.Mappings;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.Mappings;

public sealed class MapperTests
{
    [Fact]
    public void GuestMapper_ToDto_CopiesAllFields()
    {
        var dto = GuestMapper.ToDto(new Guest { GuestId = 1, FirstName = "Ada", LastName = "Lovelace", Email = "a@b.c", Phone = "123", Address = "Street 1" });

        Assert.Equal((1L, "Ada", "Lovelace", "a@b.c", "123", "Street 1"),
            (dto.GuestId, dto.FirstName, dto.LastName, dto.Email, dto.Phone, dto.Address));
    }

    [Fact]
    public void GuestMapper_ToDto_Null_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => GuestMapper.ToDto(null!));
    }

    [Fact]
    public void RoomTypeMapper_ToDto_CopiesAllFields()
    {
        var dto = RoomTypeMapper.ToDto(new RoomType { RoomTypeId = 2, Name = "Suite", Description = "Big", Capacity = 4, BaseRate = 250.5m });

        Assert.Equal((2L, "Suite", "Big", 4, 250.5m), (dto.RoomTypeId, dto.Name, dto.Description, dto.Capacity, dto.BaseRate));
    }

    [Fact]
    public void RoomMapper_ToDto_ParsesStatusCode()
    {
        var dto = RoomMapper.ToDto(new Room { RoomId = 3, RoomNumber = "301", Floor = 3, RoomStatusCode = "MAINTENANCE" });

        Assert.Equal(3, dto.RoomId);
        Assert.Equal("301", dto.RoomNumber);
        Assert.Equal(3, dto.Floor);
        Assert.Equal(RoomStatus.MAINTENANCE, dto.RoomStatus);
    }

    [Fact]
    public void RoomMapper_ToDto_EmptyStatusCode_Throws()
    {
        Assert.Throws<ArgumentException>(() => RoomMapper.ToDto(new Room()));
    }

    [Fact]
    public void RatePlanMapper_ToDto_IncludesRoomType()
    {
        var dto = RatePlanMapper.ToDto(new RatePlan
        {
            RatePlanId = 4, RoomTypeId = 2, Name = "Promo", Description = "d", DiscountPercentage = 15m,
            RoomType = new RoomType { RoomTypeId = 2, Name = "Suite" },
        });

        Assert.Equal(4, dto.RatePlanId);
        Assert.Equal(15m, dto.DiscountPercentage);
        Assert.Equal("Suite", dto.RoomType.Name);
    }

    [Fact]
    public void InvoiceMapper_ToDto_ConvertsDateAndStatus()
    {
        var dto = InvoiceMapper.ToDto(new Invoice
        {
            InvoiceId = 5, ReservationId = 6, InvoiceDate = new DateTime(2025, 6, 13, 18, 30, 0),
            Subtotal = 100m, TaxAmount = 10m, TotalAmount = 110m, InvoiceStatusCode = "PAID",
        });

        Assert.Equal(new DateOnly(2025, 6, 13), dto.InvoiceDate);
        Assert.Equal((5L, 6L, 100m, 10m, 110m, "PAID"),
            (dto.InvoiceId, dto.ReservationId, dto.Subtotal, dto.TaxAmount, dto.TotalAmount, dto.InvoiceStatusCode));
    }

    [Fact]
    public void InvoiceLineItemMapper_ToDto_CopiesAllFields()
    {
        var dto = InvoiceLineItemMapper.ToDto(new InvoiceLineItem { InvoiceLineItemId = 1, InvoiceId = 2, Description = "Room", Quantity = 3, UnitPrice = 10m, Amount = 30m });

        Assert.Equal((1L, 2L, "Room", 3, 10m, 30m), (dto.InvoiceLineItemId, dto.InvoiceId, dto.Description, dto.Quantity, dto.UnitPrice, dto.Amount));
    }

    [Fact]
    public void PaymentMapper_ToDto_CopiesAllFields()
    {
        var date = new DateTime(2025, 6, 13, 10, 0, 0);

        var dto = PaymentMapper.ToDto(new Payment
        {
            PaymentId = 1, InvoiceId = 2, Amount = 9.99m, PaymentMethod = "CARD", PaymentStatusCode = "SUCCESSFUL",
            PaymentDate = date, TransactionReference = "PAY-1",
        });

        Assert.Equal((1L, 2L, 9.99m, "CARD", "SUCCESSFUL", date, "PAY-1"),
            (dto.PaymentId, dto.InvoiceId, dto.Amount, dto.PaymentMethod, dto.PaymentStatusCode, dto.PaymentDate, dto.TransactionReference));
    }

    [Fact]
    public void Mappers_NullEntity_Throw()
    {
        Assert.Throws<ArgumentNullException>(() => RoomTypeMapper.ToDto(null!));
        Assert.Throws<ArgumentNullException>(() => RoomMapper.ToDto(null!));
        Assert.Throws<ArgumentNullException>(() => RatePlanMapper.ToDto(null!));
        Assert.Throws<ArgumentNullException>(() => InvoiceMapper.ToDto(null!));
        Assert.Throws<ArgumentNullException>(() => InvoiceLineItemMapper.ToDto(null!));
        Assert.Throws<ArgumentNullException>(() => PaymentMapper.ToDto(null!));
    }

    private static Reservation SampleReservation() => new()
    {
        ReservationId = 10,
        BookingStatusCode = "CONFIRMED",
        CheckInDate = new DateTime(2025, 6, 10),
        CheckOutDate = new DateTime(2025, 6, 13),
        NightlyRate = 100m,
        TotalAmount = 300m,
        Version = 4,
        Guest = new Guest { GuestId = 1 },
        Room = new Room { RoomId = 2, RoomNumber = "201", RoomStatusCode = "OCCUPIED" },
        RatePlan = new RatePlan { RatePlanId = 3 },
    };

    [Fact]
    public void ToSummaryDto_Reservation_FlattensIdentifiersAndStatus()
    {
        var dto = ApplicationMappingProfile.ToSummaryDto(SampleReservation());

        Assert.Equal((10L, 1L, 2L, 3L), (dto.ReservationId, dto.GuestId, dto.RoomId, dto.RatePlanId));
        Assert.Equal("CONFIRMED", dto.BookingStatusCode);
        Assert.Equal("CONFIRMED", dto.BookingStatus);
        Assert.Equal(new DateOnly(2025, 6, 10), dto.CheckInDate);
        Assert.Equal(new DateOnly(2025, 6, 13), dto.CheckOutDate);
        Assert.Equal((100m, 300m, 4), (dto.NightlyRate, dto.TotalAmount, dto.Version));
    }

    [Fact]
    public void ToDetailDto_NullInvoice_LeavesInvoiceNull()
    {
        var dto = ApplicationMappingProfile.ToDetailDto(SampleReservation(), null);

        Assert.Null(dto.Invoice);
        Assert.Equal(RoomStatus.OCCUPIED, dto.Room.RoomStatus);
    }

    [Fact]
    public void ToDetailDto_WithInvoice_MapsInvoice()
    {
        var dto = ApplicationMappingProfile.ToDetailDto(SampleReservation(), new Invoice { InvoiceId = 8, InvoiceStatusCode = "UNPAID" });

        Assert.Equal(8, dto.Invoice!.InvoiceId);
    }

    [Fact]
    public void ToDto_Reservation_ReturnsParsedBookingStatus()
    {
        Assert.Equal(BookingStatus.CONFIRMED, ApplicationMappingProfile.ToDto(SampleReservation()).BookingStatus);
    }

    [Fact]
    public void ToDto_SeasonalRateWithoutRoomType_LeavesRoomTypeNull()
    {
        var dto = ApplicationMappingProfile.ToDto(new SeasonalRate
        {
            SeasonalRateId = 1, RoomTypeId = 2, StartDate = new DateTime(2025, 7, 1), EndDate = new DateTime(2025, 7, 31), RateMultiplier = 1.5m,
        });

        Assert.Null(dto.RoomType);
        Assert.Equal(1.5m, dto.RateMultiplier);
    }

    [Fact]
    public void ToDto_SeasonalRateWithRoomType_MapsRoomType()
    {
        var dto = ApplicationMappingProfile.ToDto(new SeasonalRate { RoomType = new RoomType { RoomTypeId = 2, Name = "Suite" } });

        Assert.Equal("Suite", dto.RoomType!.Name);
    }

    [Fact]
    public void MappingProfile_NullInputs_Throw()
    {
        Assert.Throws<ArgumentNullException>(() => ApplicationMappingProfile.ToDto((SeasonalRate)null!));
        Assert.Throws<ArgumentNullException>(() => ApplicationMappingProfile.ToDto((Reservation)null!));
        Assert.Throws<ArgumentNullException>(() => ApplicationMappingProfile.ToDetailDto(null!, null));
        Assert.Throws<ArgumentNullException>(() => ApplicationMappingProfile.ToSummaryDto(null!));
    }

    // ---- InvoiceMapper.ToCheckOutDto

    private static Invoice SampleCheckOutInvoice()
    {
        var reservation = SampleReservation();
        reservation.BookingStatusCode = "CHECKED_OUT";
        var invoice = new Invoice
        {
            InvoiceId = 77, ReservationId = 10, InvoiceDate = new DateTime(2025, 6, 13, 14, 0, 0),
            Subtotal = 300m, TaxAmount = 30m, TotalAmount = 330m, InvoiceStatusCode = "UNPAID",
            Reservation = reservation,
        };
        invoice.AddLineItem(new InvoiceLineItem { InvoiceLineItemId = 1, InvoiceId = 77, Description = "Night 2025-06-10", Quantity = 1, UnitPrice = 100m, Amount = 100m });
        invoice.AddLineItem(new InvoiceLineItem { InvoiceLineItemId = 2, InvoiceId = 77, Description = "Tax", Quantity = 1, UnitPrice = 30m, Amount = 30m });
        return invoice;
    }

    [Fact]
    public void ToCheckOutDto_MapsHeaderLineItemsAndReservation()
    {
        var dto = InvoiceMapper.ToCheckOutDto(SampleCheckOutInvoice());

        Assert.Equal((77L, 10L), (dto.InvoiceId, dto.ReservationId));
        Assert.Equal(new DateOnly(2025, 6, 13), dto.InvoiceDate);
        Assert.Equal((300m, 30m, 330m, "UNPAID"), (dto.Subtotal, dto.TaxAmount, dto.TotalAmount, dto.InvoiceStatus));
        Assert.Equal(new[] { "Night 2025-06-10", "Tax" }, dto.LineItems.Select(l => l.Description));
        Assert.Equal(new[] { 100m, 30m }, dto.LineItems.Select(l => l.Amount));
        Assert.Empty(dto.Payments);
        Assert.Equal(10, dto.Reservation.ReservationId);
        Assert.Equal("CHECKED_OUT", dto.Reservation.BookingStatusCode);
    }

    [Fact]
    public void ToCheckOutDto_WithPayments_MapsPayments()
    {
        var invoice = SampleCheckOutInvoice();
        invoice.Payments.Add(new Payment { PaymentId = 5, InvoiceId = 77, Amount = 10m, PaymentMethod = "CASH", PaymentStatusCode = "SUCCESSFUL", TransactionReference = "PAY-1" });

        var dto = InvoiceMapper.ToCheckOutDto(invoice);

        var payment = Assert.Single(dto.Payments);
        Assert.Equal((5L, 77L, 10m, "CASH"), (payment.PaymentId, payment.InvoiceId, payment.Amount, payment.PaymentMethod));
    }

    [Fact]
    public void ToCheckOutDto_NullInvoice_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => InvoiceMapper.ToCheckOutDto(null!));
    }

    [Fact]
    public void ToCheckOutDto_ReservationNotLoaded_ThrowsInvalidOperation()
    {
        var invoice = SampleCheckOutInvoice();
        invoice.Reservation = null;

        var ex = Assert.Throws<InvalidOperationException>(() => InvoiceMapper.ToCheckOutDto(invoice));

        Assert.Equal("Invoice reservation must be loaded before mapping the check-out invoice.", ex.Message);
    }
}
