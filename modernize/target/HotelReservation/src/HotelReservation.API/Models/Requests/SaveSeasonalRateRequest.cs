// NEW IMPORTS WILL BE ADDED HERE
using System;
using System.ComponentModel.DataAnnotations;

namespace HotelReservation.API.Models.Requests;

/// <summary>
/// Create or update payload for a seasonal rate. Equivalent of the legacy form fields
/// <c>seasonal_rate_id</c>, <c>room_type_id</c>, <c>start_date</c>, <c>end_date</c> and <c>rate_multiplier</c>.
/// </summary>
public sealed class SaveSeasonalRateRequest
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Identifier of an existing seasonal rate to update. Null, or an identifier that does not exist, creates a new seasonal rate.
    /// </summary>
    public long? SeasonalRateId { get; init; }

    /// <summary>
    /// Identifier of the room type the seasonal window applies to.
    /// </summary>
    [Required]
    public long? RoomTypeId { get; init; }

    /// <summary>
    /// First calendar date (inclusive) of the seasonal window, in yyyy-MM-dd format.
    /// </summary>
    [Required]
    public DateOnly? StartDate { get; init; }

    /// <summary>
    /// Last calendar date (inclusive) of the seasonal window, in yyyy-MM-dd format.
    /// </summary>
    [Required]
    public DateOnly? EndDate { get; init; }

    /// <summary>
    /// Nightly multiplier applied during the seasonal window. Must be greater than 0 (validated by the application service).
    /// </summary>
    [Required]
    public decimal? RateMultiplier { get; init; }

    // NEW METHODS GO HERE
}
