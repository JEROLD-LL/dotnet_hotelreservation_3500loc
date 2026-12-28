// NEW IMPORTS WILL BE ADDED HERE
using System;
using HotelReservation.Application.DTOs;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Seasonal rate returned by the seasonal rate endpoints, including its related room type.
/// </summary>
/// <param name="SeasonalRateId">Identifier of the seasonal rate.</param>
/// <param name="RoomTypeId">Identifier of the room type.</param>
/// <param name="RoomType">Related room type.</param>
/// <param name="StartDate">First calendar date (inclusive) of the seasonal window.</param>
/// <param name="EndDate">Last calendar date (inclusive) of the seasonal window.</param>
/// <param name="RateMultiplier">Nightly multiplier applied during the seasonal window.</param>
public sealed record SeasonalRateResponse(
    long SeasonalRateId,
    long RoomTypeId,
    RoomTypeDto? RoomType,
    DateOnly StartDate,
    DateOnly EndDate,
    decimal RateMultiplier)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
