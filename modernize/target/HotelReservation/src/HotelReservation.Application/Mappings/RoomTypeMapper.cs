// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Mappings;

/// <summary>
/// Maps the <see cref="RoomType"/> entity to <see cref="RoomTypeDto"/>.
/// </summary>
public static class RoomTypeMapper
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Converts a room type entity into its DTO representation.
    /// </summary>
    /// <param name="entity">Room type entity loaded from the database.</param>
    /// <returns>The room type DTO.</returns>
    public static RoomTypeDto ToDto(RoomType entity)
    {
        ArgumentNullException.ThrowIfNull(entity);

        return new RoomTypeDto(
            entity.RoomTypeId,
            entity.Name,
            entity.Description,
            entity.Capacity,
            entity.BaseRate);
    }

    // NEW METHODS GO HERE
}
