using System.Data.SqlClient;
using HotelReservation.Infrastructure.Configuration;
using HotelReservation.Infrastructure.Repositories.Read;
using Xunit;

namespace HotelReservation.Infrastructure.Tests.Repositories;

/// <summary>
/// Dapper read repositories require a SQL Server connection (<see cref="IConnectionFactory"/> returns a concrete
/// <see cref="SqlConnection"/>), so these tests cover the guard clauses and the connection/cancellation contract
/// without any live database. Result mapping is exercised by SQL Server based integration tests, not here.
/// </summary>
public sealed class ReadRepositoryTests
{
    private sealed class CountingConnectionFactory : IConnectionFactory
    {
        public int Created { get; private set; }

        public SqlConnection CreateConnection()
        {
            Created++;
            // Never reachable: every test cancels the token before the connection is opened.
            return new SqlConnection("Server=tcp:127.0.0.1,1;Database=Hotel;Connect Timeout=1;");
        }
    }

    private static CancellationToken Cancelled()
    {
        var cts = new CancellationTokenSource();
        cts.Cancel();
        return cts.Token;
    }

    [Fact]
    public void Constructors_NullConnectionFactory_Throw()
    {
        Assert.Throws<ArgumentNullException>(() => new PricingReadRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new ReservationReadRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new InvoiceReadRepository(null!));
        Assert.Throws<ArgumentNullException>(() => new UserReadRepository(null!));
    }

    [Fact]
    public async Task PricingReadRepository_FindAllSeasonalRates_CancelledToken_ThrowsAndCreatesOneConnection()
    {
        var factory = new CountingConnectionFactory();
        var repository = new PricingReadRepository(factory);

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => repository.FindAllSeasonalRatesAsync(Cancelled()));

        Assert.Equal(1, factory.Created);
    }

    [Fact]
    public async Task ReservationReadRepository_FindAll_CancelledToken_ThrowsAndCreatesOneConnection()
    {
        var factory = new CountingConnectionFactory();
        var repository = new ReservationReadRepository(factory);

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => repository.FindAllAsync(Cancelled()));

        Assert.Equal(1, factory.Created);
    }

    [Fact]
    public async Task InvoiceReadRepository_FindAll_CancelledToken_ThrowsAndCreatesOneConnection()
    {
        var factory = new CountingConnectionFactory();
        var repository = new InvoiceReadRepository(factory);

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => repository.FindAllAsync(Cancelled()));

        Assert.Equal(1, factory.Created);
    }

    [Fact]
    public async Task UserReadRepository_FindAll_CancelledToken_ThrowsAndCreatesOneConnection()
    {
        var factory = new CountingConnectionFactory();
        var repository = new UserReadRepository(factory);

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => repository.FindAllAsync(Cancelled()));

        Assert.Equal(1, factory.Created);
    }

    [Fact]
    public void UserReadRepository_FindAllSql_DoesNotSelectPasswordHashAndOrdersByUsername()
    {
        var sql = (string)typeof(UserReadRepository)
            .GetField("FindAllUsersSql", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static)!
            .GetRawConstantValue()!;

        Assert.DoesNotContain("password", sql, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("ORDER BY u.username", sql, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("AS UserRoleCode", sql);
    }
}
