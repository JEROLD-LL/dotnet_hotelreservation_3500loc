using System;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Domain.Services;

/// <summary>
/// Pure domain helper migrated from legacy <c>PricingBreakdown.Round2</c>.
/// Rounds monetary amounts to 2 decimal places using MidpointRounding.AwayFromZero.
/// No framework dependencies and no endpoint exposure (internal method call only).
/// </summary>
public static class PricingBreakdown
{
    /// <summary>
    /// Legacy <c>PricingBreakdown.TAX_RATE</c> (0.10 = 10%) applied to the reservation subtotal.
    /// Kept under the legacy member name so the folio rendering reads the same as the legacy code.
    /// </summary>
    public const decimal TAX_RATE = 0.10m;

    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Rounds a monetary value to 2 decimal places (midpoint rounds away from zero).
    /// </summary>
    /// <param name="value">The amount to round.</param>
    /// <returns>The value rounded to 2 decimal places.</returns>
    public static decimal Round2(decimal value)
    {
        return Math.Round(value, 2, MidpointRounding.AwayFromZero);
    }

    // NEW METHODS GO HERE
}
