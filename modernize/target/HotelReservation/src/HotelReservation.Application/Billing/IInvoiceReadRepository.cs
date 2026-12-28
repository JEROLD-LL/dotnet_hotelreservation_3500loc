using System.Collections.Generic;
// NEW IMPORTS WILL BE ADDED HERE
using System.Threading;
using System.Threading.Tasks;
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Billing;

/// <summary>
/// Read-side port for invoice lookups used by the billing use case.
/// Implemented with Dapper in the Infrastructure layer.
/// </summary>
public interface IInvoiceReadRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Returns whether an invoice already exists for the given reservation.
    /// Migrated from legacy <c>InvoiceRepository.ExistsByReservationId(long reservationId)</c>
    /// (<c>db.Invoices.Any(i =&gt; i.ReservationId == reservationId)</c>).
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation to check.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns><c>true</c> when at least one invoice references the reservation; otherwise <c>false</c>.</returns>
    Task<bool> ExistsByReservationIdAsync(long reservationId, CancellationToken cancellationToken);

    /// <summary>
    /// Returns all invoices ordered by invoice identifier descending (newest first).
    /// Migrated from legacy <c>InvoiceRepository.FindAll()</c>
    /// (<c>db.Invoices.Include("Reservation").OrderByDescending(i =&gt; i.InvoiceId).ToList()</c>).
    /// </summary>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>All invoices ordered by identifier descending (empty when none exist).</returns>
    Task<List<Invoice>> FindAllAsync(CancellationToken cancellationToken);

    // NEW METHODS GO HERE

    /// <summary>
    /// Returns the invoice of a reservation with its reservation and its line items loaded.
    /// Migrated from legacy <c>InvoiceRepository.FindByReservationId(long reservationId)</c>
    /// (<c>db.Invoices.Include("Reservation").Include("LineItems").FirstOrDefault(i => i.ReservationId == reservationId)</c>).
    /// </summary>
    /// <param name="reservationId">Identifier of the reservation the invoice belongs to.</param>
    /// <param name="cancellationToken">Token used to cancel the lookup.</param>
    /// <returns>The first invoice of the reservation, or <c>null</c> when none exists.</returns>
    Task<Invoice?> FindByReservationIdAsync(long reservationId, CancellationToken cancellationToken);
}
