// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Billing;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Persistence.Contexts;

namespace HotelReservation.Infrastructure.Repositories.Write;

/// <summary>
/// EF Core persistence for payments (migrated from legacy <c>PaymentRepository.Save</c>).
/// </summary>
public sealed class PaymentRepository : IPaymentWriteRepository
{
    // NEW CONSTANTS GO HERE

    private readonly HotelDbContext _dbContext;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the repository with the EF Core context.
    /// </summary>
    /// <param name="dbContext">EF Core context of the current request scope.</param>
    public PaymentRepository(HotelDbContext dbContext)
    {
        _dbContext = dbContext ?? throw new ArgumentNullException(nameof(dbContext));
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<Payment> SaveAsync(Payment entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: if (entity.PaymentId == 0) this.db.Payments.Add(entity); this.db.SaveChanges();
        if (entity.PaymentId == 0)
        {
            _dbContext.Payments.Add(entity);
        }

        await _dbContext.SaveChangesAsync(cancellationToken);
        return entity;
    }
}
