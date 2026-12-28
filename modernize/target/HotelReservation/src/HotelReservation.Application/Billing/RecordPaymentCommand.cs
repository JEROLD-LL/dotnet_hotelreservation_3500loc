// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Billing;

/// <summary>
/// Command for recording a payment against an invoice (migrated from the legacy
/// <c>BillingService.RecordPayment(long invoiceId, decimal amount, string paymentMethod)</c> parameters).
/// </summary>
/// <param name="InvoiceId">Identifier of the invoice the payment is applied to.</param>
/// <param name="Amount">Amount to pay; must be greater than 0 and not exceed the remaining balance.</param>
/// <param name="PaymentMethod">Payment method; null, empty or whitespace defaults to CASH (<c>CanonicalValidators.RequirePaymentMethod</c>).</param>
public sealed record RecordPaymentCommand(
    long InvoiceId,
    decimal Amount,
    string? PaymentMethod)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
