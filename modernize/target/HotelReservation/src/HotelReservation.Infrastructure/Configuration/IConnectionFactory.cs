// NEW IMPORTS WILL BE ADDED HERE
using System.Data.SqlClient;

namespace HotelReservation.Infrastructure.Configuration;

/// <summary>
/// Creates SQL Server connections shared by the Dapper read repositories.
/// </summary>
public interface IConnectionFactory
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Creates a new (not yet opened) SQL Server connection.
    /// </summary>
    /// <returns>A new <see cref="SqlConnection"/> instance; the caller owns and disposes it.</returns>
    SqlConnection CreateConnection();
}
