using HotelReservation.Application.Common.Interfaces;

namespace HotelReservation.Application.Tests.TestSupport;

/// <summary>Transaction scope double that records commit and dispose calls.</summary>
internal sealed class FakeTransactionScope : ILocalTransactionScope
{
    public int CommitCount { get; private set; }

    public bool Disposed { get; private set; }

    public Task CommitAsync(CancellationToken cancellationToken)
    {
        CommitCount++;
        return Task.CompletedTask;
    }

    public ValueTask DisposeAsync()
    {
        Disposed = true;
        return ValueTask.CompletedTask;
    }
}

/// <summary>Unit of work double; returns a recordable scope, or null to simulate an ambient transaction.</summary>
internal sealed class FakeUnitOfWork : IUnitOfWork
{
    public FakeUnitOfWork(bool ambientTransaction = false)
    {
        Scope = ambientTransaction ? null : new FakeTransactionScope();
    }

    public FakeTransactionScope? Scope { get; }

    public int BeginCount { get; private set; }

    public Task<ILocalTransactionScope?> BeginLocalTransactionAsync(CancellationToken cancellationToken)
    {
        BeginCount++;
        return Task.FromResult<ILocalTransactionScope?>(Scope);
    }
}

/// <summary>Audit log double that records every call as a readable string.</summary>
internal sealed class RecordingAuditLog : IAuditLog
{
    public List<string> Entries { get; } = new();

    public void CreateReservation(long reservationId, long roomId) => Entries.Add($"create:{reservationId}:{roomId}");

    public void Payment(long invoiceId, long paymentId, string amount) => Entries.Add($"payment:{invoiceId}:{paymentId}:{amount}");

    public void Confirm(long reservationId) => Entries.Add($"confirm:{reservationId}");

    public void Cancel(long reservationId) => Entries.Add($"cancel:{reservationId}");

    public void CheckOut(long reservationId, long invoiceId) => Entries.Add($"checkout:{reservationId}:{invoiceId}");

    public void Availability(long roomTypeId, string checkIn, string checkOut, int rooms) =>
        Entries.Add($"availability:{roomTypeId}:{checkIn}:{checkOut}:{rooms}");

    public void CheckIn(long reservationId) => Entries.Add($"checkin:{reservationId}");

    public void Price(long roomTypeId, long ratePlanId, string total) => Entries.Add($"price:{roomTypeId}:{ratePlanId}:{total}");

    public void Invoice(long reservationId, long invoiceId) => Entries.Add($"invoice:{reservationId}:{invoiceId}");
}

/// <summary>Business date double returning a fixed hotel business date.</summary>
internal sealed class FakeBusinessDateService : IBusinessDateService
{
    public DateTime Date { get; set; } = new(2025, 6, 13);

    public DateTime Today() => Date;
}
