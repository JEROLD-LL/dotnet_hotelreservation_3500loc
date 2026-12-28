using System.Reflection;
using HotelReservation.API.Controllers;
using HotelReservation.API.Tests.TestSupport;
using HotelReservation.Application.Exceptions;
using HotelReservation.Domain.Entities;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class ReservationsControllerCheckInOutTests
{
    private readonly FakeReservationService _reservations = new();
    private readonly FakeCheckInService _checkIn = new();
    private readonly ReservationsController _controller;

    public ReservationsControllerCheckInOutTests()
    {
        _controller = ControllerTestSupport.Attach(
            new ReservationsController(_reservations, _checkIn, NullLogger<ReservationsController>.Instance));
    }

    private static Reservation CheckedInReservation(long id = 5) => new()
    {
        ReservationId = id,
        BookingStatusCode = "CHECKED_IN",
        CheckInDate = new DateTime(2025, 6, 10),
        CheckOutDate = new DateTime(2025, 6, 13),
        NightlyRate = 100m,
        TotalAmount = 300m,
        Version = 3,
        Guest = new Guest { GuestId = 1 },
        Room = new Room { RoomId = 2, RoomNumber = "201", RoomStatusCode = "OCCUPIED" },
        RatePlan = new RatePlan { RatePlanId = 3 },
    };

    private static Invoice InvoiceFor(long invoiceId, long reservationId)
    {
        var reservation = CheckedInReservation(reservationId);
        reservation.BookingStatusCode = "CHECKED_OUT";
        var invoice = new Invoice
        {
            InvoiceId = invoiceId,
            ReservationId = reservationId,
            InvoiceDate = new DateTime(2025, 6, 13),
            Subtotal = 300m,
            TaxAmount = 30m,
            TotalAmount = 330m,
            InvoiceStatusCode = "UNPAID",
            Reservation = reservation,
        };
        invoice.AddLineItem(new InvoiceLineItem { InvoiceLineItemId = 1, InvoiceId = invoiceId, Description = "Night 2025-06-10", Quantity = 1, UnitPrice = 100m, Amount = 100m });
        invoice.AddLineItem(new InvoiceLineItem { InvoiceLineItemId = 2, InvoiceId = invoiceId, Description = "Tax", Quantity = 1, UnitPrice = 30m, Amount = 30m });
        return invoice;
    }

    // ---- CheckIn

    [Fact]
    public async Task CheckIn_Success_ReturnsSavedReservationAsJson()
    {
        _checkIn.CheckIn = id => Task.FromResult(CheckedInReservation(id));

        var result = await _controller.CheckIn(5, CancellationToken.None);

        var json = ControllerTestSupport.Json(result);
        Assert.Equal(5, json.GetProperty("reservationId").GetInt64());
        Assert.Equal("CHECKED_IN", json.GetProperty("bookingStatusCode").GetString());
        Assert.Equal("CHECKED_IN", json.GetProperty("bookingStatus").GetString());
        Assert.Equal("2025-06-10", json.GetProperty("checkInDate").GetString());
        Assert.Equal(200, _controller.Response.StatusCode);
    }

    [Fact]
    public async Task CheckIn_DelegatesReservationIdAndTokenToService()
    {
        _checkIn.CheckIn = id => Task.FromResult(CheckedInReservation(id));
        using var cts = new CancellationTokenSource();

        await _controller.CheckIn(42, cts.Token);

        Assert.Equal(new long[] { 42 }, _checkIn.CheckInCalls);
        Assert.Equal(cts.Token, _checkIn.LastToken);
        Assert.Empty(_checkIn.CheckOutCalls);
    }

    [Fact]
    public async Task CheckIn_ValidationException_Returns400WithErrorBody()
    {
        _checkIn.CheckIn = _ => throw new ValidationException("Reservation not found: 9");

        var result = await _controller.CheckIn(9, CancellationToken.None);

        var json = ControllerTestSupport.Json(result);
        Assert.Equal(400, _controller.Response.StatusCode);
        Assert.Equal("ValidationException", json.GetProperty("error").GetString());
        Assert.Equal("Reservation not found: 9", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task CheckIn_InvalidStateException_Returns409WithErrorBody()
    {
        _checkIn.CheckIn = _ => throw new InvalidStateException("processCheckIn requires booking_status CONFIRMED, found PENDING");

        var result = await _controller.CheckIn(9, CancellationToken.None);

        var json = ControllerTestSupport.Json(result);
        Assert.Equal(409, _controller.Response.StatusCode);
        Assert.Equal("InvalidStateException", json.GetProperty("error").GetString());
        Assert.Equal("processCheckIn requires booking_status CONFIRMED, found PENDING", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task CheckIn_UnexpectedException_Propagates()
    {
        _checkIn.CheckIn = _ => throw new InvalidOperationException("db down");

        await Assert.ThrowsAsync<InvalidOperationException>(() => _controller.CheckIn(9, CancellationToken.None));
    }

    // ---- CheckOut

    [Fact]
    public async Task CheckOut_Success_ReturnsInvoiceDtoAsJson()
    {
        _checkIn.CheckOut = id => Task.FromResult(InvoiceFor(77, id));

        var result = await _controller.CheckOut(5, CancellationToken.None);

        var json = ControllerTestSupport.Json(result);
        Assert.Equal(77, json.GetProperty("invoiceId").GetInt64());
        Assert.Equal(5, json.GetProperty("reservationId").GetInt64());
        Assert.Equal("2025-06-13", json.GetProperty("invoiceDate").GetString());
        Assert.Equal(300m, json.GetProperty("subtotal").GetDecimal());
        Assert.Equal(30m, json.GetProperty("taxAmount").GetDecimal());
        Assert.Equal(330m, json.GetProperty("totalAmount").GetDecimal());
        Assert.Equal("UNPAID", json.GetProperty("invoiceStatus").GetString());
        Assert.Equal(2, json.GetProperty("lineItems").GetArrayLength());
        Assert.Equal(0, json.GetProperty("payments").GetArrayLength());
        Assert.Equal("CHECKED_OUT", json.GetProperty("reservation").GetProperty("bookingStatusCode").GetString());
    }

    [Fact]
    public async Task CheckOut_DelegatesReservationIdAndTokenToService()
    {
        _checkIn.CheckOut = id => Task.FromResult(InvoiceFor(1, id));
        using var cts = new CancellationTokenSource();

        await _controller.CheckOut(31, cts.Token);

        Assert.Equal(new long[] { 31 }, _checkIn.CheckOutCalls);
        Assert.Equal(cts.Token, _checkIn.LastToken);
        Assert.Empty(_checkIn.CheckInCalls);
    }

    [Fact]
    public async Task CheckOut_InvalidStateException_Returns409WithErrorBody()
    {
        _checkIn.CheckOut = _ => throw new InvalidStateException("Invoice already exists for reservation_id 5");

        var result = await _controller.CheckOut(5, CancellationToken.None);

        var json = ControllerTestSupport.Json(result);
        Assert.Equal(409, _controller.Response.StatusCode);
        Assert.Equal("InvalidStateException", json.GetProperty("error").GetString());
        Assert.Equal("Invoice already exists for reservation_id 5", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task CheckOut_ValidationException_Returns400WithErrorBody()
    {
        _checkIn.CheckOut = _ => throw new ValidationException("Reservation not found: 5");

        var result = await _controller.CheckOut(5, CancellationToken.None);

        var json = ControllerTestSupport.Json(result);
        Assert.Equal(400, _controller.Response.StatusCode);
        Assert.Equal("ValidationException", json.GetProperty("error").GetString());
        Assert.Equal("Reservation not found: 5", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task CheckOut_UnexpectedException_Propagates()
    {
        _checkIn.CheckOut = _ => throw new TimeoutException("db timeout");

        await Assert.ThrowsAsync<TimeoutException>(() => _controller.CheckOut(5, CancellationToken.None));
    }

    [Fact]
    public async Task CheckOut_InvoiceWithoutLoadedReservation_ThrowsInvalidOperation()
    {
        var invoice = InvoiceFor(1, 5);
        invoice.Reservation = null;
        _checkIn.CheckOut = _ => Task.FromResult(invoice);

        await Assert.ThrowsAsync<InvalidOperationException>(() => _controller.CheckOut(5, CancellationToken.None));
    }

    // ---- routing / authorization metadata

    [Theory]
    [InlineData(nameof(ReservationsController.CheckIn), "{reservation_id:long}/check-in")]
    [InlineData(nameof(ReservationsController.CheckOut), "{reservation_id:long}/check-out")]
    public void Metadata_CheckInAndCheckOut_PostRouteAndUserRole(string action, string template)
    {
        var method = typeof(ReservationsController).GetMethod(action)!;

        Assert.Equal(template, method.GetCustomAttribute<HttpPostAttribute>()!.Template);
        Assert.Equal("USER", method.GetCustomAttribute<AuthorizeAttribute>()!.Roles);
    }

    [Fact]
    public void Constructor_NullCheckInService_Throws()
    {
        Assert.Throws<ArgumentNullException>(() =>
            new ReservationsController(_reservations, null!, NullLogger<ReservationsController>.Instance));
    }
}
