// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;

namespace HotelReservation.Application.Identity;

/// <summary>
/// Read-side port for staff user lookups used by user administration.
/// Implemented with Dapper in the Infrastructure layer (migrated from the legacy <c>UserRepository.FindAll</c>).
/// </summary>
public interface IUserReadRepository
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns every staff user ordered by username ascending, as sanitized user data.
    /// Migrated from legacy <c>UserRepository.FindAll()</c> (<c>db.Users.OrderBy(u =&gt; u.Username).ToList()</c>).
    /// The password hash is not selected, so it is never returned.
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>All staff users ordered by username (empty when none exist).</returns>
    Task<IReadOnlyList<UserDto>> FindAllAsync(CancellationToken cancellationToken);
}

// NEW TYPES WILL BE ADDED HERE
