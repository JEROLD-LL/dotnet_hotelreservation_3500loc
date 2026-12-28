// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Mappings;

/// <summary>
/// Maps the <see cref="Guest"/> entity to <see cref="GuestDto"/>.
/// </summary>
public static class GuestMapper
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Converts a guest entity into its DTO representation.
    /// </summary>
    /// <param name="entity">Guest entity loaded from the database.</param>
    /// <returns>The guest DTO.</returns>
    public static GuestDto ToDto(Guest entity)
    {
        ArgumentNullException.ThrowIfNull(entity);

        return new GuestDto(
            entity.GuestId,
            entity.FirstName,
            entity.LastName,
            entity.Email,
            entity.Phone,
            entity.Address);
    }

    // NEW METHODS GO HERE
}
