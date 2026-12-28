// NEW IMPORTS WILL BE ADDED HERE
using System.Data.SqlClient;
using Microsoft.Extensions.Options;

namespace HotelReservation.Infrastructure.Configuration;

/// <summary>
/// Creates SQL Server connections. The HOTEL_DB environment variable takes precedence;
/// otherwise the "DefaultConnection" value from <see cref="DatabaseOptions"/> is used.
/// </summary>
public sealed class ConnectionFactory : IConnectionFactory
{
    // NEW CONSTANTS GO HERE

    private const string HotelDbEnvironmentVariable = "HOTEL_DB";

    // NEW ATTRIBUTES GO HERE

    private readonly string _connectionString;

    /// <summary>
    /// Initializes the factory and resolves the connection string once.
    /// </summary>
    /// <param name="options">Bound database options.</param>
    /// <exception cref="InvalidOperationException">Thrown when no connection string is configured.</exception>
    public ConnectionFactory(IOptions<DatabaseOptions> options)
    {
        ArgumentNullException.ThrowIfNull(options);

        var environmentValue = Environment.GetEnvironmentVariable(HotelDbEnvironmentVariable);
        _connectionString = !string.IsNullOrWhiteSpace(environmentValue)
            ? environmentValue
            : options.Value.DefaultConnection;

        if (string.IsNullOrWhiteSpace(_connectionString))
        {
            throw new InvalidOperationException(
                $"No SQL Server connection string configured. Set the {HotelDbEnvironmentVariable} environment variable or ConnectionStrings:DefaultConnection.");
        }
    }

    /// <inheritdoc />
    public SqlConnection CreateConnection() => new(_connectionString);

    // NEW METHODS GO HERE
}
