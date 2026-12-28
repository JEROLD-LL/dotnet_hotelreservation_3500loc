// NEW IMPORTS WILL BE ADDED HERE
using Dapper;
using HotelReservation.Application.Billing;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using HotelReservation.Infrastructure.Configuration;

namespace HotelReservation.Infrastructure.Repositories.Read;

/// <summary>
/// Dapper read repository for payment lookups (migrated from legacy <c>PaymentRepository</c>).
/// SELECT queries only; writes are handled by EF Core write repositories.
/// </summary>
public sealed class PaymentReadRepository : IPaymentReadRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Equivalent of legacy <c>db.Payments.Where(p => p.InvoiceId == invoiceId).OrderBy(p => p.PaymentId).ToList()</c>.
    /// </summary>
    private const string FindAllPaymentsByInvoiceIdSql = """
        SELECT p.payment_id AS PaymentId,
               p.invoice_id AS InvoiceId,
               p.amount AS Amount,
               p.payment_method AS PaymentMethod,
               p.payment_status AS PaymentStatusCode,
               p.payment_date AS PaymentDate,
               p.transaction_reference AS TransactionReference
        FROM dbo.Payment AS p
        WHERE p.invoice_id = @InvoiceId
        ORDER BY p.payment_id;
        """;

    /// <summary>
    /// Equivalent of legacy <c>db.Payments.Where(p => p.InvoiceId == invoiceId &amp;&amp; p.PaymentStatusCode == code).ToList()</c>.
    /// The status code is supplied by <c>StatusCodec.Code(PaymentStatus)</c> as a parameter.
    /// </summary>
    private const string FindPaymentsByInvoiceIdAndStatusSql = """
        SELECT p.payment_id AS PaymentId,
               p.invoice_id AS InvoiceId,
               p.amount AS Amount,
               p.payment_method AS PaymentMethod,
               p.payment_status AS PaymentStatusCode,
               p.payment_date AS PaymentDate,
               p.transaction_reference AS TransactionReference
        FROM dbo.Payment AS p
        WHERE p.invoice_id = @InvoiceId
          AND p.payment_status = @PaymentStatusCode;
        """;

    // NEW ATTRIBUTES GO HERE

    private readonly IConnectionFactory _connectionFactory;

    /// <summary>
    /// Initializes the repository with the connection factory.
    /// </summary>
    /// <param name="connectionFactory">Factory that creates SQL Server connections.</param>
    public PaymentReadRepository(IConnectionFactory connectionFactory)
    {
        _connectionFactory = connectionFactory ?? throw new ArgumentNullException(nameof(connectionFactory));
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<Payment>> FindByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken)
    {
        var command = new CommandDefinition(
            FindAllPaymentsByInvoiceIdSql,
            new { InvoiceId = invoiceId },
            cancellationToken: cancellationToken);

        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        // Legacy: .ToList()
        var payments = await connection.QueryAsync<Payment>(command);
        return payments.ToList();
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<IReadOnlyList<Payment>> FindByInvoiceIdAndPaymentStatusAsync(
        long invoiceId,
        PaymentStatus status,
        CancellationToken cancellationToken)
    {
        // Legacy: string code = StatusCodec.Code(status);
        string code = StatusCodec.Code(status);

        var command = new CommandDefinition(
            FindPaymentsByInvoiceIdAndStatusSql,
            new { InvoiceId = invoiceId, PaymentStatusCode = code },
            cancellationToken: cancellationToken);

        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        // Legacy: .ToList()
        var payments = await connection.QueryAsync<Payment>(command);
        return payments.ToList();
    }
}
