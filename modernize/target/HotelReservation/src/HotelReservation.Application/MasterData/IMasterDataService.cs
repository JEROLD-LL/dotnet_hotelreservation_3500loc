// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Contract for hotel reference data maintenance (migrated from the legacy <c>MasterDataService</c>).
/// Internal service method only; it is not exposed as an HTTP endpoint.
/// </summary>
public interface IMasterDataService
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Loads the seasonal rate to update (or creates a new one), looks up the room type, applies the submitted values
    /// and saves the seasonal rate through <see cref="SaveSeasonalRateAsync"/>.
    /// Migrated from legacy <c>AdminController.SaveSeasonal</c> (seasonal rate and room type lookups, field assignment,
    /// then <c>MasterData.SaveSeasonalRate</c>). The flag reports whether the saved seasonal rate was newly created.
    /// </summary>
    /// <param name="command">Submitted seasonal rate values.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved seasonal rate with its room type, and whether it was newly created.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown when the room type does not exist or a validation rule of <see cref="SaveSeasonalRateAsync"/> is violated.
    /// </exception>
    Task<(SeasonalRate SeasonalRate, bool IsNew)> SaveSeasonalRateFromCommandAsync(
        SaveSeasonalRateCommand command,
        CancellationToken cancellationToken);

    /// <summary>
    /// Saves a room. When the room has no status code yet, it is defaulted to <c>AVAILABLE</c>
    /// before the room is persisted through the room repository.
    /// Migrated from legacy <c>MasterDataService.SaveRoom</c>. Internal service method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="entity">The room to save.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved room.</returns>
    Task<Room> SaveRoomAsync(Room entity, CancellationToken cancellationToken);

    /// <summary>
    /// Looks up the room to update (or creates a new one), looks up the room type, applies the submitted values
    /// and saves the room through <see cref="SaveRoomAsync"/>. Validation runs in the legacy order: room type
    /// presence and lookup, then floor (integer), then room status (case-sensitive <c>RoomStatus</c> name).
    /// Migrated from legacy <c>AdminController.SaveRoom</c> (FindById / new Room, RoomType lookup, field assignment,
    /// then <c>MasterData.SaveRoom</c>).
    /// </summary>
    /// <param name="command">Submitted room values.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved room.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown when the room type is missing or unknown, the floor is not an integer, or the room status is missing or invalid.
    /// </exception>
    Task<Room> SaveRoomFromCommandAsync(SaveRoomCommand command, CancellationToken cancellationToken);

    /// <summary>
    /// Validates the guest email and saves the guest through the guest repository.
    /// The email must satisfy <c>CanonicalValidators.RequireEmail</c> before the guest is persisted.
    /// Migrated from legacy <c>MasterDataService.SaveGuest</c>. Internal service method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="entity">The guest to save.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved guest.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown with "email is required" when the guest email is missing, whitespace only, or has no '@' at index 1 or later.
    /// </exception>
    Task<Guest> SaveGuestAsync(Guest entity, CancellationToken cancellationToken);

    /// <summary>
    /// Looks up the guest to update (or creates a new one), applies the submitted values and saves the guest
    /// through <see cref="SaveGuestAsync"/>. A guest identifier that is absent or does not match a stored guest
    /// creates a new guest. The flag reports whether the saved guest was newly created.
    /// Migrated from legacy <c>AdminController.SaveGuest</c> (<c>FormLong("guest_id")</c>, <c>App.Guests.FindById</c>,
    /// new Guest fallback, field assignment, then <c>App.MasterData.SaveGuest</c>).
    /// </summary>
    /// <param name="command">Submitted guest values.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved guest and whether it was newly created.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown with "email is required" when the submitted email fails the email rule.
    /// </exception>
    Task<(Guest Guest, bool IsNew)> SaveGuestFromCommandAsync(SaveGuestCommand command, CancellationToken cancellationToken);

    /// <summary>
    /// Validates the rate plan discount percentage and saves the rate plan through the rate plan repository.
    /// The discount must lie within 0-100 (<c>CanonicalValidators.RequireDiscountPercent</c>) before the rate plan is persisted.
    /// Migrated from legacy <c>MasterDataService.SaveRatePlan</c>. Internal service method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="entity">The rate plan to validate and save.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved rate plan.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown with "discount_percentage must be 0-100" when the discount percentage fails the rule.
    /// </exception>
    Task<RatePlan> SaveRatePlanAsync(RatePlan entity, CancellationToken cancellationToken);

    /// <summary>
    /// Creates or updates a rate plan from the submitted command values.
    /// Migrated from legacy <c>AdminController.SaveRatePlan</c>: loads the rate plan to update when <c>rate_plan_id</c>
    /// matches an existing record (otherwise a new rate plan is used), loads the room type identified by
    /// <c>room_type_id</c> (<c>RoomType not found</c> when it does not exist), copies name and description, parses the
    /// discount percentage and saves the rate plan through <see cref="SaveRatePlanAsync"/>.
    /// Internal service method only; it is not exposed as an HTTP endpoint on its own.
    /// </summary>
    /// <param name="command">The submitted rate plan values.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved rate plan.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown with "RoomType not found" when the room type does not exist, or with "discount_percentage must be 0-100" when the discount fails the rule.
    /// </exception>
    Task<RatePlan> SaveRatePlanFromCommandAsync(SaveRatePlanCommand command, CancellationToken cancellationToken);

    /// <summary>
    /// Validates and saves a room type. Requires a capacity of at least 1 (<c>CanonicalValidators.RequirePositiveCapacity</c>)
    /// and a non-negative base rate (<c>CanonicalValidators.RequireNonNegativeMoney</c> with field <c>base_rate</c>)
    /// before the room type is persisted through the room type repository.
    /// Migrated from legacy <c>MasterDataService.SaveRoomType</c>. Internal service method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="entity">The room type to validate and save.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved room type.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown with "capacity must be at least 1" when the capacity fails the rule, or with "base_rate must be &gt;= 0" when the base rate fails the rule.
    /// </exception>
    Task<RoomType> SaveRoomTypeAsync(RoomType entity, CancellationToken cancellationToken);

    /// <summary>
    /// Returns the room type identified by the command, or a new room type when no identifier is supplied or no room type
    /// with that identifier exists. Copies name, description, capacity and base rate onto it and saves it through
    /// <see cref="SaveRoomTypeAsync"/> (capacity and base rate validation, then persistence).
    /// Migrated from legacy <c>AdminController.SaveRoomType</c> lookup and field assignment followed by <c>App.MasterData.SaveRoomType(entity)</c>.
    /// Internal service method only; the HTTP endpoint is exposed by the controller layer.
    /// </summary>
    /// <param name="command">The submitted room type values.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved room type and whether it was newly created (no stored identifier before the save).</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown with "capacity must be at least 1" or "base_rate must be &gt;= 0" when a validation rule fails.
    /// </exception>
    Task<(RoomType RoomType, bool IsNew)> SaveRoomTypeFromCommandAsync(SaveRoomTypeCommand command, CancellationToken cancellationToken);

    /// <summary>
    /// Returns all seasonal rates, each with its room type, ordered by start date.
    /// Migrated from legacy <c>MasterDataService.ListSeasonalRates</c>. Internal service method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>All seasonal rates ordered by start date.</returns>
    Task<IReadOnlyList<SeasonalRate>> ListSeasonalRatesAsync(CancellationToken cancellationToken);

    /// <summary>
    /// Returns every room type ordered by its identifier, mapped to its DTO.
    /// Migrated from legacy <c>MasterDataService.ListRoomTypes</c> (<c>return this.roomTypeRepository.FindAll();</c>).
    /// Internal service method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>All room types ordered by <c>RoomTypeId</c>.</returns>
    Task<IReadOnlyList<RoomTypeDto>> ListRoomTypesAsync(CancellationToken cancellationToken);

    /// <summary>
    /// Returns every guest ordered by last name and then first name, mapped to its DTO.
    /// Migrated from legacy <c>MasterDataService.ListGuests</c> (<c>return this.guestRepository.FindAll();</c>).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>All guests ordered by <c>LastName</c>, then <c>FirstName</c>.</returns>
    Task<IReadOnlyList<GuestDto>> ListGuestsAsync(CancellationToken cancellationToken);

    /// <summary>
    /// Returns every room with its room type loaded, ordered by room number, mapped to its DTO.
    /// Migrated from legacy <c>MasterDataService.ListRooms</c> (<c>return this.roomRepository.FindAll();</c>).
    /// Internal service method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>All rooms ordered by room number.</returns>
    Task<IReadOnlyList<RoomDto>> ListRoomsAsync(CancellationToken cancellationToken);

    /// <summary>
    /// Returns every room with its room type loaded, ordered by room number, as room entities.
    /// Migrated from legacy <c>MasterDataService.ListRooms</c> as used by <c>AdminController.Rooms</c>
    /// (<c>ViewBag.items = App.MasterData.ListRooms()</c>), which needs the room type identifier and room type of each room.
    /// Internal service method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>All rooms with their room type, ordered by room number.</returns>
    Task<IReadOnlyList<Room>> ListRoomsWithRoomTypeAsync(CancellationToken cancellationToken);

    /// <summary>
    /// Returns every rate plan ordered by its identifier, each with its room type, mapped to its DTO.
    /// Migrated from legacy <c>MasterDataService.ListRatePlans</c> (<c>return this.ratePlanRepository.FindAll();</c>).
    /// Internal service method only; it is not exposed as an HTTP endpoint.
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>All rate plans ordered by <c>RatePlanId</c>.</returns>
    Task<IReadOnlyList<RatePlanDto>> ListRatePlansAsync(CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the rate plans of a room type, each with its room type, ordered by rate plan identifier.
    /// Migrated from legacy <c>RatePlanRepository.FindByRoomTypeId</c> as used by the front desk workflow.
    /// </summary>
    /// <param name="roomTypeId">Identifier of the room type.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The rate plans of the room type.</returns>
    Task<IReadOnlyList<RatePlanDto>> FindRatePlansByRoomTypeIdAsync(long roomTypeId, CancellationToken cancellationToken);

    /// <summary>
    /// Validates and saves a seasonal rate. Rejects a window whose end date precedes its start date,
    /// a multiplier that is not greater than zero, and a window that overlaps another seasonal rate
    /// of the same room type (the rate being saved is excluded from the overlap check by identifier).
    /// Migrated from legacy <c>MasterDataService.SaveSeasonalRate</c>.
    /// </summary>
    /// <param name="entity">The seasonal rate to validate and save.</param>
    /// <param name="cancellationToken">Token used to cancel the operation.</param>
    /// <returns>The saved seasonal rate.</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown when a validation rule is violated.
    /// </exception>
    Task<SeasonalRate> SaveSeasonalRateAsync(SeasonalRate entity, CancellationToken cancellationToken);
}
