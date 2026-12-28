using System.ComponentModel.DataAnnotations;
using System.Reflection;
using HotelReservation.API.Models.Requests;
using Microsoft.AspNetCore.Mvc;
using Xunit;

namespace HotelReservation.API.Tests.Models.Requests;

public sealed class RequestModelTests
{
    private static List<ValidationResult> Validate(object model)
    {
        var results = new List<ValidationResult>();
        Validator.TryValidateObject(model, new ValidationContext(model), results, validateAllProperties: true);
        return results;
    }

    [Fact]
    public void SaveRoomTypeRequest_AllFieldsValid_HasNoErrors()
    {
        Assert.Empty(Validate(new SaveRoomTypeRequest { Name = "Suite", Description = "Big", Capacity = 2, BaseRate = 10m }));
    }

    [Fact]
    public void SaveRoomTypeRequest_Defaults_ReportRequiredFields()
    {
        var members = Validate(new SaveRoomTypeRequest()).SelectMany(r => r.MemberNames).ToList();

        Assert.Contains(nameof(SaveRoomTypeRequest.Name), members);
        Assert.Contains(nameof(SaveRoomTypeRequest.Description), members);
        Assert.Contains(nameof(SaveRoomTypeRequest.Capacity), members);
        Assert.Contains(nameof(SaveRoomTypeRequest.BaseRate), members);
    }

    [Theory]
    [InlineData(120, true)]
    [InlineData(121, false)]
    public void SaveRoomTypeRequest_NameLengthBoundary(int length, bool valid)
    {
        var errors = Validate(new SaveRoomTypeRequest { Name = new string('n', length), Description = "d", Capacity = 1, BaseRate = 1m });

        Assert.Equal(valid, errors.Count == 0);
    }

    [Theory]
    [InlineData(500, true)]
    [InlineData(501, false)]
    public void SaveRoomTypeRequest_DescriptionLengthBoundary(int length, bool valid)
    {
        var errors = Validate(new SaveRoomTypeRequest { Name = "n", Description = new string('d', length), Capacity = 1, BaseRate = 1m });

        Assert.Equal(valid, errors.Count == 0);
    }

    [Fact]
    public void SaveSeasonalRateRequest_AllFieldsPresent_HasNoErrors()
    {
        var request = new SaveSeasonalRateRequest
        {
            RoomTypeId = 1, StartDate = new DateOnly(2025, 7, 1), EndDate = new DateOnly(2025, 7, 31), RateMultiplier = 1.2m,
        };

        Assert.Empty(Validate(request));
    }

    [Fact]
    public void SaveSeasonalRateRequest_MissingFields_ReportsAllRequiredFields()
    {
        var members = Validate(new SaveSeasonalRateRequest()).SelectMany(r => r.MemberNames).ToList();

        Assert.Equal(
            new[] { nameof(SaveSeasonalRateRequest.RoomTypeId), nameof(SaveSeasonalRateRequest.StartDate), nameof(SaveSeasonalRateRequest.EndDate), nameof(SaveSeasonalRateRequest.RateMultiplier) }
                .OrderBy(x => x),
            members.OrderBy(x => x));
    }

    [Theory]
    [InlineData(typeof(RecordPaymentRequest), nameof(RecordPaymentRequest.Amount), "amount")]
    [InlineData(typeof(RecordPaymentRequest), nameof(RecordPaymentRequest.PaymentMethod), "payment_method")]
    [InlineData(typeof(SaveGuestRequest), nameof(SaveGuestRequest.GuestId), "guest_id")]
    [InlineData(typeof(SaveGuestRequest), nameof(SaveGuestRequest.FirstName), "first_name")]
    [InlineData(typeof(SaveGuestRequest), nameof(SaveGuestRequest.LastName), "last_name")]
    [InlineData(typeof(SaveRatePlanRequest), nameof(SaveRatePlanRequest.RatePlanId), "rate_plan_id")]
    [InlineData(typeof(SaveRatePlanRequest), nameof(SaveRatePlanRequest.RoomTypeId), "room_type_id")]
    [InlineData(typeof(SaveRatePlanRequest), nameof(SaveRatePlanRequest.DiscountPercentage), "discount_percentage")]
    [InlineData(typeof(SaveRoomRequest), nameof(SaveRoomRequest.RoomNumber), "room_number")]
    [InlineData(typeof(SaveRoomRequest), nameof(SaveRoomRequest.RoomStatus), "room_status")]
    [InlineData(typeof(SaveUserRequest), nameof(SaveUserRequest.DisplayName), "display_name")]
    [InlineData(typeof(SaveUserRequest), nameof(SaveUserRequest.UserRole), "user_role")]
    [InlineData(typeof(SaveUserRequest), nameof(SaveUserRequest.Active), "active")]
    public void FormRequests_Property_BindsToLegacyFormFieldName(Type type, string property, string formName)
    {
        var attribute = type.GetProperty(property)!.GetCustomAttribute<FromFormAttribute>();

        Assert.Equal(formName, attribute!.Name);
    }

    [Fact]
    public void FormRequests_AllPropertiesDefaultToNull()
    {
        Assert.Null(new RecordPaymentRequest().Amount);
        Assert.Null(new SaveGuestRequest().Email);
        Assert.Null(new SaveRatePlanRequest().Name);
        Assert.Null(new SaveRoomRequest().Floor);
        Assert.Null(new SaveUserRequest().Password);
    }
}
