// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Infrastructure.Configuration;

/// <summary>
/// Strongly typed database connection options (Options Pattern).
/// Bound from the "ConnectionStrings" configuration section.
/// </summary>
public sealed class DatabaseOptions
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Configuration section name the options are bound from.
    /// </summary>
    public const string SectionName = "ConnectionStrings";

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// SQL Server connection string used when the HOTEL_DB environment variable is not set
    /// (configuration key "DefaultConnection").
    /// </summary>
    public string DefaultConnection { get; set; } = string.Empty;

    // NEW METHODS GO HERE
}
