// NEW IMPORTS WILL BE ADDED HERE
using System;
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Payment returned by the invoice endpoints (legacy <c>ViewBag.payments</c>).
/// Property names follow the API contract (snake_case).
/// </summary>
/// <param name="PaymentId">Identifier of the payment (<c>payment_id</c>).</param>
/// <param name="InvoiceId">Identifier of the invoice (<c>invoice_id</c>).</param>
/// <param name="Amount">Amount paid (<c>amount</c>).</param>
/// <param name="PaymentMethod">Payment method, e.g. CASH (<c>payment_method</c>).</param>
/// <param name="PaymentStatus">Payment status, e.g. SUCCESSFUL (<c>payment_status</c>).</param>
/// <param name="PaymentDate">Date and time the payment was recorded (<c>payment_date</c>).</param>
/// <param name="TransactionReference">External transaction reference (<c>transaction_reference</c>).</param>
public sealed record PaymentResponse(
    [property: JsonPropertyName("payment_id")] long PaymentId,
    [property: JsonPropertyName("invoice_id")] long InvoiceId,
    [property: JsonPropertyName("amount")] decimal Amount,
    [property: JsonPropertyName("payment_method")] string PaymentMethod,
    [property: JsonPropertyName("payment_status")] string PaymentStatus,
    [property: JsonPropertyName("payment_date")] DateTime PaymentDate,
    [property: JsonPropertyName("transaction_reference")] string TransactionReference)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
