using Xunit;
using System.Text.Json;
using HotelReservation.API.Controllers.Common;
using HotelReservation.Application.Billing;
using HotelReservation.Application.Billing.Pdf;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.FrontDesk;
using HotelReservation.Application.Identity;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Pricing;
using HotelReservation.Application.Reservations;
using HotelReservation.Application.Availability;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.ViewFeatures;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Primitives;

namespace HotelReservation.API.Tests.TestSupport;

internal sealed class NullTempDataProvider : ITempDataProvider
{
    public IDictionary<string, object> LoadTempData(HttpContext context) => new Dictionary<string, object>();

    public void SaveTempData(HttpContext context, IDictionary<string, object> values)
    {
    }
}

internal sealed class StubTempDataFactory : ITempDataDictionaryFactory
{
    public StubTempDataFactory(ITempDataDictionary instance) => Instance = instance;

    public ITempDataDictionary Instance { get; }

    public ITempDataDictionary GetTempData(HttpContext context) => Instance;
}

internal static class ControllerTestSupport
{
    /// <summary>Attaches an HttpContext carrying query/form values and a TempData store to the controller.</summary>
    public static T Attach<T>(T controller, IDictionary<string, string>? query = null, IDictionary<string, string>? form = null)
        where T : Controller
    {
        var services = new ServiceCollection();
        var context = new DefaultHttpContext();
        var tempData = new TempDataDictionary(context, new NullTempDataProvider());
        services.AddSingleton<ITempDataDictionaryFactory>(new StubTempDataFactory(tempData));
        context.RequestServices = services.BuildServiceProvider();

        if (query is not null)
        {
            context.Request.Query = new QueryCollection(query.ToDictionary(k => k.Key, k => new StringValues(k.Value)));
        }

        if (form is not null)
        {
            context.Request.ContentType = "application/x-www-form-urlencoded";
            context.Request.Form = new FormCollection(form.ToDictionary(k => k.Key, k => new StringValues(k.Value)));
        }

        controller.ControllerContext = new ControllerContext { HttpContext = context };
        controller.TempData = tempData;
        return controller;
    }

    public static JsonElement Json(IActionResult result)
    {
        var content = Assert.IsType<ContentResult>(result);
        Assert.Equal("application/json", content.ContentType);
        return JsonDocument.Parse(content.Content!).RootElement.Clone();
    }
}

internal sealed class FakeReservationService : IReservationService
{
    public Func<long, Task<Reservation>>? Confirm { get; set; }

    public Func<long, Task<Reservation>>? Cancel { get; set; }

    public Func<long, Task<ReservationDetailDto>>? Detail { get; set; }

    public Func<CreateReservationCommand, Task<Reservation>>? Create { get; set; }

    public CreateReservationCommand? LastCreateCommand { get; private set; }

    public int CreateCallCount { get; private set; }

    public Task<Reservation> ConfirmReservationAsync(long reservationId, CancellationToken cancellationToken) => Confirm!(reservationId);

    public Task<Reservation> CancelReservationAsync(long reservationId, CancellationToken cancellationToken) => Cancel!(reservationId);

    public Task<Reservation> CreateReservationAsync(CreateReservationCommand command, CancellationToken cancellationToken)
    {
        CreateCallCount++;
        LastCreateCommand = command;
        return Create is null ? throw new NotImplementedException() : Create(command);
    }

    public Task<ReservationDetailDto> GetReservationDetailAsync(long reservationId, CancellationToken cancellationToken) => Detail!(reservationId);

    public Func<Task<List<Reservation>>>? FindAll { get; set; }

    public Task<List<Reservation>> FindAllReservationsAsync(CancellationToken cancellationToken) =>
        FindAll is null ? Task.FromResult(new List<Reservation>()) : FindAll();
}

internal sealed class FakeAvailabilityService : IAvailabilityService
{
    public Func<long, DateTime, DateTime, Task<IReadOnlyList<Room>>>? Check { get; set; }

    public Task<IReadOnlyList<Room>> CheckAvailabilityAsync(long roomTypeId, DateTime checkInDate, DateTime checkOutDate, CancellationToken cancellationToken) =>
        Check!(roomTypeId, checkInDate, checkOutDate);
}

internal sealed class FakePricingEngine : IPricingEngine
{
    public Func<long, long, DateTime, DateTime, Task<PriceBreakdownDto>>? Calculate { get; set; }

    public List<(long RoomTypeId, long RatePlanId, DateTime CheckIn, DateTime CheckOut)> Calls { get; } = new();

    public CancellationToken? LastToken { get; private set; }

    public Task<PriceBreakdownDto> CalculateReservationPriceAsync(long roomTypeId, long ratePlanId, DateTime checkInDate, DateTime checkOutDate, CancellationToken cancellationToken)
    {
        Calls.Add((roomTypeId, ratePlanId, checkInDate, checkOutDate));
        LastToken = cancellationToken;
        return Calculate is null
            ? Task.FromResult(new PriceBreakdownDto(0m, 0m))
            : Calculate(roomTypeId, ratePlanId, checkInDate, checkOutDate);
    }
}

internal sealed class FakeBillingService : IBillingService
{
    public Func<RecordPaymentCommand, Task<PaymentDto>>? Pay { get; set; }

    public Func<long, Task<InvoiceDetailDto>>? Detail { get; set; }

    public Func<long, Task<Reservation>>? InvoiceReservation { get; set; }

    public Func<long, Task<byte[]>>? Pdf { get; set; }

    public Func<long, Task<Invoice>>? GenerateInvoice { get; set; }

    public Func<Task<IReadOnlyList<InvoiceRowDto>>>? ListRows { get; set; }

    public Task<IReadOnlyList<InvoiceRowDto>> ListInvoiceRowsAsync(CancellationToken cancellationToken) =>
        ListRows is null ? Task.FromResult<IReadOnlyList<InvoiceRowDto>>(new List<InvoiceRowDto>()) : ListRows();

    public Task<PaymentDto> RecordPaymentAsync(RecordPaymentCommand command, CancellationToken cancellationToken) => Pay!(command);

    public Task<InvoiceDetailDto> GetInvoiceDetailAsync(long invoiceId, CancellationToken cancellationToken) => Detail!(invoiceId);

    public Task<Reservation> GetInvoiceReservationAsync(long reservationId, CancellationToken cancellationToken) => InvoiceReservation!(reservationId);

    public Task<Invoice> GenerateInvoiceAsync(long reservationId, CancellationToken cancellationToken) =>
        GenerateInvoice is null ? throw new NotImplementedException() : GenerateInvoice(reservationId);

    public Task<byte[]> GenerateInvoicePdfAsync(long invoiceId, CancellationToken cancellationToken) => Pdf!(invoiceId);

    public Task<IReadOnlyList<InvoiceLineItemDto>> FindByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken) =>
        throw new NotImplementedException();

    public Task<IReadOnlyList<PaymentDto>> FindPaymentsByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken) =>
        throw new NotImplementedException();

    public Task<Invoice?> FindByReservationIdAsync(long reservationId, CancellationToken cancellationToken) =>
        throw new NotImplementedException();

    public Task<bool> ExistsByReservationIdAsync(long reservationId, CancellationToken cancellationToken) =>
        throw new NotImplementedException();

    public Task<IReadOnlyList<PaymentDto>> FindByInvoiceIdAndPaymentStatusAsync(long invoiceId, PaymentStatus status, CancellationToken cancellationToken) =>
        throw new NotImplementedException();

    public Task<decimal> RemainingBalanceAsync(Invoice invoice, CancellationToken cancellationToken) => throw new NotImplementedException();
}

/// <summary>Configurable check-in service double; unconfigured operations throw <see cref="NotSupportedException"/>.</summary>
internal sealed class FakeCheckInService : ICheckInService
{
    public Func<long, Task<Reservation>>? CheckIn { get; set; }

    public Func<long, Task<Invoice>>? CheckOut { get; set; }

    public List<long> CheckInCalls { get; } = new();

    public List<long> CheckOutCalls { get; } = new();

    public CancellationToken? LastToken { get; private set; }

    public Task<Reservation> ProcessCheckInAsync(long reservationId, CancellationToken cancellationToken)
    {
        CheckInCalls.Add(reservationId);
        LastToken = cancellationToken;
        return CheckIn is null ? throw new NotSupportedException() : CheckIn(reservationId);
    }

    public Task<Invoice> ProcessCheckOutAsync(long reservationId, CancellationToken cancellationToken)
    {
        CheckOutCalls.Add(reservationId);
        LastToken = cancellationToken;
        return CheckOut is null ? throw new NotSupportedException() : CheckOut(reservationId);
    }
}

internal sealed class FakeFolioRenderer : IInvoiceFolioRenderer
{
    public string RenderPrintFolio(InvoiceDetailDto detail, Reservation reservation) => "FOLIO:" + detail.Invoice.InvoiceId + ":" + reservation.ReservationId;

    public string RenderErrorPage(string message) => "ERROR:" + message;

    public string RenderForbiddenPage() => "FORBIDDEN";

    public string RenderHelpPage() => "HELP";
}

internal sealed class FakeMasterDataService : IMasterDataService
{
    public Func<SaveGuestCommand, Task<(Guest, bool)>>? SaveGuest { get; set; }

    public Func<SaveRatePlanCommand, Task<RatePlan>>? SaveRatePlan { get; set; }

    public Func<SaveRoomCommand, Task<Room>>? SaveRoom { get; set; }

    public Func<SaveRoomTypeCommand, Task<(RoomType, bool)>>? SaveRoomType { get; set; }

    public Func<SaveSeasonalRateCommand, Task<(SeasonalRate, bool)>>? SaveSeasonal { get; set; }

    public object? LastCommand { get; private set; }

    public Func<Task<IReadOnlyList<SeasonalRate>>>? ListSeasonal { get; set; }

    public Func<Task<IReadOnlyList<RoomTypeDto>>>? ListTypes { get; set; }

    public Func<Task<IReadOnlyList<RatePlanDto>>>? ListRatePlans { get; set; }

    public Func<Task<IReadOnlyList<GuestDto>>>? ListGuests { get; set; }

    public Func<Task<IReadOnlyList<RoomDto>>>? ListRooms { get; set; }

    public Func<Task<IReadOnlyList<Room>>>? ListRoomsWithRoomType { get; set; }

    public List<string> Calls { get; } = new();

    public CancellationToken? LastListToken { get; private set; }

    public Task<IReadOnlyList<RatePlanDto>> ListRatePlansAsync(CancellationToken cancellationToken)
    {
        Calls.Add(nameof(ListRatePlansAsync));
        LastListToken = cancellationToken;
        return ListRatePlans is null
            ? Task.FromResult<IReadOnlyList<RatePlanDto>>(new List<RatePlanDto>())
            : ListRatePlans();
    }

    /// <inheritdoc />
    public Task<IReadOnlyList<SeasonalRate>> ListSeasonalRatesAsync(CancellationToken cancellationToken)
    {
        Calls.Add(nameof(ListSeasonalRatesAsync));
        LastListToken = cancellationToken;
        return ListSeasonal is null
            ? Task.FromResult<IReadOnlyList<SeasonalRate>>(new List<SeasonalRate>())
            : ListSeasonal();
    }

    public Task<IReadOnlyList<RoomTypeDto>> ListRoomTypesAsync(CancellationToken cancellationToken)
    {
        Calls.Add(nameof(ListRoomTypesAsync));
        LastListToken = cancellationToken;
        return ListTypes is null
            ? Task.FromResult<IReadOnlyList<RoomTypeDto>>(new List<RoomTypeDto>())
            : ListTypes();
    }

    public Task<IReadOnlyList<GuestDto>> ListGuestsAsync(CancellationToken cancellationToken)
    {
        Calls.Add(nameof(ListGuestsAsync));
        LastListToken = cancellationToken;
        return ListGuests is null
            ? Task.FromResult<IReadOnlyList<GuestDto>>(new List<GuestDto>())
            : ListGuests();
    }

    public Task<IReadOnlyList<RoomDto>> ListRoomsAsync(CancellationToken cancellationToken)
    {
        Calls.Add(nameof(ListRoomsAsync));
        LastListToken = cancellationToken;
        return ListRooms is null
            ? Task.FromResult<IReadOnlyList<RoomDto>>(new List<RoomDto>())
            : ListRooms();
    }

    public Task<IReadOnlyList<Room>> ListRoomsWithRoomTypeAsync(CancellationToken cancellationToken)
    {
        Calls.Add(nameof(ListRoomsWithRoomTypeAsync));
        LastListToken = cancellationToken;
        return ListRoomsWithRoomType is null
            ? Task.FromResult<IReadOnlyList<Room>>(new List<Room>())
            : ListRoomsWithRoomType();
    }

    public Task<(SeasonalRate SeasonalRate, bool IsNew)> SaveSeasonalRateFromCommandAsync(SaveSeasonalRateCommand command, CancellationToken cancellationToken)
    {
        LastCommand = command;
        return SaveSeasonal!(command);
    }

    public Task<Room> SaveRoomFromCommandAsync(SaveRoomCommand command, CancellationToken cancellationToken)
    {
        LastCommand = command;
        return SaveRoom!(command);
    }

    public Task<(Guest Guest, bool IsNew)> SaveGuestFromCommandAsync(SaveGuestCommand command, CancellationToken cancellationToken)
    {
        LastCommand = command;
        return SaveGuest!(command);
    }

    public Task<RatePlan> SaveRatePlanFromCommandAsync(SaveRatePlanCommand command, CancellationToken cancellationToken)
    {
        LastCommand = command;
        return SaveRatePlan!(command);
    }

    public Task<(RoomType RoomType, bool IsNew)> SaveRoomTypeFromCommandAsync(SaveRoomTypeCommand command, CancellationToken cancellationToken)
    {
        LastCommand = command;
        return SaveRoomType!(command);
    }

    public Task<Room> SaveRoomAsync(Room entity, CancellationToken cancellationToken) => throw new NotImplementedException();

    public Task<Guest> SaveGuestAsync(Guest entity, CancellationToken cancellationToken) => throw new NotImplementedException();

    public Task<RatePlan> SaveRatePlanAsync(RatePlan entity, CancellationToken cancellationToken) => throw new NotImplementedException();

    public Task<RoomType> SaveRoomTypeAsync(RoomType entity, CancellationToken cancellationToken) => throw new NotImplementedException();

    public Func<long, Task<IReadOnlyList<RatePlanDto>>>? FindRatePlansByRoomType { get; set; }

    public Task<IReadOnlyList<RatePlanDto>> FindRatePlansByRoomTypeIdAsync(long roomTypeId, CancellationToken cancellationToken)
    {
        Calls.Add(nameof(FindRatePlansByRoomTypeIdAsync));
        LastListToken = cancellationToken;
        return FindRatePlansByRoomType is null
            ? Task.FromResult<IReadOnlyList<RatePlanDto>>(new List<RatePlanDto>())
            : FindRatePlansByRoomType(roomTypeId);
    }

    public Task<SeasonalRate> SaveSeasonalRateAsync(SeasonalRate entity, CancellationToken cancellationToken) => throw new NotImplementedException();
}

internal sealed class FakeUserAdminService : IUserAdminService
{
    public Func<SaveUserCommand, Task>? Save { get; set; }

    public SaveUserCommand? LastCommand { get; private set; }

    public Task SaveUserAsync(SaveUserCommand command, CancellationToken cancellationToken)
    {
        LastCommand = command;
        return Save is null ? Task.CompletedTask : Save(command);
    }

    public Func<CancellationToken, Task<AdminUserListDto>>? ListUsers { get; set; }

    public Task<AdminUserListDto> ListUsersAsync(CancellationToken cancellationToken)
    {
        return ListUsers is null
            ? Task.FromResult(new AdminUserListDto(Array.Empty<UserDto>(), Array.Empty<string>()))
            : ListUsers(cancellationToken);
    }
}
