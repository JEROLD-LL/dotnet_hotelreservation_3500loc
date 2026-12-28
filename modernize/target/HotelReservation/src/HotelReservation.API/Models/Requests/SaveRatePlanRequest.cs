// NEW IMPORTS WILL BE ADDED HERE
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Models.Requests;

/// <summary>
/// Create or update payload for a rate plan, submitted as <c>application/x-www-form-urlencoded</c>.
/// Equivalent of the legacy <c>AdminController.SaveRatePlan</c> form fields <c>rate_plan_id</c>, <c>room_type_id</c>,
/// <c>name</c>, <c>description</c> and <c>discount_percentage</c>.
/// The values are kept as text so that the legacy parsing rules apply unchanged: a missing, empty or non-numeric
/// <c>rate_plan_id</c> creates a new rate plan, while a missing or non-numeric <c>room_type_id</c> or
/// <c>discount_percentage</c> is an unexpected failure.
/// </summary>
public sealed class SaveRatePlanRequest
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Identifier of an existing rate plan to update (legacy <c>rate_plan_id</c>). Missing, non-numeric or unknown identifiers create a new rate plan.
    /// </summary>
    [FromForm(Name = "rate_plan_id")]
    public string? RatePlanId { get; init; }

    /// <summary>
    /// Identifier of the room type the rate plan belongs to (legacy <c>room_type_id</c>). Must reference an existing room type.
    /// </summary>
    [FromForm(Name = "room_type_id")]
    public string? RoomTypeId { get; init; }

    /// <summary>
    /// Rate plan name (legacy <c>name</c>).
    /// </summary>
    [FromForm(Name = "name")]
    public string? Name { get; init; }

    /// <summary>
    /// Rate plan description (legacy <c>description</c>).
    /// </summary>
    [FromForm(Name = "description")]
    public string? Description { get; init; }

    /// <summary>
    /// Discount percentage applied to the nightly price (legacy <c>discount_percentage</c>). Must be a decimal number within 0-100.
    /// </summary>
    [FromForm(Name = "discount_percentage")]
    public string? DiscountPercentage { get; init; }

    // NEW METHODS GO HERE
}
