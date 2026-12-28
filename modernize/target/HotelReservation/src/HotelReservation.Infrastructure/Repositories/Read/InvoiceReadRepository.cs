using System.Collections.Generic;
using System.Linq;
// NEW IMPORTS WILL BE ADDED HERE
// NEW IMPORTS WILL BE ADDED HERE
using System;
using System.Threading;
using System.Threading.Tasks;
using Dapper;
using HotelReservation.Application.Billing;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Configuration;

namespace HotelReservation.Infrastructure.Repositories.Read;

/// <summary>
/// Dapper read repository for invoice lookups (migrated from legacy <c>InvoiceRepository</c>).
/// SELECT queries only; writes are handled by EF Core write repositories.
/// </summary>
public sealed class InvoiceReadRepository : IInvoiceReadRepository
{
    /// <summary>
    /// Equivalent of legacy <c>db.Invoices.Any(i =&gt; i.ReservationId == reservationId)</c>.
    /// Returns 1 when at least one invoice references the reservation, otherwise 0.
    /// </summary>
    private const string ExistsInvoiceByReservationIdSql = """
        SELECT CAST(CASE WHEN EXISTS (
                   SELECT 1
                   FROM dbo.Invoice AS i
                   WHERE i.reservation_id = @ReservationId)
               THEN 1 ELSE 0 END AS BIT);
        """;

    /// <summary>
    /// Equivalent of legacy <c>db.Invoices.OrderByDescending(i =&gt; i.InvoiceId).ToList()</c>.
    /// Selects every invoice column ordered by identifier descending. The legacy <c>Include("Reservation")</c>
    /// is not loaded because the invoice list response and <c>RemainingBalance</c> do not read reservation data.
    /// </summary>
    private const string FindAllInvoicesSql = """
        SELECT i.invoice_id AS InvoiceId,
               i.reservation_id AS ReservationId,
               i.invoice_date AS InvoiceDate,
               i.subtotal AS Subtotal,
               i.tax_amount AS TaxAmount,
               i.total_amount AS TotalAmount,
               i.invoice_status AS InvoiceStatusCode
        FROM dbo.Invoice AS i
        ORDER BY i.invoice_id DESC;
        """;

    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Equivalent of legacy <c>db.Invoices.FirstOrDefault(i =&gt; i.ReservationId == reservationId)</c>.
    /// TOP (1) mirrors FirstOrDefault; no ORDER BY is added because the legacy query specifies none.
    /// </summary>
    private const string FindInvoiceByReservationIdSql = """
        SELECT TOP (1)
               i.invoice_id AS InvoiceId,
               i.reservation_id AS ReservationId,
               i.invoice_date AS InvoiceDate,
               i.subtotal AS Subtotal,
               i.tax_amount AS TaxAmount,
               i.total_amount AS TotalAmount,
               i.invoice_status AS InvoiceStatusCode
        FROM dbo.Invoice AS i
        WHERE i.reservation_id = @ReservationId;
        """;

    /// <summary>
    /// Equivalent of legacy <c>Include("Reservation")</c>: loads the scalar columns of the invoice's reservation.
    /// </summary>
    private const string FindReservationByIdSql = """
        SELECT r.reservation_id AS ReservationId,
               r.check_in_date AS CheckInDate,
               r.check_out_date AS CheckOutDate,
               r.booking_status AS BookingStatusCode,
               r.nightly_rate AS NightlyRate,
               r.total_amount AS TotalAmount,
               r.version AS Version
        FROM dbo.Reservation AS r
        WHERE r.reservation_id = @ReservationId;
        """;

    /// <summary>
    /// Equivalent of legacy <c>Include("LineItems")</c>: loads the line items of the invoice.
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
    public InvoiceReadRepository(IConnectionFactory connectionFactory)
    {
        _connectionFactory = connectionFactory ?? throw new ArgumentNullException(nameof(connectionFactory));
    }

    /// <inheritdoc />
    public async Task<bool> ExistsByReservationIdAsync(long reservationId, CancellationToken cancellationToken)
    {
        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        // Legacy: this.db.Invoices.Any(i => i.ReservationId == reservationId)
        return await connection.ExecuteScalarAsync<bool>(
            new CommandDefinition(
                ExistsInvoiceByReservationIdSql,
                new { ReservationId = reservationId },
                cancellationToken: cancellationToken));
    }

    /// <inheritdoc />
    public async Task<List<Invoice>> FindAllAsync(CancellationToken cancellationToken)
    {
        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        // Legacy: db.Invoices.Include("Reservation").OrderByDescending(i => i.InvoiceId).ToList()
        var invoices = await connection.QueryAsync<Invoice>(
            new CommandDefinition(
                FindAllInvoicesSql,
                cancellationToken: cancellationToken));

        return invoices.ToList();
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<Invoice?> FindByReservationIdAsync(long reservationId, CancellationToken cancellationToken)
    {
        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        // Legacy: db.Invoices.FirstOrDefault(i => i.ReservationId == reservationId)
        var invoice = await connection.QueryFirstOrDefaultAsync<Invoice>(
            new CommandDefinition(
                FindInvoiceByReservationIdSql,
                new { ReservationId = reservationId },
                cancellationToken: cancellationToken));

        // Legacy: FirstOrDefault returns null when no invoice matches; the Includes are then not applied.
        if (invoice is null)
        {
            return null;
        }

        // Legacy: .Include("Reservation")
        invoice.Reservation = await connection.QueryFirstOrDefaultAsync<Reservation>(
            new CommandDefinition(
                FindReservationByIdSql,
                new { ReservationId = invoice.ReservationId },
                cancellationToken: cancellationToken));

        // Legacy: .Include("LineItems")
        var lineItems = await connection.QueryAsync<InvoiceLineItem>(
            new CommandDefinition(
                FindLineItemsByInvoiceIdSql,
                new { InvoiceId = invoice.InvoiceId },
                cancellationToken: cancellationToken));

        // EF Core fix-up equivalent: each loaded line item is attached to its invoice.
        foreach (var lineItem in lineItems)
        {
            invoice.AddLineItem(lineItem);
        }

        return invoice;
    }
}
