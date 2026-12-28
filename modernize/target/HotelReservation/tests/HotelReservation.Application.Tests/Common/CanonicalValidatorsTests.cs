using HotelReservation.Application.Common.Validation;
using HotelReservation.Application.Exceptions;
using Xunit;

namespace HotelReservation.Application.Tests.Common;

public sealed class CanonicalValidatorsTests
{
    private static readonly DateTime CheckIn = new(2025, 6, 10);

    [Fact]
    public void RequireStayDates_CheckOutAfterCheckIn_DoesNotThrow()
    {
        CanonicalValidators.RequireStayDates(CheckIn, CheckIn.AddDays(1));
    }

    [Fact]
    public void RequireStayDates_MissingCheckIn_ThrowsRequired()
    {
        var ex = Assert.Throws<ValidationException>(() => CanonicalValidators.RequireStayDates(null, CheckIn));
        Assert.Equal("check_in_date and check_out_date are required", ex.Message);
    }

    [Fact]
    public void RequireStayDates_MissingCheckOut_ThrowsRequired()
    {
        var ex = Assert.Throws<ValidationException>(() => CanonicalValidators.RequireStayDates(CheckIn, null));
        Assert.Equal("check_in_date and check_out_date are required", ex.Message);
    }

    [Fact]
    public void RequireStayDates_SameDay_ThrowsOrderError()
    {
        var ex = Assert.Throws<ValidationException>(() => CanonicalValidators.RequireStayDates(CheckIn, CheckIn.AddHours(20)));
        Assert.Equal("check_out_date must be after check_in_date", ex.Message);
    }

    [Fact]
    public void RequireStayDates_CheckOutBeforeCheckIn_ThrowsOrderError()
    {
        Assert.Throws<ValidationException>(() => CanonicalValidators.RequireStayDates(CheckIn, CheckIn.AddDays(-1)));
    }

    [Theory]
    [InlineData("a@b.com")]
    [InlineData("x@")]
    public void RequireEmail_ContainsAtAfterFirstChar_DoesNotThrow(string email)
    {
        CanonicalValidators.RequireEmail(email);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("noatsign")]
    [InlineData("@leading.com")]
    public void RequireEmail_Invalid_ThrowsRequired(string? email)
    {
        var ex = Assert.Throws<ValidationException>(() => CanonicalValidators.RequireEmail(email!));
        Assert.Equal("email is required", ex.Message);
    }

    [Theory]
    [InlineData("0")]
    [InlineData("50.5")]
    [InlineData("100")]
    public void RequireDiscountPercent_InRange_DoesNotThrow(string value)
    {
        CanonicalValidators.RequireDiscountPercent(decimal.Parse(value, System.Globalization.CultureInfo.InvariantCulture));
    }

    [Theory]
    [InlineData("-0.01")]
    [InlineData("100.01")]
    public void RequireDiscountPercent_OutOfRange_Throws(string value)
    {
        var ex = Assert.Throws<ValidationException>(() =>
            CanonicalValidators.RequireDiscountPercent(decimal.Parse(value, System.Globalization.CultureInfo.InvariantCulture)));
        Assert.Equal("discount_percentage must be 0-100", ex.Message);
    }

    [Fact]
    public void RequireDiscountPercent_Null_Throws()
    {
        Assert.Throws<ValidationException>(() => CanonicalValidators.RequireDiscountPercent(null));
    }

    [Theory]
    [InlineData(1)]
    [InlineData(10)]
    public void RequirePositiveCapacity_AtLeastOne_DoesNotThrow(int capacity)
    {
        CanonicalValidators.RequirePositiveCapacity(capacity);
    }

    [Theory]
    [InlineData(null)]
    [InlineData(0)]
    [InlineData(-1)]
    public void RequirePositiveCapacity_NullOrBelowOne_Throws(int? capacity)
    {
        var ex = Assert.Throws<ValidationException>(() => CanonicalValidators.RequirePositiveCapacity(capacity));
        Assert.Equal("capacity must be at least 1", ex.Message);
    }

    [Fact]
    public void RequireNonNegativeMoney_Zero_DoesNotThrow()
    {
        CanonicalValidators.RequireNonNegativeMoney(0m, "base_rate");
    }

    [Fact]
    public void RequireNonNegativeMoney_Negative_ThrowsWithFieldName()
    {
        var ex = Assert.Throws<ValidationException>(() => CanonicalValidators.RequireNonNegativeMoney(-0.01m, "base_rate"));
        Assert.Equal("base_rate must be >= 0", ex.Message);
    }

    [Fact]
    public void RequireNonNegativeMoney_Null_Throws()
    {
        Assert.Throws<ValidationException>(() => CanonicalValidators.RequireNonNegativeMoney(null, "amount"));
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    public void RequirePaymentMethod_BlankOrNull_ReturnsCash(string? method)
    {
        Assert.Equal("CASH", CanonicalValidators.RequirePaymentMethod(method));
    }

    [Fact]
    public void RequirePaymentMethod_Value_ReturnsTrimmed()
    {
        Assert.Equal("CARD", CanonicalValidators.RequirePaymentMethod("  CARD "));
    }

    [Fact]
    public void RequirePositiveAmount_Positive_DoesNotThrow()
    {
        CanonicalValidators.RequirePositiveAmount(0.01m);
    }

    [Theory]
    [InlineData(null)]
    [InlineData(0.0)]
    [InlineData(-5.0)]
    public void RequirePositiveAmount_NullZeroOrNegative_Throws(double? amount)
    {
        decimal? value = amount.HasValue ? (decimal)amount.Value : null;

        var ex = Assert.Throws<ValidationException>(() => CanonicalValidators.RequirePositiveAmount(value));
        Assert.Equal("amount must be greater than 0", ex.Message);
    }
}
