// NEW IMPORTS WILL BE ADDED HERE
using System.Security.Cryptography;
using System.Text;
using HotelReservation.Application.Common.Interfaces;

namespace HotelReservation.Infrastructure.Services.Identity;

/// <summary>
/// SHA-256 password hasher compatible with the hashes stored by the legacy system.
/// Migrated from the legacy <c>AuthService.HashPassword</c> static method: the UTF-8 bytes of the password
/// are hashed with SHA-256 and every byte is emitted as two lowercase hexadecimal characters.
/// </summary>
public sealed class Sha256PasswordHasher : IPasswordHasher
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Computes the SHA-256 hash of the UTF-8 encoded password and returns it as a lowercase hexadecimal string.
    /// </summary>
    /// <param name="password">The plain-text password to hash.</param>
    /// <returns>The 64-character lowercase hexadecimal SHA-256 digest.</returns>
    /// <exception cref="ArgumentNullException">Thrown when <paramref name="password"/> is <c>null</c>.</exception>
    public string HashPassword(string password)
    {
        ArgumentNullException.ThrowIfNull(password);

        using SHA256 sha = SHA256.Create();

        byte[] bytes = sha.ComputeHash(Encoding.UTF8.GetBytes(password));
        StringBuilder hex = new StringBuilder(bytes.Length * 2);

        foreach (byte b in bytes)
        {
            hex.Append(b.ToString("x2"));
        }

        return hex.ToString();
    }

    // NEW METHODS GO HERE
}
