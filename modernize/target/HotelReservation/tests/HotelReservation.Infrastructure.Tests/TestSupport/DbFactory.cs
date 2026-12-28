using HotelReservation.Infrastructure.Persistence.Contexts;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Diagnostics;

namespace HotelReservation.Infrastructure.Tests.TestSupport;

internal static class DbFactory
{
    /// <summary>Creates an isolated in-memory HotelDbContext (transactions ignored rather than rejected).</summary>
    public static HotelDbContext Create(string? name = null)
    {
        var options = new DbContextOptionsBuilder<HotelDbContext>()
            .UseInMemoryDatabase(name ?? Guid.NewGuid().ToString())
            .ConfigureWarnings(w => w.Ignore(InMemoryEventId.TransactionIgnoredWarning))
            .Options;
        return new HotelDbContext(options);
    }
}
