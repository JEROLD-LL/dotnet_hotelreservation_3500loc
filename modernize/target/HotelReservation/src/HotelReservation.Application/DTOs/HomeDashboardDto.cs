// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Home dashboard result for the current caller (migrated from the legacy <c>HomeController.Index</c> view model).
/// <see cref="View"/> identifies the screen; the lists are populated only for <see cref="HomeDashboardView.Index"/>.
/// </summary>
/// <param name="View">Dashboard screen selected for the caller's role.</param>
/// <param name="RoomTypes">Room types ordered by identifier ascending (legacy <c>ViewBag.roomTypes</c>); null for admin and manager screens.</param>
/// <param name="Guests">Guests ordered by last name then first name (legacy <c>ViewBag.guests</c>); null for admin and manager screens.</param>
/// <param name="Reservations">Reservations ordered by identifier descending (legacy <c>ViewBag.reservations</c>); null for admin and manager screens.</param>
public sealed record HomeDashboardDto(
    HomeDashboardView View,
    IReadOnlyList<RoomTypeDto>? RoomTypes = null,
    IReadOnlyList<GuestDto>? Guests = null,
    IReadOnlyList<ReservationListItemDto>? Reservations = null)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

/// <summary>
/// Screens returned by the home dashboard. Names mirror the legacy Razor view names (<c>HomeAdmin</c>, <c>HomeManager</c>, <c>Index</c>).
/// </summary>
public enum HomeDashboardView
{
    HomeAdmin,
    HomeManager,
    Index
}

// NEW TYPES GO HERE
