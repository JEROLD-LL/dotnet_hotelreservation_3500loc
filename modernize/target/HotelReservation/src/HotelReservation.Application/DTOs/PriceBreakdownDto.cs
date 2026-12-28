using System.Collections.Generic;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Price result used by the reservation workflow (migrated from the legacy <c>PricingBreakdown</c>
/// members read by <c>ReservationService.CreateReservation</c>: nightly rate and total amount).
/// </summary>
/// <param name="NightlyRate">Average nightly rate applied to the reservation.</param>
/// <param name="TotalAmount">Total amount of the stay including tax.</param>
public sealed record PriceBreakdownDto(decimal NightlyRate, decimal TotalAmount)
{
    private readonly List<decimal> _nightRates = new();

    /// <summary>
    /// Number of nights of the stay (legacy <c>PricingBreakdown.Nights</c>).
    /// </summary>
    public int Nights { get; init; }

    /// <summary>
    /// Sum of the rounded nightly rates before tax (legacy <c>PricingBreakdown.Subtotal</c>).
    /// </summary>
    public decimal Subtotal { get; init; }

    /// <summary>
    /// Tax applied to the subtotal (legacy <c>PricingBreakdown.TaxAmount</c>).
    /// </summary>
    public decimal TaxAmount { get; init; }

    // NEW ATTRIBUTES GO HERE

    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Nightly rates of each night of the stay, in stay order (legacy <c>PricingBreakdown.NightRates</c>).
    /// Read-only view over the rates added through <see cref="AddNightRate"/>.
    /// </summary>
    public IReadOnlyList<decimal> NightRates => _nightRates;

    public void AddNightRate(decimal nightRate)
    {
        _nightRates.Add(nightRate);
    }

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE
