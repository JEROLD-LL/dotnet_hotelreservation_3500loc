using HotelReservation.API.Options;
using Xunit;

namespace HotelReservation.API.Tests.Options;

[Collection("HOTEL_DB environment variable")]
public sealed class ConnectionStringOptionsTests : IDisposable
{
    private readonly string? _original = Environment.GetEnvironmentVariable(ConnectionStringOptions.EnvironmentVariableName);

    public ConnectionStringOptionsTests()
    {
        Environment.SetEnvironmentVariable(ConnectionStringOptions.EnvironmentVariableName, null);
    }

    public void Dispose()
    {
        Environment.SetEnvironmentVariable(ConnectionStringOptions.EnvironmentVariableName, _original);
    }

    [Fact]
    public void Resolve_EnvironmentVariableSet_TakesPrecedenceOverConfiguration()
    {
        Environment.SetEnvironmentVariable(ConnectionStringOptions.EnvironmentVariableName, "Server=env;");
        var options = new ConnectionStringOptions { DefaultConnection = "Server=config;" };

        Assert.Equal("Server=env;", options.Resolve());
    }

    [Fact]
    public void Resolve_NoEnvironmentVariable_UsesConfiguredConnection()
    {
        var options = new ConnectionStringOptions { DefaultConnection = "Server=config;" };

        Assert.Equal("Server=config;", options.Resolve());
    }

    [Fact]
    public void Resolve_NothingConfigured_Throws()
    {
        var ex = Assert.Throws<InvalidOperationException>(() => new ConnectionStringOptions().Resolve());

        Assert.Equal("HotelDbContext connection string is missing.", ex.Message);
    }

    [Fact]
    public void Constants_MatchConfigurationContract()
    {
        Assert.Equal("ConnectionStrings", ConnectionStringOptions.SectionName);
        Assert.Equal("HOTEL_DB", ConnectionStringOptions.EnvironmentVariableName);
    }
}
