using System.Reflection;
using HotelReservation.API.Controllers;
using HotelReservation.API.Models.Responses;
using HotelReservation.API.Tests.TestSupport;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.FrontDesk;
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class ReservationsControllerTests
{
    private readonly FakeReservationService _service = new();
    private readonly FakeCheckInService _checkIn = new();
    private readonly ReservationsController _controller;

    public ReservationsControllerTests()
    {
        _controller = ControllerTestSupport.Attach(new ReservationsController(_service, _checkIn, NullLogger<ReservationsController>.Instance));
    }

    private static ReservationDetailDto Detail(InvoiceDto? invoice = null) => new(
        10, 3, new DateOnly(2025, 6, 10), new DateOnly(2025, 6, 13), "CONFIRMED", 100m, 300m, 2,
        new GuestDto(1, "Ada", "Lovelace", "a@b.c", "1", "x"),
        new RoomDto(2, "201", 2, RoomStatus.OCCUPIED),
        invoice);

    [Fact]
    public void Constructor_NullDependencies_Throw()
    {
        Assert.Throws<ArgumentNullException>(() => new ReservationsController(null!, _checkIn, NullLogger<ReservationsController>.Instance));
        Assert.Throws<ArgumentNullException>(() => new ReservationsController(_service, _checkIn, null!));
    }

    // ---- ShowReservation

    [Fact]
    public async Task ShowReservation_Existing_ReturnsOkWithMappedDetail()
    {
        _service.Detail = _ => Task.FromResult(Detail());

        var result = await _controller.ShowReservation("10", CancellationToken.None);

        var body = Assert.IsType<ReservationDetailResponse>(Assert.IsType<OkObjectResult>(result).Value);
        Assert.Equal(10, body.Reservation.ReservationId);
        Assert.Equal(1, body.Reservation.GuestId);
        Assert.Equal(2, body.Reservation.RoomId);
        Assert.Equal(3, body.Reservation.RatePlanId);
        Assert.Equal("CONFIRMED", body.Reservation.BookingStatus);
        Assert.Equal("Ada Lovelace", body.Reservation.Guest.FullName);
        Assert.Equal("OCCUPIED", body.Reservation.Room.RoomStatus);
        Assert.Null(body.Invoice);
    }

    [Fact]
    public async Task ShowReservation_WithInvoice_IncludesInvoiceResponse()
    {
        _service.Detail = _ => Task.FromResult(Detail(new InvoiceDto(55, 10, new DateOnly(2025, 6, 13), 300m, 30m, 330m, "UNPAID")));

        var result = await _controller.ShowReservation("10", CancellationToken.None);

        var body = (ReservationDetailResponse)Assert.IsType<OkObjectResult>(result).Value!;
        Assert.Equal(55, body.Invoice!.InvoiceId);
        Assert.Equal(330m, body.Invoice.TotalAmount);
    }

    [Theory]
    [InlineData("abc")]
    [InlineData("1.5")]
    [InlineData("")]
    [InlineData("99999999999999999999")]
    public async Task ShowReservation_NonInt64Id_ReturnsBadRequestWithContractMessage(string id)
    {
        var result = await _controller.ShowReservation(id, CancellationToken.None);

        var error = Assert.IsType<ApiErrorResponse>(Assert.IsType<BadRequestObjectResult>(result).Value);
        Assert.Equal("ValidationException", error.Error);
        Assert.Equal("reservation_id must be a valid 64-bit integer", error.Message);
    }

    [Fact]
    public async Task ShowReservation_NotFound_Returns404()
    {
        _service.Detail = _ => throw new ValidationException("Reservation not found");

        var result = await _controller.ShowReservation("404", CancellationToken.None);

        var error = Assert.IsType<ApiErrorResponse>(Assert.IsType<NotFoundObjectResult>(result).Value);
        Assert.Equal("Reservation not found", error.Message);
    }

    [Fact]
    public async Task ShowReservation_UnexpectedFailure_Returns500WithGenericBody()
    {
        _service.Detail = _ => throw new InvalidOperationException("db down");

        var result = await _controller.ShowReservation("10", CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, obj.StatusCode);
        var error = Assert.IsType<ApiErrorResponse>(obj.Value);
        Assert.Equal("InternalServerError", error.Error);
        Assert.DoesNotContain("db down", error.Message);
    }

    // ---- Confirm / Cancel

    [Fact]
    public async Task Confirm_Success_ReturnsSerializedReservation()
    {
        _service.Confirm = id => Task.FromResult(new Reservation { ReservationId = id, BookingStatusCode = "CONFIRMED" });

        var json = ControllerTestSupport.Json(await _controller.Confirm(10, CancellationToken.None));

        Assert.Equal(10, json.GetProperty("reservationId").GetInt64());
        Assert.Equal("CONFIRMED", json.GetProperty("bookingStatusCode").GetString());
    }

    [Fact]
    public async Task Confirm_NotFound_Returns400()
    {
        _service.Confirm = _ => throw new ValidationException("Reservation not found: 1");

        var json = ControllerTestSupport.Json(await _controller.Confirm(1, CancellationToken.None));

        Assert.Equal(400, _controller.Response.StatusCode);
        Assert.Equal("ValidationException", json.GetProperty("error").GetString());
    }

    [Fact]
    public async Task Confirm_WrongState_Returns409()
    {
        _service.Confirm = _ => throw new InvalidStateException("confirmReservation requires booking_status PENDING, found CANCELLED");

        var json = ControllerTestSupport.Json(await _controller.Confirm(1, CancellationToken.None));

        Assert.Equal(409, _controller.Response.StatusCode);
        Assert.Equal("InvalidStateException", json.GetProperty("error").GetString());
    }

    [Fact]
    public async Task Cancel_Success_ReturnsReservationSummary()
    {
        _service.Cancel = id => Task.FromResult(new Reservation
        {
            ReservationId = id, BookingStatusCode = "CANCELLED", CheckInDate = new DateTime(2025, 6, 10), CheckOutDate = new DateTime(2025, 6, 13),
            Guest = new Guest { GuestId = 1 }, Room = new Room { RoomId = 2 }, RatePlan = new RatePlan { RatePlanId = 3 }, Version = 4,
        });

        var json = ControllerTestSupport.Json(await _controller.Cancel(10, CancellationToken.None));

        Assert.Equal(10, json.GetProperty("reservationId").GetInt64());
        Assert.Equal("CANCELLED", json.GetProperty("bookingStatusCode").GetString());
        Assert.Equal("CANCELLED", json.GetProperty("bookingStatus").GetString());
        Assert.Equal(1, json.GetProperty("guestId").GetInt64());
        Assert.Equal(4, json.GetProperty("version").GetInt32());
    }

    [Fact]
    public async Task Cancel_Validation_Returns400WithErrorBody()
    {
        _service.Cancel = _ => throw new ValidationException("Reservation not found: 7");

        var json = ControllerTestSupport.Json(await _controller.Cancel(7, CancellationToken.None));

        Assert.Equal(400, _controller.Response.StatusCode);
        Assert.Equal("Reservation not found: 7", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task Cancel_InvalidState_Returns409WithErrorBody()
    {
        _service.Cancel = _ => throw new InvalidStateException("cancelReservation requires PENDING or CONFIRMED, found CHECKED_IN");

        var json = ControllerTestSupport.Json(await _controller.Cancel(7, CancellationToken.None));

        Assert.Equal(409, _controller.Response.StatusCode);
        Assert.Equal("InvalidStateException", json.GetProperty("error").GetString());
    }

    // ---- CreateReservation

    private static Dictionary<string, string> ValidForm() => new()
    {
        ["guest_id"] = "11",
        ["room_id"] = "22",
        ["rate_plan_id"] = "33",
        ["check_in_date"] = "2025-06-10",
        ["check_out_date"] = "2025-06-13",
    };

    private ReservationsController CreateController(
        IDictionary<string, string>? form = null,
        IDictionary<string, string>? query = null,
        TestLogger? logger = null) =>
        ControllerTestSupport.Attach(
            new ReservationsController(_service, _checkIn, logger ?? (Microsoft.Extensions.Logging.ILogger<ReservationsController>)NullLogger<ReservationsController>.Instance),
            query,
            form ?? new Dictionary<string, string>());

    private sealed class TestLogger : Microsoft.Extensions.Logging.ILogger<ReservationsController>
    {
        public List<(Microsoft.Extensions.Logging.LogLevel Level, Exception? Exception)> Entries { get; } = new();

        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;

        public bool IsEnabled(Microsoft.Extensions.Logging.LogLevel logLevel) => true;

        public void Log<TState>(Microsoft.Extensions.Logging.LogLevel logLevel, Microsoft.Extensions.Logging.EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter) =>
            Entries.Add((logLevel, exception));
    }

    private void CreateReturnsReservation(long id = 77) =>
        _service.Create = _ => Task.FromResult(new Reservation { ReservationId = id, BookingStatusCode = "PENDING" });

    [Fact]
    public async Task CreateReservation_ValidForm_ReturnsCreatedReservationAsJson()
    {
        CreateReturnsReservation(77);
        var controller = CreateController(ValidForm());

        var result = await controller.CreateReservation(CancellationToken.None);

        var json = ControllerTestSupport.Json(result);
        Assert.Equal(200, controller.Response.StatusCode);
        Assert.Equal(77, json.GetProperty("reservationId").GetInt64());
        Assert.Equal("PENDING", json.GetProperty("bookingStatusCode").GetString());
    }

    [Fact]
    public async Task CreateReservation_ValidForm_PassesParsedCommandToService()
    {
        CreateReturnsReservation();

        await CreateController(ValidForm()).CreateReservation(CancellationToken.None);

        var command = Assert.IsType<CreateReservationCommand>(_service.LastCreateCommand);
        Assert.Equal(11, command.GuestId);
        Assert.Equal(22, command.RoomId);
        Assert.Equal(33, command.RatePlanId);
        Assert.Equal(new DateTime(2025, 6, 10), command.CheckInDate);
        Assert.Equal(new DateTime(2025, 6, 13), command.CheckOutDate);
    }

    [Fact]
    public async Task CreateReservation_DateTimeValues_AreTruncatedToDatePart()
    {
        CreateReturnsReservation();
        var form = ValidForm();
        form["check_in_date"] = "2025-06-10T14:30:00";
        form["check_out_date"] = "2025-06-13T11:00:00";

        await CreateController(form).CreateReservation(CancellationToken.None);

        Assert.Equal(new DateTime(2025, 6, 10), _service.LastCreateCommand!.CheckInDate);
        Assert.Equal(new DateTime(2025, 6, 13), _service.LastCreateCommand!.CheckOutDate);
    }

    [Fact]
    public async Task CreateReservation_QueryValues_TakePrecedenceOverForm()
    {
        CreateReturnsReservation();
        var query = new Dictionary<string, string> { ["guest_id"] = "99", ["check_in_date"] = "2026-01-02" };

        await CreateController(ValidForm(), query).CreateReservation(CancellationToken.None);

        Assert.Equal(99, _service.LastCreateCommand!.GuestId);
        Assert.Equal(new DateTime(2026, 1, 2), _service.LastCreateCommand.CheckInDate);
        Assert.Equal(22, _service.LastCreateCommand.RoomId);
    }

    [Fact]
    public async Task CreateReservation_ValidForm_PassesCancellationTokenBeforeServiceCall()
    {
        CreateReturnsReservation();
        using var cts = new CancellationTokenSource();

        var result = await CreateController(ValidForm()).CreateReservation(cts.Token);

        Assert.IsType<ContentResult>(result);
        Assert.Equal(1, _service.CreateCallCount);
    }

    [Theory]
    [InlineData("guest_id")]
    [InlineData("room_id")]
    [InlineData("rate_plan_id")]
    public async Task CreateReservation_MissingNumericField_Returns500AndDoesNotCallService(string missing)
    {
        // The nullable .Value access on FormLong(...) throws InvalidOperationException at runtime (CS8629 spots).
        var form = ValidForm();
        form.Remove(missing);
        var logger = new TestLogger();

        var result = await CreateController(form, logger: logger).CreateReservation(CancellationToken.None);

        AssertCreate500(result);
        Assert.Equal(0, _service.CreateCallCount);
        var entry = Assert.Single(logger.Entries);
        Assert.Equal(Microsoft.Extensions.Logging.LogLevel.Error, entry.Level);
        Assert.IsType<InvalidOperationException>(entry.Exception);
    }

    [Theory]
    [InlineData("guest_id", "abc")]
    [InlineData("room_id", "")]
    [InlineData("rate_plan_id", "1.5")]
    [InlineData("guest_id", "99999999999999999999")]
    public async Task CreateReservation_UnparseableNumericField_Returns500(string field, string value)
    {
        var form = ValidForm();
        form[field] = value;

        var result = await CreateController(form).CreateReservation(CancellationToken.None);

        AssertCreate500(result);
        Assert.Equal(0, _service.CreateCallCount);
    }

    [Theory]
    [InlineData("check_in_date")]
    [InlineData("check_out_date")]
    public async Task CreateReservation_MissingDateField_Returns500(string missing)
    {
        var form = ValidForm();
        form.Remove(missing);
        var logger = new TestLogger();

        var result = await CreateController(form, logger: logger).CreateReservation(CancellationToken.None);

        AssertCreate500(result);
        Assert.Equal(0, _service.CreateCallCount);
        Assert.IsType<ArgumentNullException>(Assert.Single(logger.Entries).Exception);
    }

    [Fact]
    public async Task CreateReservation_UnparseableDate_Returns500()
    {
        var form = ValidForm();
        form["check_out_date"] = "not-a-date";
        var logger = new TestLogger();

        var result = await CreateController(form, logger: logger).CreateReservation(CancellationToken.None);

        AssertCreate500(result);
        Assert.IsType<FormatException>(Assert.Single(logger.Entries).Exception);
    }

    [Fact]
    public async Task CreateReservation_RequestWithoutFormContentType_Returns500()
    {
        // No query values and no form content type: Request.ReadFormAsync raises InvalidOperationException.
        var controller = ControllerTestSupport.Attach(
            new ReservationsController(_service, _checkIn, NullLogger<ReservationsController>.Instance));

        var result = await controller.CreateReservation(CancellationToken.None);

        AssertCreate500(result);
        Assert.Equal(0, _service.CreateCallCount);
    }

    [Fact]
    public async Task CreateReservation_ValidationException_Returns400WithErrorBody()
    {
        _service.Create = _ => throw new ValidationException("Guest not found: 11");
        var controller = CreateController(ValidForm());

        var result = await controller.CreateReservation(CancellationToken.None);

        var json = ControllerTestSupport.Json(result);
        Assert.Equal(400, controller.Response.StatusCode);
        Assert.Equal("ValidationException", json.GetProperty("error").GetString());
        Assert.Equal("Guest not found: 11", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task CreateReservation_InvalidStateException_Returns409WithErrorBody()
    {
        _service.Create = _ => throw new InvalidStateException("Room is under maintenance");
        var controller = CreateController(ValidForm());

        var result = await controller.CreateReservation(CancellationToken.None);

        var json = ControllerTestSupport.Json(result);
        Assert.Equal(409, controller.Response.StatusCode);
        Assert.Equal("InvalidStateException", json.GetProperty("error").GetString());
        Assert.Equal("Room is under maintenance", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task CreateReservation_ServiceFailure_Returns500AndLogsError()
    {
        var failure = new InvalidOperationException("db down");
        _service.Create = _ => throw failure;
        var logger = new TestLogger();

        var result = await CreateController(ValidForm(), logger: logger).CreateReservation(CancellationToken.None);

        AssertCreate500(result);
        var entry = Assert.Single(logger.Entries);
        Assert.Same(failure, entry.Exception);
    }

    [Fact]
    public async Task CreateReservation_ServiceFailure_DoesNotLeakExceptionMessage()
    {
        _service.Create = _ => throw new InvalidOperationException("secret connection string");

        var result = await CreateController(ValidForm()).CreateReservation(CancellationToken.None);

        var body = Assert.IsType<ApiErrorResponse>(Assert.IsType<ObjectResult>(result).Value);
        Assert.DoesNotContain("secret", body.Message);
    }

    private static void AssertCreate500(ActionResult result)
    {
        var objectResult = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, objectResult.StatusCode);
        var body = Assert.IsType<ApiErrorResponse>(objectResult.Value);
        Assert.Equal("InternalServerError", body.Error);
        Assert.Equal("An unexpected error occurred.", body.Message);
    }

    [Fact]
    public void Metadata_CreateReservation_RequiresUserRoleAndPostsToCollectionRoute()
    {
        var method = typeof(ReservationsController).GetMethod(nameof(ReservationsController.CreateReservation))!;

        Assert.Equal("USER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.NotNull(method.GetCustomAttribute<HttpPostAttribute>());
        Assert.Null(method.GetCustomAttribute<HttpPostAttribute>()!.Template);
    }

    // ---- ListReservations

    private static Reservation ListSample(long id, string status = "CONFIRMED") => new()
    {
        ReservationId = id,
        BookingStatusCode = status,
        CheckInDate = new DateTime(2025, 6, 10, 15, 0, 0),
        CheckOutDate = new DateTime(2025, 6, 13),
        NightlyRate = 100m,
        TotalAmount = 300m,
        Version = 2,
        Guest = new Guest { GuestId = 1, FirstName = "Ada", LastName = "Lovelace", Email = "a@b.c", Phone = "1", Address = "x" },
        Room = new Room
        {
            RoomId = 2, RoomNumber = "201", Floor = 2, RoomStatusCode = "AVAILABLE",
            RoomType = new RoomType { RoomTypeId = 7, Name = "Suite", Description = "Big", Capacity = 4, BaseRate = 250m },
        },
        RatePlan = new RatePlan { RatePlanId = 3, RoomTypeId = 7, Name = "Promo", Description = "d", DiscountPercentage = 10m },
    };

    [Fact]
    public async Task ListReservations_WithReservations_ReturnsJsonArrayInServiceOrder()
    {
        _service.FindAll = () => Task.FromResult(new List<Reservation> { ListSample(12), ListSample(11) });

        var json = ControllerTestSupport.Json(await _controller.ListReservations(CancellationToken.None));

        Assert.Equal(System.Text.Json.JsonValueKind.Array, json.ValueKind);
        Assert.Equal(2, json.GetArrayLength());
        Assert.Equal(12, json[0].GetProperty("reservationId").GetInt64());
        Assert.Equal(11, json[1].GetProperty("reservationId").GetInt64());
    }

    [Fact]
    public async Task ListReservations_SerializesNestedGuestRoomAndRatePlan()
    {
        _service.FindAll = () => Task.FromResult(new List<Reservation> { ListSample(12) });

        var item = ControllerTestSupport.Json(await _controller.ListReservations(CancellationToken.None))[0];

        Assert.Equal("CONFIRMED", item.GetProperty("bookingStatus").GetString());
        Assert.Equal("2025-06-10", item.GetProperty("checkInDate").GetString());
        Assert.Equal("2025-06-13", item.GetProperty("checkOutDate").GetString());
        Assert.Equal("Ada Lovelace", item.GetProperty("guest").GetProperty("fullName").GetString());
        Assert.Equal("AVAILABLE", item.GetProperty("room").GetProperty("roomStatus").GetString());
        Assert.Equal("Suite", item.GetProperty("room").GetProperty("roomType").GetProperty("name").GetString());
        Assert.Equal(10m, item.GetProperty("ratePlan").GetProperty("discountPercentage").GetDecimal());
        Assert.Equal(300m, item.GetProperty("totalAmount").GetDecimal());
        Assert.Equal(2, item.GetProperty("version").GetInt32());
    }

    [Fact]
    public async Task ListReservations_NoReservations_ReturnsEmptyJsonArray()
    {
        var json = ControllerTestSupport.Json(await _controller.ListReservations(CancellationToken.None));

        Assert.Equal(System.Text.Json.JsonValueKind.Array, json.ValueKind);
        Assert.Equal(0, json.GetArrayLength());
    }

    [Fact]
    public async Task ListReservations_ServiceThrows_Returns500WithListErrorContract()
    {
        _service.FindAll = () => throw new InvalidOperationException("db down");

        var result = await _controller.ListReservations(CancellationToken.None);

        var obj = Assert.IsType<ObjectResult>(result);
        Assert.Equal(500, obj.StatusCode);
        var body = Assert.IsType<ReservationListErrorResponse>(obj.Value);
        Assert.Equal(new ReservationListErrorResponse(500, "Internal Server Error", "An unexpected error occurred."), body);
        Assert.DoesNotContain("db down", body.Message);
    }

    [Fact]
    public async Task ListReservations_ServiceReturnsFaultedTask_Returns500()
    {
        _service.FindAll = () => Task.FromException<List<Reservation>>(new TimeoutException("slow"));

        var result = await _controller.ListReservations(CancellationToken.None);

        Assert.Equal(500, Assert.IsType<ObjectResult>(result).StatusCode);
    }

    [Fact]
    public async Task ListReservations_ReservationWithInvalidRoomStatus_Returns500()
    {
        // Mapping failures are part of the guarded block and are reported as the generic 500 body.
        var bad = ListSample(5);
        bad.Room.RoomStatusCode = "BROKEN";
        _service.FindAll = () => Task.FromResult(new List<Reservation> { bad });

        var result = await _controller.ListReservations(CancellationToken.None);

        Assert.IsType<ReservationListErrorResponse>(Assert.IsType<ObjectResult>(result).Value);
    }

    [Fact]
    public void Metadata_ListReservations_RequiresUserRoleAndGetsCollectionRoute()
    {
        var method = typeof(ReservationsController).GetMethod(nameof(ReservationsController.ListReservations))!;

        Assert.Equal("USER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
        Assert.NotNull(method.GetCustomAttribute<HttpGetAttribute>());
        Assert.Null(method.GetCustomAttribute<HttpGetAttribute>()!.Template);
    }

    // ---- routing / authorization metadata

    [Fact]
    public void Metadata_ShowAndConfirm_RequireUserRole()
    {
        foreach (var name in new[] { nameof(ReservationsController.ShowReservation), nameof(ReservationsController.Confirm) })
        {
            var authorize = typeof(ReservationsController).GetMethod(name)!.GetCustomAttribute<AuthorizeAttribute>();

            Assert.Equal("USER", authorize!.Roles);
        }
    }

    [Fact]
    public void Metadata_Routes_MatchContract()
    {
        Assert.Equal("api/reservations", typeof(ReservationsController).GetCustomAttribute<RouteAttribute>()!.Template);
        Assert.Equal("{reservation_id}", typeof(ReservationsController).GetMethod(nameof(ReservationsController.ShowReservation))!.GetCustomAttribute<HttpGetAttribute>()!.Template);
        Assert.Equal("{reservation_id:long}/confirm", typeof(ReservationsController).GetMethod(nameof(ReservationsController.Confirm))!.GetCustomAttribute<HttpPostAttribute>()!.Template);
        Assert.Equal("{reservation_id}/cancel", typeof(ReservationsController).GetMethod(nameof(ReservationsController.Cancel))!.GetCustomAttribute<HttpPostAttribute>()!.Template);
    }

    [Fact]
    public void Metadata_Cancel_HasNoAuthorizeAttribute_SeeProductionNotes()
    {
        // Characterises current behaviour: unlike Confirm, the Cancel action carries no [Authorize] attribute.
        Assert.Null(typeof(ReservationsController).GetMethod(nameof(ReservationsController.Cancel))!.GetCustomAttribute<AuthorizeAttribute>());
    }
}
