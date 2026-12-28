// NEW IMPORTS WILL BE ADDED HERE
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Models.Requests;

/// <summary>
/// Payment payload for an invoice, submitted as <c>application/x-www-form-urlencoded</c>.
/// Equivalent of the legacy <c>FrontDeskController.Pay</c> form fields <c>amount</c> and <c>payment_method</c>.
/// The values are kept as text so that the legacy parsing rules apply unchanged: <c>amount</c> is parsed with
/// <c>decimal.Parse</c> (a missing or non-numeric value is an unhandled error), and <c>payment_method</c> is
/// normalised by the billing rules (empty or missing defaults to CASH).
/// Neither field is marked required, so a missing <c>amount</c> reaches the legacy code path and is reported as a server error.
/// </summary>
public sealed class RecordPaymentRequest
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Payment amount (legacy <c>amount</c>). Must be greater than 0 and not exceed the remaining invoice balance.
    /// </summary>
    [FromForm(Name = "amount")]
    public string? Amount { get; init; }

    /// <summary>
    /// Payment method (legacy <c>payment_method</c>). Trimmed by the billing rules; empty or missing defaults to CASH.
    /// Typical values are <c>CASH</c> and <c>CARD</c>.
    /// </summary>
    [FromForm(Name = "payment_method")]
    public string? PaymentMethod { get; init; }

    // NEW METHODS GO HERE
}
