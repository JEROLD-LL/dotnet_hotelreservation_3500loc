using HotelReservation.Infrastructure.Repositories;
using HotelReservation.Infrastructure.Services.Transactions;
using HotelReservation.Infrastructure.Tests.TestSupport;
using Microsoft.EntityFrameworkCore.Storage;
using Xunit;

namespace HotelReservation.Infrastructure.Tests.Repositories;

public sealed class UnitOfWorkTests
{
    private sealed class FakeTransaction : IDbContextTransaction
    {
        public Guid TransactionId { get; } = Guid.NewGuid();

        public int Commits { get; private set; }

        public int Disposals { get; private set; }

        public void Commit() => Commits++;

        public Task CommitAsync(CancellationToken cancellationToken = default)
        {
            Commits++;
            return Task.CompletedTask;
        }

        public void Rollback()
        {
        }

        public Task RollbackAsync(CancellationToken cancellationToken = default) => Task.CompletedTask;

        public void Dispose() => Disposals++;

        public ValueTask DisposeAsync()
        {
            Disposals++;
            return ValueTask.CompletedTask;
        }
    }

    [Fact]
    public void Constructor_NullContext_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => new UnitOfWork(null!));
    }

    [Fact]
    public async Task BeginLocalTransaction_NoAmbientTransaction_ReturnsScope()
    {
        using var db = DbFactory.Create();

        var scope = await new UnitOfWork(db).BeginLocalTransactionAsync(CancellationToken.None);

        Assert.NotNull(scope);
        Assert.IsType<LocalTransactionScope>(scope);
        await scope!.DisposeAsync();
    }

    [Fact]
    public void LocalTransactionScope_NullTransaction_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => new LocalTransactionScope(null!));
    }

    [Fact]
    public async Task LocalTransactionScope_CommitAndDispose_DelegateToTransaction()
    {
        var tx = new FakeTransaction();
        var scope = new LocalTransactionScope(tx);

        await scope.CommitAsync(CancellationToken.None);
        await scope.DisposeAsync();

        Assert.Equal(1, tx.Commits);
        Assert.Equal(1, tx.Disposals);
    }

    [Fact]
    public void LocalTransactionScope_CompleteWithTransaction_Commits()
    {
        var tx = new FakeTransaction();

        LocalTransactionScope.Complete(tx);

        Assert.Equal(1, tx.Commits);
    }

    [Fact]
    public void LocalTransactionScope_CompleteWithNull_DoesNothing()
    {
        LocalTransactionScope.Complete(null);
    }

    [Fact]
    public void LocalTransactionScope_BeginNullContext_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => LocalTransactionScope.Begin(null!));
    }

    [Fact]
    public void LocalTransactionScope_BeginWithoutAmbientTransaction_StartsTransaction()
    {
        using var db = DbFactory.Create();

        var tx = LocalTransactionScope.Begin(db);

        Assert.NotNull(tx);
        tx!.Dispose();
    }
}
