// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Mappings;

/// <summary>
/// Maps the <see cref="RatePlan"/> entity (with its loaded <see cref="RoomType"/>) to <see cref="RatePlanDto"/>.
/// </summary>
public static class RatePlanMapper
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Converts a rate plan entity into its DTO representation, including the loaded room type.
    /// </summary>
    /// <param name="entity">Rate plan entity loaded from the database.</param>
    /// <returns>The rate plan DTO.</returns>
    public static RatePlanDto ToDto(RatePlan entity)
    {
        ArgumentNullException.ThrowIfNull(entity);

        return new RatePlanDto(
            entity.RatePlanId,
            entity.RoomTypeId,
            entity.Name,
            entity.Description,
            entity.DiscountPercentage,
            RoomTypeMapper.ToDto(entity.RoomType));
    }

    // NEW METHODS GO HERE
}
