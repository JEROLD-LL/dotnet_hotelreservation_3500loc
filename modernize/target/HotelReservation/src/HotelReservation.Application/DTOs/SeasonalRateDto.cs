// NEW IMPORTS WILL BE ADDED HERE
using System;

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Application data for a seasonal rate (legacy <c>SeasonalRate</c> entity, including its related room type).
/// </summary>
/// <param name="SeasonalRateId">Primary key (legacy column "seasonal_rate_id").</param>
/// <param name="RoomTypeId">Identifier of the room type (legacy column "room_type_id").</param>
/// <param name="RoomType">Related room type when loaded; otherwise null.</param>
/// <param name="StartDate">First date (inclusive) of the seasonal range.</param>
/// <param name="EndDate">Last date (inclusive) of the seasonal range.</param>
/// <param name="RateMultiplier">Nightly multiplier applied during the seasonal window.</param>
public sealed record SeasonalRateDto(
    long SeasonalRateId,
    long RoomTypeId,
    RoomTypeDto? RoomType,
    DateTime StartDate,
    DateTime EndDate,
    decimal RateMultiplier)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
