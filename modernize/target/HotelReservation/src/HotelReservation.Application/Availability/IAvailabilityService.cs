using HotelReservation.Domain.Entities;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Availability;

/// <summary>
/// Contract for the availability use case (migrated from legacy <c>AvailabilityService.CheckAvailability</c>).
/// Internal backend service only; it is intentionally not exposed as an HTTP endpoint.
/// </summary>
public interface IAvailabilityService
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Finds the rooms of a room type that are free for the requested stay.
    /// Rooms in AVAILABLE or OCCUPIED status are candidates; a room is excluded when an active
    /// (PENDING, CONFIRMED, CHECKED_IN) reservation overlaps the requested stay.
    /// Records an availability audit entry with the number of rooms found.
    /// </summary>
    /// <param name="roomTypeId">Identifier of the requested room type.</param>
    /// <param name="checkInDate">Requested check-in date.</param>
    /// <param name="checkOutDate">Requested check-out date.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The free rooms (empty when none).</returns>
    /// <exception cref="HotelReservation.Application.Exceptions.ValidationException">
    /// Thrown when a stay date is missing or check-out is not after check-in.
    /// </exception>
    Task<IReadOnlyList<Room>> CheckAvailabilityAsync(
        long roomTypeId,
        DateTime checkInDate,
        DateTime checkOutDate,
        CancellationToken cancellationToken);

    // NEW METHODS GO HERE
}
