// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.Billing;

/// <summary>
/// Write-side port for payment persistence (EF Core in Infrastructure).
/// Migrated from legacy <c>PaymentRepository.Save</c>.
/// Internal backend port only: no HTTP endpoint is exposed for it.
/// </summary>
public interface IPaymentWriteRepository
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE

    /// <summary>
    /// Inserts a new payment (identifier 0) and saves the changes. Migrated from legacy <c>PaymentRepository.Save</c>.
    /// </summary>
    /// <param name="entity">Payment to persist.</param>
    /// <param name="cancellationToken">Token used to cancel the save.</param>
    /// <returns>The persisted payment.</returns>
    Task<Payment> SaveAsync(Payment entity, CancellationToken cancellationToken);
}
