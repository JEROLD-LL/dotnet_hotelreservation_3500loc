using HotelReservation.Domain.Entities;
// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Infrastructure.Services.Documents;

/// <summary>
/// Stateless, null-safe text helper used when rendering invoice (guest folio) PDF content.
/// Migrated from the legacy private <c>InvoicePdfGenerator.Safe(string value)</c> and
/// <c>InvoicePdfGenerator.PhoneLine(Reservation stay)</c> methods.
/// </summary>
internal static class InvoicePdfTextHelper
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns an empty string when the supplied value is null; otherwise returns the value unchanged.
    /// </summary>
    /// <param name="value">The text value to be rendered in the folio.</param>
    /// <returns>The original value, or <see cref="string.Empty"/> when <paramref name="value"/> is null.</returns>
    internal static string Safe(string? value)
    {
        return value is null ? string.Empty : value;
    }

    /// <summary>
    /// Returns the guest phone number for the folio "Billed to" block.
    /// Returns an empty string when the phone is null, empty or whitespace-only; otherwise returns the phone unchanged.
    /// Migrated from the legacy private <c>InvoicePdfGenerator.PhoneLine(Reservation stay)</c> method.
    /// </summary>
    /// <param name="stay">The reservation whose guest phone is rendered.</param>
    /// <returns>The guest phone, or <see cref="string.Empty"/> when the phone is null, empty or whitespace-only.</returns>
    /// <exception cref="ArgumentNullException">Thrown when <paramref name="stay"/> is null.</exception>
    internal static string PhoneLine(Reservation stay)
    {
        ArgumentNullException.ThrowIfNull(stay);

        string phone = stay.Guest.Phone;
        if (string.IsNullOrEmpty(phone) || phone.Trim().Length == 0)
        {
            return string.Empty;
        }

        return phone;
    }

    // NEW METHODS GO HERE
}
