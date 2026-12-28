// NEW IMPORTS WILL BE ADDED HERE
using System.Collections.Generic;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Price quote returned by the availability search (legacy <c>PricingBreakdown</c> used as <c>ViewBag.quote</c>).
/// </summary>
/// <param name="Nights">Number of nights of the stay (<c>nights</c>).</param>
/// <param name="NightlyRate">Average nightly rate applied to the stay (<c>nightlyRate</c>).</param>
/// <param name="Subtotal">Sum of the rounded nightly rates before tax (<c>subtotal</c>).</param>
/// <param name="TaxAmount">Tax applied to the subtotal (<c>taxAmount</c>).</param>
/// <param name="TotalAmount">Total amount of the stay including tax (<c>totalAmount</c>).</param>
/// <param name="NightRates">Nightly rates of each night of the stay, in stay order (<c>nightRates</c>).</param>
public sealed record PriceBreakdownResponse(
    int Nights,
    decimal NightlyRate,
    decimal Subtotal,
    decimal TaxAmount,
    decimal TotalAmount,
    IReadOnlyList<decimal> NightRates)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
