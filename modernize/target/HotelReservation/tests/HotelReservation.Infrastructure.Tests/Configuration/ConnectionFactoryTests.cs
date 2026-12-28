using HotelReservation.Infrastructure.Configuration;
using Microsoft.Extensions.Options;
using Xunit;

namespace HotelReservation.Infrastructure.Tests.Configuration;

[Collection("HOTEL_DB environment variable")]
public sealed class ConnectionFactoryTests : IDisposable
{
    private readonly string? _original = Environment.GetEnvironmentVariable("HOTEL_DB");

    public ConnectionFactoryTests()
    {
        Environment.SetEnvironmentVariable("HOTEL_DB", null);
    }

    public void Dispose()
    {
        Environment.SetEnvironmentVariable("HOTEL_DB", _original);
    }

    private static IOptions<DatabaseOptions> Options(string connection) =>
        Microsoft.Extensions.Options.Options.Create(new DatabaseOptions { DefaultConnection = connection });

    [Fact]
    public void Constructor_NullOptions_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => new ConnectionFactory(null!));
    }

    [Fact]
    public void CreateConnection_ConfiguredConnection_UsesDefaultConnection()
    {
        var factory = new ConnectionFactory(Options("Server=config;Database=Hotel;"));

        using var connection = factory.CreateConnection();

        Assert.Contains("config", connection.ConnectionString);
    }

    [Fact]
    public void CreateConnection_EnvironmentVariable_OverridesConfiguration()
    {
        Environment.SetEnvironmentVariable("HOTEL_DB", "Server=env;Database=Hotel;");
        var factory = new ConnectionFactory(Options("Server=config;Database=Hotel;"));

        using var connection = factory.CreateConnection();

        Assert.Contains("env", connection.ConnectionString);
    }

    [Fact]
    public void CreateConnection_ReturnsNewUnopenedConnectionEachTime()
    {
        var factory = new ConnectionFactory(Options("Server=config;Database=Hotel;"));

        using var first = factory.CreateConnection();
        using var second = factory.CreateConnection();

        Assert.NotSame(first, second);
        Assert.Equal(System.Data.ConnectionState.Closed, first.State);
    }

    [Fact]
    public void Constructor_NoConnectionAnywhere_ThrowsWithGuidance()
    {
        var ex = Assert.Throws<InvalidOperationException>(() => new ConnectionFactory(Options("  ")));

        Assert.Contains("HOTEL_DB", ex.Message);
    }

    [Fact]
    public void DatabaseOptions_Defaults_AreEmptyAndSectionIsConnectionStrings()
    {
        Assert.Equal(string.Empty, new DatabaseOptions().DefaultConnection);
        Assert.Equal("ConnectionStrings", DatabaseOptions.SectionName);
    }
}
