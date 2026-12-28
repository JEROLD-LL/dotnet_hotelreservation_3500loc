namespace HotelReservation.Application.Billing.Pdf;

/// <summary>
/// Stateless formatting helpers used when rendering the guest folio.
/// Migrated from the legacy InvoicePdfGenerator private helpers.
/// </summary>
public static class InvoicePdfFormatter
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Formats a decimal rate (e.g. 0.12) as a percentage string (e.g. "12%").
    /// Multiplies by 100 and renders with up to two decimal places, then appends "%".
    /// </summary>
    /// <param name="rate">The rate expressed as a fraction (0.12 = 12%).</param>
    /// <returns>The percentage string including the trailing "%" symbol.</returns>
    public static string Percent(decimal rate)
    {
        return (rate * 100m).ToString("0.##") + "%";
    }

    // NEW METHODS GO HERE
}
