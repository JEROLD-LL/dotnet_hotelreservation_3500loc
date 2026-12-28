using HotelReservation.Application.DTOs;
// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Identity;

/// <summary>
/// Contract for user administration (migrated from the legacy <c>UserAdminController.Save</c> logic).
/// Internal backend use case: it is not exposed as an HTTP endpoint.
/// </summary>
public interface IUserAdminService
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Creates a new user or updates an existing one from the submitted values.
    /// Migrated from legacy <c>UserAdminController.Save</c>.
    /// </summary>
    /// <param name="command">The submitted user values.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>A task that completes when the user has been saved.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown when a required value is missing, or when a new user is saved without a password.
    /// </exception>
    Task SaveUserAsync(SaveUserCommand command, CancellationToken cancellationToken);

    /// <summary>
    /// Returns every staff user ordered by username together with the assignable role names.
    /// Migrated from legacy <c>UserAdminController.List</c> (<c>ViewBag.items = App.Users.FindAll()</c> and
    /// <c>ViewBag.roles = System.Enum.GetNames(typeof(UserRole))</c>).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The sanitized staff users and the role names (ADMIN, MANAGER, USER).</returns>
    Task<AdminUserListDto> ListUsersAsync(CancellationToken cancellationToken);
}
