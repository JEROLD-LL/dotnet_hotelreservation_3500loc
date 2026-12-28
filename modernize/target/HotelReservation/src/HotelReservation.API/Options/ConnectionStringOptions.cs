// NEW IMPORTS WILL BE ADDED HERE
using System;

namespace HotelReservation.API.Options;

/// <summary>
/// SQL Server connection settings bound from the <c>ConnectionStrings</c> configuration section.
/// Replaces the legacy <c>ConnectionSettings.Resolve()</c>: the <c>HOTEL_DB</c> environment variable
/// takes precedence, otherwise the <c>DefaultConnection</c> value is used.
/// </summary>
public sealed class ConnectionStringOptions
{
    /// <summary>Configuration section name.</summary>
    public const string SectionName = "ConnectionStrings";

    /// <summary>Environment variable that overrides the configured connection string.</summary>
    public const string EnvironmentVariableName = "HOTEL_DB";

    // NEW CONSTANTS GO HERE

    /// <summary>SQL Server connection string used when <c>HOTEL_DB</c> is not set.</summary>
    public string DefaultConnection { get; set; } = string.Empty;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Resolves the SQL Server connection string. The <c>HOTEL_DB</c> environment variable wins when it is
    /// non-empty; otherwise <see cref="DefaultConnection"/> is returned.
    /// </summary>
    /// <returns>The resolved connection string.</returns>
    /// <exception cref="InvalidOperationException">Thrown when neither source provides a connection string.</exception>
    public string Resolve()
    {
        string env = Environment.GetEnvironmentVariable(EnvironmentVariableName);
        if (!string.IsNullOrEmpty(env))
        {
            return env;
        }

        if (string.IsNullOrEmpty(DefaultConnection))
        {
            throw new InvalidOperationException("HotelDbContext connection string is missing.");
        }

        return DefaultConnection;
    }

    // NEW METHODS GO HERE
}
