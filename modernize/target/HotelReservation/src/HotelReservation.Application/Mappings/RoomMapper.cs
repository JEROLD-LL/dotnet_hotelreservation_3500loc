// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.Mappings;

/// <summary>
/// Maps the <see cref="Room"/> entity to <see cref="RoomDto"/>.
/// </summary>
public static class RoomMapper
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Converts a room entity into its DTO representation.
    /// The persisted status code is parsed through <see cref="StatusCodec.ParseRoom"/>.
    /// </summary>
    /// <param name="entity">Room entity loaded from the database.</param>
    /// <returns>The room DTO.</returns>
    public static RoomDto ToDto(Room entity)
    {
        ArgumentNullException.ThrowIfNull(entity);

        return new RoomDto(
            entity.RoomId,
            entity.RoomNumber,
            entity.Floor,
            StatusCodec.ParseRoom(entity.RoomStatusCode));
    }

    // NEW METHODS GO HERE
}
