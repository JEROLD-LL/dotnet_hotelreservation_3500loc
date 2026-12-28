// NEW IMPORTS WILL BE ADDED HERE
using System.ComponentModel.DataAnnotations;

namespace HotelReservation.API.Options;

/// <summary>
/// Strongly typed JWT Bearer settings bound from the <c>Jwt</c> configuration section.
/// The signing key must be supplied via environment variables or secrets (e.g. <c>Jwt__SigningKey</c>).
/// </summary>
public sealed class JwtOptions
{
    /// <summary>Configuration section name.</summary>
    public const string SectionName = "Jwt";

    // NEW CONSTANTS GO HERE

    /// <summary>Token issuer.</summary>
    [Required]
    public string Issuer { get; set; } = string.Empty;

    /// <summary>Token audience.</summary>
    [Required]
    public string Audience { get; set; } = string.Empty;

    /// <summary>Symmetric signing key (at least 32 characters for HS256).</summary>
    [Required]
    [MinLength(32)]
    public string SigningKey { get; set; } = string.Empty;

    /// <summary>Access token lifetime in minutes.</summary>
    [Range(1, 1440)]
    public int ExpiryMinutes { get; set; } = 60;

    /// <summary>Allowed clock skew in seconds when validating token lifetime.</summary>
    [Range(0, 3600)]
    public int ClockSkewSeconds { get; set; } = 30;

    // NEW METHODS GO HERE
}
