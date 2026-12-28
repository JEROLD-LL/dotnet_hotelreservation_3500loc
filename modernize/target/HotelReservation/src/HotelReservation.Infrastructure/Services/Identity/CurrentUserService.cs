// NEW IMPORTS WILL BE ADDED HERE
using System.Security.Claims;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.DTOs;
using Microsoft.AspNetCore.Http;

namespace HotelReservation.Infrastructure.Services.Identity;

/// <summary>
/// Reads the authenticated principal of the current HTTP request (JWT Bearer) and maps its claims to the
/// sanitized <see cref="UserDto"/>. Replaces the legacy session lookup <c>session[AuthService.SESSION_USER]</c>.
/// Claim contract issued by the JWT token service: <see cref="ClaimTypes.NameIdentifier"/> = user id,
/// <see cref="ClaimTypes.Name"/> = username, <see cref="ClaimTypes.Role"/> = role code,
/// <c>displayName</c> = display name, <c>active</c> = active flag. No password hash is ever read.
/// </summary>
public sealed class CurrentUserService : ICurrentUserService
{
    // NEW CONSTANTS GO HERE

    private const string DisplayNameClaimType = "displayName";
    private const string ActiveClaimType = "active";

    private readonly IHttpContextAccessor _httpContextAccessor;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the service with the HTTP context accessor resolved from DI.
    /// </summary>
    public CurrentUserService(IHttpContextAccessor httpContextAccessor)
    {
        _httpContextAccessor = httpContextAccessor ?? throw new ArgumentNullException(nameof(httpContextAccessor));
    }

    /// <inheritdoc />
    public UserDto? GetCurrentUser()
    {
        ClaimsPrincipal? principal = _httpContextAccessor.HttpContext?.User;
        if (principal?.Identity?.IsAuthenticated != true)
        {
            return null;
        }

        string? userIdValue = principal.FindFirst(ClaimTypes.NameIdentifier)?.Value;
        string? username = principal.FindFirst(ClaimTypes.Name)?.Value;
        string? userRoleCode = principal.FindFirst(ClaimTypes.Role)?.Value;

        if (!int.TryParse(userIdValue, out int userId)
            || string.IsNullOrEmpty(username)
            || string.IsNullOrEmpty(userRoleCode))
        {
            return null;
        }

        string displayName = principal.FindFirst(DisplayNameClaimType)?.Value ?? string.Empty;
        bool active = bool.TryParse(principal.FindFirst(ActiveClaimType)?.Value, out bool isActive) && isActive;

        return new UserDto(userId, username, displayName, userRoleCode, active);
    }

    // NEW METHODS GO HERE
}
