using HotelReservation.Application.FrontDesk;
using Xunit;

namespace HotelReservation.Application.Tests.FrontDesk;

public sealed class FrontDeskWorkflowFacadeTests
{
    private sealed class CountingDisposable : IDisposable
    {
        public int DisposeCount { get; private set; }

        public void Dispose() => DisposeCount++;
    }

    [Fact]
    public void Constructor_NullDb_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => new FrontDeskWorkflowFacade(null!));
    }

    [Fact]
    public void Dispose_Once_DisposesUnderlyingResource()
    {
        var db = new CountingDisposable();
        var facade = new FrontDeskWorkflowFacade(db);

        facade.Dispose();

        Assert.Equal(1, db.DisposeCount);
    }

    [Fact]
    public void Dispose_CalledTwice_DisposesUnderlyingResourceOnlyOnce()
    {
        var db = new CountingDisposable();
        var facade = new FrontDeskWorkflowFacade(db);

        facade.Dispose();
        facade.Dispose();

        Assert.Equal(1, db.DisposeCount);
    }
}
