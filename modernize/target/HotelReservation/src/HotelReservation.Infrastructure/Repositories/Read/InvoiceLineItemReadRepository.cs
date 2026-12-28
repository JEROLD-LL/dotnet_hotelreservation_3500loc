// NEW IMPORTS WILL BE ADDED HERE
using Dapper;
using HotelReservation.Application.Billing;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Configuration;

namespace HotelReservation.Infrastructure.Repositories.Read;

/// <summary>
/// Dapper read repository for invoice line item lookups (migrated from legacy <c>InvoiceLineItemRepository</c>).
/// SELECT queries only; writes are handled by EF Core write repositories.
/// </summary>
public sealed class InvoiceLineItemReadRepository : IInvoiceLineItemReadRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Equivalent of legacy <c>db.InvoiceLineItems.Where(l => l.InvoiceId == invoiceId).OrderBy(l => l.InvoiceLineItemId).ToList()</c>.
    /// </summary>
    private const string FindLineItemsByInvoiceIdSql = """
        SELECT l.invoice_line_item_id AS InvoiceLineItemId,
               l.invoice_id AS InvoiceId,
               l.description AS Description,
               l.quantity AS Quantity,
               l.unit_price AS UnitPrice,
               l.amount AS Amount
        FROM dbo.InvoiceLineItem AS l
        WHERE l.invoice_id = @InvoiceId
        ORDER BY l.invoice_line_item_id;
        """;

    // NEW ATTRIBUTES GO HERE

    private readonly IConnectionFactory _connectionFactory;

    /// <summary>
    /// Initializes the repository with the connection factory.
    /// </summary>
    /// <param name="connectionFactory">Factory that creates SQL Server connections.</param>
    public InvoiceLineItemReadRepository(IConnectionFactory connectionFactory)
    {
        _connectionFactory = connectionFactory ?? throw new ArgumentNullException(nameof(connectionFactory));
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<IReadOnlyList<InvoiceLineItem>> FindByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken)
    {
        var command = new CommandDefinition(
            FindLineItemsByInvoiceIdSql,
            new { InvoiceId = invoiceId },
            cancellationToken: cancellationToken);

        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        // Legacy: .ToList()
        var lineItems = await connection.QueryAsync<InvoiceLineItem>(command);
        return lineItems.ToList();
    }
}
