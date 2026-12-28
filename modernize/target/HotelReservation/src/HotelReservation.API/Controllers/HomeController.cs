// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.FrontDesk;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Home dashboard endpoint. Migrated from the legacy <c>HomeController.Index</c> action (<c>[HttpGet] [Route("")]</c>).
/// The response depends on the caller's role: ADMIN receives the <c>HomeAdmin</c> screen and MANAGER the <c>HomeManager</c>
/// screen (both without list data); anonymous and USER callers receive the <c>Index</c> screen with room types, guests and reservations.
/// </summary>
[Route("")]
public sealed class HomeController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    private readonly IHomeDashboardService _homeDashboardService;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the controller with the home dashboard use case resolved from DI.
    /// </summary>
    public HomeController(IHomeDashboardService homeDashboardService)
    {
        _homeDashboardService = homeDashboardService ?? throw new ArgumentNullException(nameof(homeDashboardService));
    }

    /// <summary>
    /// Get the home dashboard for the current role.
    /// </summary>
    /// <remarks>
    /// Authentication is optional. Requests without a token, or with a token that holds no user, are treated as anonymous and
    /// receive the front-desk (<c>Index</c>) data, exactly as the legacy action did. No request input is accepted and the
    /// operation has no side effects.
    /// Role branching (legacy <c>HomeController.Index</c>):
    /// - ADMIN -> <c>HomeAdmin</c> view, no list data.
    /// - MANAGER -> <c>HomeManager</c> view, no list data.
    /// - Anonymous or USER -> <c>Index</c> view with <c>roomTypes</c> (ordered by roomTypeId ascending), <c>guests</c>
    ///   (ordered by lastName, then firstName) and <c>reservations</c> (ordered by reservationId descending, with guest, room,
    ///   room type and rate plan).
    /// The legacy action has no explicit error handling, so only unexpected failures return HTTP 500.
    /// </remarks>
    /// <response code="200">The home view for the caller's role. The <c>view</c> property identifies the screen.</response>
    /// <response code="500">Unexpected error while loading the home data (room types, guests or reservations) from the data store.</response>
    [HttpGet]
    [AllowAnonymous]
    [ProducesResponseType(typeof(HomeDashboardViewResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public async Task<ActionResult> Index(CancellationToken cancellationToken)
    {
        // Legacy: role branching and ViewBag loading are performed by the application use case.
        HomeDashboardDto dashboard = await _homeDashboardService.GetHomeDashboardAsync(cancellationToken);

        // Legacy: return View("HomeAdmin" | "HomeManager" | "Index"); the view model is returned as JSON.
        return JsonNet(ToResponse(dashboard));
    }

    /// <summary>
    /// Maps the application home dashboard result to the HTTP response contract for the selected screen.
    /// </summary>
    /// <param name="dashboard">Dashboard result returned by the home dashboard use case.</param>
    /// <returns>The screen response: admin and manager screens without list data, or the front-desk screen with its lists.</returns>
    private static HomeDashboardViewResponse ToResponse(HomeDashboardDto dashboard)
    {
        return dashboard.View switch
        {
            HomeDashboardView.HomeAdmin => new HomeAdminViewResponse(),
            HomeDashboardView.HomeManager => new HomeManagerViewResponse(),
            HomeDashboardView.Index => new HomeIndexViewResponse(
                (dashboard.RoomTypes ?? throw new InvalidOperationException("Index dashboard requires room types."))
                    .Select(ToRoomTypeResponse)
                    .ToList(),
                (dashboard.Guests ?? throw new InvalidOperationException("Index dashboard requires guests."))
                    .Select(ToGuestResponse)
                    .ToList(),
                dashboard.Reservations ?? throw new InvalidOperationException("Index dashboard requires reservations.")),
            _ => throw new InvalidOperationException($"Unsupported home dashboard view '{dashboard.View}'.")
        };
    }

    /// <summary>
    /// Maps a room type DTO to the HTTP response contract used by the home dashboard.
    /// </summary>
    /// <param name="roomType">Room type DTO returned by the master data use case.</param>
    /// <returns>The room type response item.</returns>
    private static RoomTypeResponse ToRoomTypeResponse(RoomTypeDto roomType)
    {
        return new RoomTypeResponse(
            roomType.RoomTypeId,
            roomType.Name,
            roomType.Description,
            roomType.Capacity,
            roomType.BaseRate);
    }

    /// <summary>
    /// Maps a guest DTO to the HTTP response contract used by the home dashboard.
    /// The full name is the given name and family name joined by a single space.
    /// </summary>
    /// <param name="guest">Guest DTO returned by the master data use case.</param>
    /// <returns>The guest response item.</returns>
    private static GuestResponse ToGuestResponse(GuestDto guest)
    {
        return new GuestResponse(
            guest.GuestId,
            guest.FirstName,
            guest.LastName,
            $"{guest.FirstName} {guest.LastName}",
            guest.Email,
            guest.Phone,
            guest.Address);
    }

    // NEW METHODS GO HERE
}
