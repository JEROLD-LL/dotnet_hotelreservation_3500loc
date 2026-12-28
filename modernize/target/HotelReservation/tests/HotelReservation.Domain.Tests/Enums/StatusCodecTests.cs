using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Domain.Tests.Enums;

public sealed class StatusCodecTests
{
    [Theory]
    [InlineData("PENDING", BookingStatus.PENDING)]
    [InlineData("CONFIRMED", BookingStatus.CONFIRMED)]
    [InlineData("CHECKED_IN", BookingStatus.CHECKED_IN)]
    [InlineData("CHECKED_OUT", BookingStatus.CHECKED_OUT)]
    [InlineData("CANCELLED", BookingStatus.CANCELLED)]
    public void ParseBooking_KnownCode_ReturnsStatus(string code, BookingStatus expected)
    {
        Assert.Equal(expected, StatusCodec.ParseBooking(code));
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    public void ParseBooking_NullOrEmpty_ThrowsRequired(string? code)
    {
        var ex = Assert.Throws<ArgumentException>(() => StatusCodec.ParseBooking(code!));
        Assert.Equal("booking_status is required", ex.Message);
    }

    [Theory]
    [InlineData("pending")]
    [InlineData("UNKNOWN")]
    public void ParseBooking_UnknownOrWrongCase_ThrowsArgumentException(string code)
    {
        Assert.Throws<ArgumentException>(() => StatusCodec.ParseBooking(code));
    }

    [Theory]
    [InlineData("AVAILABLE", RoomStatus.AVAILABLE)]
    [InlineData("OCCUPIED", RoomStatus.OCCUPIED)]
    [InlineData("MAINTENANCE", RoomStatus.MAINTENANCE)]
    [InlineData("OUT_OF_SERVICE", RoomStatus.OUT_OF_SERVICE)]
    public void ParseRoom_KnownCode_ReturnsStatus(string code, RoomStatus expected)
    {
        Assert.Equal(expected, StatusCodec.ParseRoom(code));
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    public void ParseRoom_NullOrEmpty_ThrowsRequired(string? code)
    {
        var ex = Assert.Throws<ArgumentException>(() => StatusCodec.ParseRoom(code!));
        Assert.Equal("room_status is required", ex.Message);
    }

    [Fact]
    public void ParseRoom_UnknownCode_ThrowsArgumentException()
    {
        Assert.Throws<ArgumentException>(() => StatusCodec.ParseRoom("BROKEN"));
    }

    [Theory]
    [InlineData("PENDING", PaymentStatus.PENDING)]
    [InlineData("SUCCESSFUL", PaymentStatus.SUCCESSFUL)]
    [InlineData("FAILED", PaymentStatus.FAILED)]
    [InlineData("REFUNDED", PaymentStatus.REFUNDED)]
    public void ParsePayment_KnownCode_ReturnsStatus(string code, PaymentStatus expected)
    {
        Assert.Equal(expected, StatusCodec.ParsePayment(code));
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    public void ParsePayment_NullOrEmpty_ThrowsRequired(string? code)
    {
        var ex = Assert.Throws<ArgumentException>(() => StatusCodec.ParsePayment(code!));
        Assert.Equal("payment_status is required", ex.Message);
    }

    [Theory]
    [InlineData("UNPAID", InvoiceStatus.UNPAID)]
    [InlineData("PARTIALLY_PAID", InvoiceStatus.PARTIALLY_PAID)]
    [InlineData("PAID", InvoiceStatus.PAID)]
    [InlineData("CANCELLED", InvoiceStatus.CANCELLED)]
    public void ParseInvoice_KnownCode_ReturnsStatus(string code, InvoiceStatus expected)
    {
        Assert.Equal(expected, StatusCodec.ParseInvoice(code));
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    public void ParseInvoice_NullOrEmpty_ThrowsRequired(string? code)
    {
        var ex = Assert.Throws<ArgumentException>(() => StatusCodec.ParseInvoice(code!));
        Assert.Equal("invoice_status is required", ex.Message);
    }

    [Fact]
    public void ParseInvoice_LowerCase_ThrowsBecauseMatchingIsCaseSensitive()
    {
        Assert.Throws<ArgumentException>(() => StatusCodec.ParseInvoice("paid"));
    }

    [Theory]
    [InlineData("ADMIN", UserRole.ADMIN)]
    [InlineData("MANAGER", UserRole.MANAGER)]
    [InlineData("USER", UserRole.USER)]
    public void ParseRole_KnownCode_ReturnsRole(string code, UserRole expected)
    {
        Assert.Equal(expected, StatusCodec.ParseRole(code));
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    public void ParseRole_NullOrEmpty_ThrowsRequired(string? code)
    {
        var ex = Assert.Throws<ArgumentException>(() => StatusCodec.ParseRole(code!));
        Assert.Equal("user_role is required", ex.Message);
    }

    [Fact]
    public void Code_EveryBookingStatus_RoundTripsThroughParse()
    {
        foreach (var status in Enum.GetValues<BookingStatus>())
        {
            Assert.Equal(status, StatusCodec.ParseBooking(StatusCodec.Code(status)));
        }
    }

    [Fact]
    public void Code_EveryRoomStatus_RoundTripsThroughParse()
    {
        foreach (var status in Enum.GetValues<RoomStatus>())
        {
            Assert.Equal(status, StatusCodec.ParseRoom(StatusCodec.Code(status)));
        }
    }

    [Fact]
    public void Code_EveryInvoiceStatus_RoundTripsThroughParse()
    {
        foreach (var status in Enum.GetValues<InvoiceStatus>())
        {
            Assert.Equal(status, StatusCodec.ParseInvoice(StatusCodec.Code(status)));
        }
    }

    [Fact]
    public void Code_EveryPaymentStatus_RoundTripsThroughParse()
    {
        foreach (var status in Enum.GetValues<PaymentStatus>())
        {
            Assert.Equal(status, StatusCodec.ParsePayment(StatusCodec.Code(status)));
        }
    }

    [Fact]
    public void Code_EveryUserRole_RoundTripsThroughParse()
    {
        foreach (var role in Enum.GetValues<UserRole>())
        {
            Assert.Equal(role, StatusCodec.ParseRole(StatusCodec.Code(role)));
        }
    }

    [Fact]
    public void Code_MultiWordStatus_UsesUnderscoredMemberName()
    {
        Assert.Equal("CHECKED_IN", StatusCodec.Code(BookingStatus.CHECKED_IN));
        Assert.Equal("OUT_OF_SERVICE", StatusCodec.Code(RoomStatus.OUT_OF_SERVICE));
        Assert.Equal("PARTIALLY_PAID", StatusCodec.Code(InvoiceStatus.PARTIALLY_PAID));
    }
}
