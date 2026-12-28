// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Identity;
using HotelReservation.Application.Mappings;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.FrontDesk;

/// <summary>
/// Home dashboard use case. Migrated from the legacy <c>HomeController.Index</c> action:
/// ADMIN returns the <c>HomeAdmin</c> screen and MANAGER returns the <c>HomeManager</c> screen (no list data);
/// anonymous and USER callers receive the <c>Index</c> screen with room types, guests and reservations.
/// </summary>
public sealed class HomeDashboardService : IHomeDashboardService
{
    // NEW CONSTANTS GO HERE

    private readonly ISessionContextService _sessionContextService;
    private readonly IMasterDataService _masterDataService;
    private readonly IReservationService _reservationService;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the service with the session context, master data and reservation use cases resolved from DI.
    /// </summary>
    public HomeDashboardService(
        ISessionContextService sessionContextService,
        IMasterDataService masterDataService,
        IReservationService reservationService)
    {
        _sessionContextService = sessionContextService ?? throw new ArgumentNullException(nameof(sessionContextService));
        _masterDataService = masterDataService ?? throw new ArgumentNullException(nameof(masterDataService));
        _reservationService = reservationService ?? throw new ArgumentNullException(nameof(reservationService));
    }

    /// <inheritdoc />
    public async Task<HomeDashboardDto> GetHomeDashboardAsync(CancellationToken cancellationToken)
    {
        // Legacy: User user = CurrentStaff; (null for anonymous callers)
        UserDto? user = _sessionContextService.GetSessionContext().CurrentUser;

        // Legacy: if (user != null && user.UserRole == UserRole.ADMIN) return View("HomeAdmin");
        if (user is not null && string.Equals(user.UserRoleCode, nameof(UserRole.ADMIN), StringComparison.Ordinal))
        {
            return new HomeDashboardDto(HomeDashboardView.HomeAdmin);
        }

        // Legacy: if (user != null && user.UserRole == UserRole.MANAGER) return View("HomeManager");
        if (user is not null && string.Equals(user.UserRoleCode, nameof(UserRole.MANAGER), StringComparison.Ordinal))
        {
            return new HomeDashboardDto(HomeDashboardView.HomeManager);
        }

        // Legacy: ViewBag.roomTypes = App.MasterData.ListRoomTypes();
        IReadOnlyList<RoomTypeDto> roomTypes = await _masterDataService.ListRoomTypesAsync(cancellationToken);

        // Legacy: ViewBag.guests = App.MasterData.ListGuests();
        IReadOnlyList<GuestDto> guests = await _masterDataService.ListGuestsAsync(cancellationToken);

        // Legacy: ViewBag.reservations = App.Reservations.FindAll();
        List<Reservation> reservations = await _reservationService.FindAllReservationsAsync(cancellationToken);

        // Each reservation of the list is mapped with the application mapping profile (guest, room with room type, rate plan).
        IReadOnlyList<ReservationListItemDto> reservationItems = reservations
            .Select(ApplicationMappingProfile.ToListItemDto)
            .ToList();

        // Legacy: return View("Index");
        return new HomeDashboardDto(HomeDashboardView.Index, roomTypes, guests, reservationItems);
    }

    // NEW METHODS GO HERE
}
