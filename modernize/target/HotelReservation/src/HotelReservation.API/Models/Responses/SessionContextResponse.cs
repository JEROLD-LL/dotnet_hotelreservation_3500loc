// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// HTTP response body for GET /session/current-user.
/// <c>currentUser</c> is null when no user is logged in; <c>success</c> and <c>error</c> are null when no flash message is pending.
/// The password hash is never part of this response.
/// </summary>
/// <param name="CurrentUser">Sanitized user of the current session, or null.</param>
/// <param name="Success">Pending success flash message, or null.</param>
/// <param name="Error">Pending error flash message, or null.</param>
public sealed record SessionContextResponse(
    SessionContextResponse.CurrentUserResponse? CurrentUser,
    string? Success,
    string? Error)
{
    // NEW CONSTANTS GO HERE

    /// <summary>Sanitized user returned in <c>currentUser</c>.</summary>
    public sealed record CurrentUserResponse(
        int UserId,
        string Username,
        string DisplayName,
        string UserRoleCode,
        bool Active);

    /// <summary>
    /// Maps the application DTO to the HTTP response contract.
    /// </summary>
    public static SessionContextResponse FromDto(SessionContextDto dto)
    {
        ArgumentNullException.ThrowIfNull(dto);

        CurrentUserResponse? currentUser = dto.CurrentUser is null
            ? null
            : new CurrentUserResponse(
                dto.CurrentUser.UserId,
                dto.CurrentUser.Username,
                dto.CurrentUser.DisplayName,
                dto.CurrentUser.UserRoleCode,
                dto.CurrentUser.Active);

        return new SessionContextResponse(currentUser, dto.Success, dto.Error);
    }

    // NEW METHODS GO HERE
}
