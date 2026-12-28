using System.Net;
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Tests.TestSupport;
using HotelReservation.Application.Exceptions;
using HotelReservation.Domain.Entities;
using Microsoft.AspNetCore.Mvc;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class ApiControllerBaseTests
{
    private sealed class TestController : ApiControllerBase
    {
        public ActionResult CallJsonNet(object value) => JsonNet(value);

        public ActionResult CallApiError(HttpStatusCode status, string error, string message) => ApiError(status, error, message);

        public DateTime CallFormDate(string name) => FormDate(name);

        public long? CallFormLong(string name) => FormLong(name);

        public string? CallForm(string name) => Form(name);

        public ActionResult CallRedirectWithError(string url, string message) => RedirectWithError(url, message);

        public ActionResult CallRedirectWithSuccess(string url, string message) => RedirectWithSuccess(url, message);

        public ActionResult CallCatchDesk(Exception ex, string url) => CatchDesk(ex, url);

        public ActionResult CallRunState(long id, Action work, string ok) => RunState(id, work, ok);

        public Task<ActionResult> CallApiState(Func<Task<Reservation>> work) => ApiState(work);
    }

    private static TestController Create(IDictionary<string, string>? query = null, IDictionary<string, string>? form = null) =>
        ControllerTestSupport.Attach(new TestController(), query, form);

    // ---- JSON

    [Fact]
    public void JsonNet_Object_SerializesCamelCaseWithJsonContentType()
    {
        var json = ControllerTestSupport.Json(Create().CallJsonNet(new { InvoiceId = 5, Name = "x" }));

        Assert.Equal(5, json.GetProperty("invoiceId").GetInt32());
        Assert.Equal("x", json.GetProperty("name").GetString());
    }

    [Fact]
    public void JsonNet_DateTime_UsesLegacyDateFormat()
    {
        var json = ControllerTestSupport.Json(Create().CallJsonNet(new { When = new DateTime(2025, 6, 13, 14, 5, 0) }));

        Assert.Equal("2025-06-13", json.GetProperty("when").GetString());
    }

    [Fact]
    public void JsonNet_Enum_SerializesAsName()
    {
        var json = ControllerTestSupport.Json(Create().CallJsonNet(new { Status = HotelReservation.Domain.Enums.BookingStatus.CHECKED_IN }));

        Assert.Equal("CHECKED_IN", json.GetProperty("status").GetString());
    }

    [Fact]
    public void ApiError_StatusAndMessage_SetsStatusCodeAndErrorBody()
    {
        var controller = Create();

        var json = ControllerTestSupport.Json(controller.CallApiError(HttpStatusCode.Conflict, "InvalidStateException", "nope"));

        Assert.Equal(409, controller.Response.StatusCode);
        Assert.Equal("InvalidStateException", json.GetProperty("error").GetString());
        Assert.Equal("nope", json.GetProperty("message").GetString());
    }

    // ---- request value readers

    [Fact]
    public void FormLong_QueryValue_ReturnsNumber()
    {
        Assert.Equal(42L, Create(query: new Dictionary<string, string> { ["id"] = "42" }).CallFormLong("id"));
    }

    [Fact]
    public void FormLong_FormValue_ReturnsNumberWhenQueryAbsent()
    {
        Assert.Equal(7L, Create(form: new Dictionary<string, string> { ["id"] = "7" }).CallFormLong("id"));
    }

    [Theory]
    [InlineData("")]
    [InlineData("abc")]
    [InlineData("1.5")]
    public void FormLong_EmptyOrNonNumeric_ReturnsNull(string value)
    {
        var empty = new Dictionary<string, string>();

        Assert.Null(Create(query: new Dictionary<string, string> { ["id"] = value }, form: empty).CallFormLong("id"));
    }

    [Fact]
    public void FormLong_MissingFromQueryAndForm_ReturnsNull()
    {
        Assert.Null(Create(form: new Dictionary<string, string>()).CallFormLong("id"));
    }

    [Fact]
    public void FormLong_MissingFromQueryOnRequestWithoutFormContentType_ThrowsInvalidOperation()
    {
        // Characterises current behaviour: the fallback to Request.Form fails on a plain GET (no Content-Type),
        // so a missing query parameter surfaces as InvalidOperationException instead of null.
        Assert.Throws<InvalidOperationException>(() => Create().CallFormLong("id"));
    }

    [Fact]
    public void Form_QueryTakesPrecedenceOverForm()
    {
        var controller = Create(
            query: new Dictionary<string, string> { ["name"] = "fromQuery" },
            form: new Dictionary<string, string> { ["name"] = "fromForm" });

        Assert.Equal("fromQuery", controller.CallForm("name"));
    }

    [Fact]
    public void Form_FormValue_ReturnedWhenNoQuery()
    {
        Assert.Equal("fromForm", Create(form: new Dictionary<string, string> { ["name"] = "fromForm" }).CallForm("name"));
    }

    [Fact]
    public void Form_MissingFromQueryAndForm_ReturnsNull()
    {
        Assert.Null(Create(form: new Dictionary<string, string>()).CallForm("name"));
    }

    [Fact]
    public void FormDate_ValidDate_ReturnsDatePart()
    {
        var date = Create(query: new Dictionary<string, string> { ["d"] = "2025-06-13T10:30:00" }).CallFormDate("d");

        Assert.Equal(new DateTime(2025, 6, 13), date);
    }

    [Fact]
    public void FormDate_Invalid_ThrowsFormatException()
    {
        Assert.Throws<FormatException>(() => Create(query: new Dictionary<string, string> { ["d"] = "not-a-date" }).CallFormDate("d"));
    }

    // ---- redirects

    [Fact]
    public void RedirectWithError_StoresMessageInTempDataAndRedirects()
    {
        var controller = Create();

        var result = Assert.IsType<RedirectResult>(controller.CallRedirectWithError("/desk", "bad"));

        Assert.Equal("/desk", result.Url);
        Assert.Equal("bad", controller.TempData["error"]);
    }

    [Fact]
    public void RedirectWithSuccess_StoresMessageInTempDataAndRedirects()
    {
        var controller = Create();

        var result = Assert.IsType<RedirectResult>(controller.CallRedirectWithSuccess("/desk", "done"));

        Assert.Equal("/desk", result.Url);
        Assert.Equal("done", controller.TempData["success"]);
    }

    [Theory]
    [InlineData(typeof(ValidationException))]
    [InlineData(typeof(InvalidStateException))]
    public void CatchDesk_BusinessException_RedirectsWithError(Type exceptionType)
    {
        var controller = Create();
        var ex = (Exception)Activator.CreateInstance(exceptionType, "problem")!;

        var result = Assert.IsType<RedirectResult>(controller.CallCatchDesk(ex, "/fallback"));

        Assert.Equal("/fallback", result.Url);
        Assert.Equal("problem", controller.TempData["error"]);
    }

    [Fact]
    public void CatchDesk_UnexpectedException_IsRethrown()
    {
        var controller = Create();

        var thrown = Assert.Throws<InvalidOperationException>(() => controller.CallCatchDesk(new InvalidOperationException("boom"), "/x"));

        Assert.Equal("boom", thrown.Message);
    }

    [Fact]
    public void RunState_WorkSucceeds_RedirectsToReservationWithSuccess()
    {
        var controller = Create();

        var result = Assert.IsType<RedirectResult>(controller.CallRunState(15, () => { }, "Confirmed"));

        Assert.Equal("/reservations/15", result.Url);
        Assert.Equal("Confirmed", controller.TempData["success"]);
    }

    [Fact]
    public void RunState_InvalidState_RedirectsWithError()
    {
        var controller = Create();

        var result = Assert.IsType<RedirectResult>(controller.CallRunState(15, () => throw new InvalidStateException("wrong state"), "ok"));

        Assert.Equal("/reservations/15", result.Url);
        Assert.Equal("wrong state", controller.TempData["error"]);
    }

    [Fact]
    public void RunState_Validation_RedirectsWithError()
    {
        var controller = Create();

        controller.CallRunState(15, () => throw new ValidationException("invalid"), "ok");

        Assert.Equal("invalid", controller.TempData["error"]);
    }

    // ---- ApiState

    [Fact]
    public async Task ApiState_Success_SerializesReservation()
    {
        var reservation = new Reservation { ReservationId = 3, BookingStatusCode = "CONFIRMED" };

        var json = ControllerTestSupport.Json(await Create().CallApiState(() => Task.FromResult(reservation)));

        Assert.Equal(3, json.GetProperty("reservationId").GetInt64());
        Assert.Equal("CONFIRMED", json.GetProperty("bookingStatusCode").GetString());
    }

    [Fact]
    public async Task ApiState_ValidationException_Returns400Body()
    {
        var controller = Create();

        var json = ControllerTestSupport.Json(await controller.CallApiState(() => throw new ValidationException("missing")));

        Assert.Equal(400, controller.Response.StatusCode);
        Assert.Equal("ValidationException", json.GetProperty("error").GetString());
        Assert.Equal("missing", json.GetProperty("message").GetString());
    }

    [Fact]
    public async Task ApiState_InvalidStateException_Returns409Body()
    {
        var controller = Create();

        var json = ControllerTestSupport.Json(await controller.CallApiState(() => throw new InvalidStateException("state")));

        Assert.Equal(409, controller.Response.StatusCode);
        Assert.Equal("InvalidStateException", json.GetProperty("error").GetString());
    }

    [Fact]
    public async Task ApiState_UnexpectedException_Propagates()
    {
        await Assert.ThrowsAsync<InvalidOperationException>(() => Create().CallApiState(() => throw new InvalidOperationException()));
    }
}
