// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Identity;

/// <summary>
/// Write-side port for user persistence used by user administration.
/// Implemented with EF Core in the Infrastructure layer (migrated from the legacy <c>UserRepository</c>).
/// </summary>
public interface IUserRepository
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the user with the given identifier, or <c>null</c> when none exists.
    /// Migrated from legacy <c>UserRepository.FindById</c> (<c>db.Users.Find(userId)</c>).
    /// </summary>
    /// <param name="userId">Identifier of the user.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The tracked user entity, or <c>null</c>.</returns>
    Task<User?> FindByIdAsync(long userId, CancellationToken cancellationToken);

    /// <summary>
    /// Persists the user. Adds the entity when its identifier is zero (new user), then saves changes.
    /// Migrated from legacy <c>UserRepository.Save</c>.
    /// </summary>
    /// <param name="entity">The user to persist.</param>
    /// <param name="cancellationToken">Token used to cancel the save.</param>
    /// <returns>The persisted user entity.</returns>
    Task<User> SaveAsync(User entity, CancellationToken cancellationToken);
}
