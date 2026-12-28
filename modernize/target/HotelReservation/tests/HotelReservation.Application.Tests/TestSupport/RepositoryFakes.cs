using HotelReservation.Application.Billing;
using HotelReservation.Application.Billing.Pdf;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Identity;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Pricing;
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.Tests.TestSupport;

internal sealed class FakeGuestRepository : IGuestRepository
{
    public Dictionary<long, Guest> Store { get; } = new();

    public Guest? Saved { get; private set; }

    public Task<Guest?> FindByIdAsync(long guestId, CancellationToken cancellationToken) =>
        Task.FromResult(Store.TryGetValue(guestId, out var g) ? g : null);

    public Task<List<Guest>> FindAllAsync(CancellationToken cancellationToken) =>
        Task.FromResult(Store.Values.OrderBy(g => g.GuestId).ToList());

    public Task<Guest> SaveAsync(Guest entity, CancellationToken cancellationToken)
    {
        Saved = entity;
        if (entity.GuestId == 0)
        {
            entity.GuestId = 100;
        }

        return Task.FromResult(entity);
    }
}

internal sealed class FakeRoomRepository : IRoomRepository
{
    public Dictionary<long, Room> Store { get; } = new();

    public Room? Saved { get; private set; }

    public List<Room> ByTypeResult { get; } = new();

    public IList<RoomStatus>? RequestedStatuses { get; private set; }

    public Task<Room?> FindByIdAsync(long roomId, CancellationToken cancellationToken) =>
        Task.FromResult(Store.TryGetValue(roomId, out var r) ? r : null);

    public Task<Room?> LockByIdAsync(long roomId, CancellationToken cancellationToken) =>
        Task.FromResult(Store.TryGetValue(roomId, out var r) ? r : null);

    public Task<List<Room>> FindAllAsync(CancellationToken cancellationToken) =>
        Task.FromResult(Store.Values.OrderBy(r => r.RoomNumber).ToList());

    public Task<Room> SaveAsync(Room entity, CancellationToken cancellationToken)
    {
        Saved = entity;
        return Task.FromResult(entity);
    }

    public Task<IReadOnlyList<Room>> FindByRoomTypeIdAndRoomStatusInAsync(
        long roomTypeId, IList<RoomStatus> statuses, CancellationToken cancellationToken)
    {
        RequestedStatuses = statuses;
        return Task.FromResult<IReadOnlyList<Room>>(ByTypeResult.Where(r => r.RoomType.RoomTypeId == roomTypeId).ToList());
    }
}

internal sealed class FakeRatePlanRepository : IRatePlanRepository
{
    public Dictionary<long, RatePlan> Store { get; } = new();

    public RatePlan? Saved { get; private set; }

    public Task<RatePlan?> FindByIdAsync(long ratePlanId, CancellationToken cancellationToken) =>
        Task.FromResult(Store.TryGetValue(ratePlanId, out var r) ? r : null);

    public Task<List<RatePlan>> FindAllAsync(CancellationToken cancellationToken) =>
        Task.FromResult(Store.Values.OrderBy(p => p.RatePlanId).ToList());

    public Task<RatePlan> SaveAsync(RatePlan entity, CancellationToken cancellationToken)
    {
        Saved = entity;
        return Task.FromResult(entity);
    }
}

internal sealed class FakeRoomTypeRepository : IRoomTypeRepository
{
    public Dictionary<long, RoomType> Store { get; } = new();

    public RoomType? Saved { get; private set; }

    public Task<RoomType?> FindByIdAsync(long roomTypeId, CancellationToken cancellationToken) =>
        Task.FromResult(Store.TryGetValue(roomTypeId, out var r) ? r : null);

    public Task<List<RoomType>> FindAllAsync(CancellationToken cancellationToken) =>
        Task.FromResult(Store.Values.OrderBy(t => t.RoomTypeId).ToList());

    public Task<RoomType> SaveAsync(RoomType entity, CancellationToken cancellationToken)
    {
        Saved = entity;
        if (entity.RoomTypeId == 0)
        {
            entity.RoomTypeId = 500;
        }

        return Task.FromResult(entity);
    }
}

internal sealed class FakeSeasonalRateRepository : ISeasonalRateRepository
{
    public Dictionary<long, SeasonalRate> Store { get; } = new();

    public SeasonalRate? Saved { get; private set; }

    public Task<SeasonalRate?> FindByIdAsync(long seasonalRateId, CancellationToken cancellationToken) =>
        Task.FromResult(Store.TryGetValue(seasonalRateId, out var r) ? r : null);

    public Task<SeasonalRate> SaveAsync(SeasonalRate entity, CancellationToken cancellationToken)
    {
        Saved = entity;
        return Task.FromResult(entity);
    }
}

internal sealed class FakePricingReadRepository : IPricingReadRepository
{
    public List<SeasonalRate> SeasonalRates { get; } = new();

    public List<RatePlan> RatePlans { get; } = new();

    public Task<IReadOnlyList<SeasonalRate>> FindAllSeasonalRatesAsync(CancellationToken cancellationToken) =>
        Task.FromResult<IReadOnlyList<SeasonalRate>>(SeasonalRates.ToList());

    public Task<IReadOnlyList<SeasonalRate>> FindSeasonalRatesByRoomTypeIdAsync(long roomTypeId, CancellationToken cancellationToken) =>
        Task.FromResult<IReadOnlyList<SeasonalRate>>(SeasonalRates.Where(s => s.RoomTypeId == roomTypeId).ToList());

    public Task<IReadOnlyList<RatePlan>> FindRatePlansByRoomTypeIdAsync(long roomTypeId, CancellationToken cancellationToken) =>
        Task.FromResult<IReadOnlyList<RatePlan>>(RatePlans.Where(p => p.RoomTypeId == roomTypeId).ToList());
}

internal sealed class FakeReservationReadRepository : IReservationReadRepository
{
    public Dictionary<long, Reservation> Store { get; } = new();

    public Dictionary<long, List<Reservation>> ByRoom { get; } = new();

    public Task<Reservation?> FindByIdAsync(long reservationId, CancellationToken cancellationToken) =>
        Task.FromResult(Store.TryGetValue(reservationId, out var r) ? r : null);

    public Task<List<Reservation>> FindAllAsync(CancellationToken cancellationToken) =>
        Task.FromResult(Store.Values.ToList());

    public Task<List<Reservation>> FindByRoomIdAndBookingStatusInAsync(
        long roomId, IList<BookingStatus> statuses, CancellationToken cancellationToken) =>
        Task.FromResult(ByRoom.TryGetValue(roomId, out var list) ? list.ToList() : new List<Reservation>());
}

internal sealed class FakeReservationWriteRepository : IReservationWriteRepository
{
    public List<Reservation> Overlapping { get; } = new();

    public Reservation? Saved { get; private set; }

    public long NextId { get; set; } = 77;

    public IReadOnlyList<BookingStatus>? LockedStatuses { get; private set; }

    public (long RoomId, DateTime In, DateTime Out)? LockRequest { get; private set; }

    public Task<IReadOnlyList<Reservation>> FindByRoomIdAndBookingStatusInAsync(
        long roomId, IList<BookingStatus> statuses, CancellationToken cancellationToken) =>
        Task.FromResult<IReadOnlyList<Reservation>>(new List<Reservation>());

    public Task<IReadOnlyList<Reservation>> LockOverlappingAsync(
        long roomId, DateTime checkInDate, DateTime checkOutDate, IReadOnlyList<BookingStatus> statuses, CancellationToken cancellationToken)
    {
        LockRequest = (roomId, checkInDate, checkOutDate);
        LockedStatuses = statuses;
        return Task.FromResult<IReadOnlyList<Reservation>>(Overlapping.ToList());
    }

    public Task<Reservation> SaveAsync(Reservation entity, CancellationToken cancellationToken)
    {
        Saved = entity;
        if (entity.ReservationId == 0)
        {
            entity.ReservationId = NextId;
        }

        return Task.FromResult(entity);
    }
}

internal sealed class FakePricingEngine : IPricingEngine
{
    public PriceBreakdownDto Result { get; set; } = new(100m, 300m);

    public (long RoomTypeId, long RatePlanId, DateTime In, DateTime Out)? Request { get; private set; }

    public Task<PriceBreakdownDto> CalculateReservationPriceAsync(
        long roomTypeId, long ratePlanId, DateTime checkInDate, DateTime checkOutDate, CancellationToken cancellationToken)
    {
        Request = (roomTypeId, ratePlanId, checkInDate, checkOutDate);
        return Task.FromResult(Result);
    }
}

internal sealed class FakeInvoiceWriteRepository : IInvoiceWriteRepository
{
    public Dictionary<long, Invoice> Store { get; } = new();

    public Invoice? Saved { get; private set; }

    public Task<Invoice?> FindByIdAsync(long invoiceId, CancellationToken cancellationToken) =>
        Task.FromResult(Store.TryGetValue(invoiceId, out var i) ? i : null);

    public Task<Invoice> SaveAsync(Invoice entity, CancellationToken cancellationToken)
    {
        Saved = entity;
        return Task.FromResult(entity);
    }
}

internal sealed class FakeInvoiceReadRepository : IInvoiceReadRepository
{
    public Dictionary<long, Invoice> ByReservation { get; } = new();

    public Task<Invoice?> FindByReservationIdAsync(long reservationId, CancellationToken cancellationToken) =>
        Task.FromResult(ByReservation.TryGetValue(reservationId, out var i) ? i : null);

    public Task<bool> ExistsByReservationIdAsync(long reservationId, CancellationToken cancellationToken) =>
        Task.FromResult(ByReservation.ContainsKey(reservationId));

    public Task<List<Invoice>> FindAllAsync(CancellationToken cancellationToken) =>
        Task.FromResult(ByReservation.Values.ToList());
}

internal sealed class FakePaymentRepository : IPaymentReadRepository, IPaymentWriteRepository
{
    public List<Payment> Payments { get; } = new();

    public Payment? Saved { get; private set; }

    public Task<IReadOnlyList<Payment>> FindByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken) =>
        Task.FromResult<IReadOnlyList<Payment>>(Payments.Where(p => p.InvoiceId == invoiceId).ToList());

    public Task<IReadOnlyList<Payment>> FindByInvoiceIdAndPaymentStatusAsync(
        long invoiceId, PaymentStatus status, CancellationToken cancellationToken)
    {
        var code = StatusCodec.Code(status);
        return Task.FromResult<IReadOnlyList<Payment>>(
            Payments.Where(p => p.InvoiceId == invoiceId && p.PaymentStatusCode == code).ToList());
    }

    public Task<Payment> SaveAsync(Payment entity, CancellationToken cancellationToken)
    {
        Saved = entity;
        if (entity.PaymentId == 0)
        {
            entity.PaymentId = 900;
        }

        Payments.Add(entity);
        return Task.FromResult(entity);
    }
}

internal sealed class FakeInvoiceLineItemReadRepository : IInvoiceLineItemReadRepository
{
    public List<InvoiceLineItem> Items { get; } = new();

    public Task<IReadOnlyList<InvoiceLineItem>> FindByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken) =>
        Task.FromResult<IReadOnlyList<InvoiceLineItem>>(Items.Where(i => i.InvoiceId == invoiceId).ToList());
}

internal sealed class FakeInvoicePdfGenerator : IInvoicePdfGenerator
{
    public byte[] Bytes { get; set; } = { 1, 2, 3 };

    public (Invoice Invoice, int Lines, int Payments)? Request { get; private set; }

    public byte[] Generate(Invoice invoice, IList<InvoiceLineItem> lines, IList<Payment> payments)
    {
        Request = (invoice, lines.Count, payments.Count);
        return Bytes;
    }
}

internal sealed class FakeUserRepository : IUserRepository
{
    public Dictionary<long, User> Store { get; } = new();

    public User? Saved { get; private set; }

    public Task<User?> FindByIdAsync(long userId, CancellationToken cancellationToken) =>
        Task.FromResult(Store.TryGetValue(userId, out var u) ? u : null);

    public Task<User> SaveAsync(User entity, CancellationToken cancellationToken)
    {
        Saved = entity;
        return Task.FromResult(entity);
    }
}
