// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Common.Interfaces;

/// <summary>
/// Password hashing abstraction (migrated from the legacy <c>AuthService.HashPassword</c>).
/// Implementations must produce the SHA-256 lowercase hexadecimal digest of the UTF-8 encoded password,
/// so that hashes stored by the legacy system remain valid.
/// </summary>
public interface IPasswordHasher
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Computes the SHA-256 hash of the UTF-8 encoded password and returns it as a lowercase hexadecimal string.
    /// </summary>
    /// <param name="password">The plain-text password to hash.</param>
    /// <returns>The 64-character lowercase hexadecimal SHA-256 digest.</returns>
    string HashPassword(string password);

    // NEW METHODS GO HERE
}
