using HotelReservation.Application.Billing.Pdf;
using HotelReservation.Application.Pricing;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.Common.Validation;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Mappings;
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using HotelReservation.Domain.Services;

namespace HotelReservation.Application.Billing;

/// <summary>
/// Billing use case service. Migrated from legacy <c>BillingService.RecordPayment</c>, <c>FindByInvoiceIdAndPaymentStatus</c>
/// and <c>RemainingBalance</c>. Business rules, their order and their error messages are kept identical to the legacy implementation.
/// Internal backend service only: no HTTP endpoint is exposed for it.
/// </summary>
public sealed class BillingService : IBillingService
{
    // NEW CONSTANTS GO HERE

    private readonly IInvoiceWriteRepository _invoiceWriteRepository;
    private readonly IPaymentWriteRepository _paymentWriteRepository;
    private readonly IPaymentReadRepository _paymentReadRepository;
    private readonly IInvoiceLineItemReadRepository _invoiceLineItemReadRepository;
    private readonly IInvoiceReadRepository _invoiceReadRepository;
    private readonly IUnitOfWork _unitOfWork;
    private readonly IAuditLog _auditLog;
    private readonly IReservationReadRepository _reservationReadRepository;

    private readonly IInvoicePdfGenerator _invoicePdfGenerator;
    private readonly IPricingEngine _pricingEngine;
    private readonly IBusinessDateService _businessDateService;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the service with its collaborators (constructor injection).
    /// </summary>
    /// <param name="invoiceWriteRepository">Write-side repository used to load and update invoices.</param>
    /// <param name="paymentWriteRepository">Write-side repository used to persist payments.</param>
    /// <param name="paymentReadRepository">Read-side repository used for payment lookups.</param>
    /// <param name="invoiceLineItemReadRepository">Read-side repository used for invoice line item lookups.</param>
    /// <param name="invoiceReadRepository">Read-side repository used for invoice lookups by reservation.</param>
    /// <param name="unitOfWork">Unit of work that starts the local transaction.</param>
    /// <param name="auditLog">Audit log that records the recorded payment.</param>
    /// <param name="reservationReadRepository">Read-side repository used to load the reservation of an invoice for the guest folio.</param>
    /// <param name="invoicePdfGenerator">Renderer of the A4 guest folio PDF (legacy <c>App.Pdf</c>).</param>
    /// <param name="pricingEngine">Pricing engine that prices the stay for invoice generation (legacy <c>Pricing</c>).</param>
    /// <param name="businessDateService">Business date source for the invoice date (legacy <c>BusinessDate</c>).</param>
    public BillingService(
        IInvoiceWriteRepository invoiceWriteRepository,
        IPaymentWriteRepository paymentWriteRepository,
        IPaymentReadRepository paymentReadRepository,
        IInvoiceLineItemReadRepository invoiceLineItemReadRepository,
        IInvoiceReadRepository invoiceReadRepository,
        IUnitOfWork unitOfWork,
        IAuditLog auditLog,
        IReservationReadRepository reservationReadRepository,
        IInvoicePdfGenerator invoicePdfGenerator,
        IPricingEngine pricingEngine,
        IBusinessDateService businessDateService)
    {
        _reservationReadRepository = reservationReadRepository ?? throw new ArgumentNullException(nameof(reservationReadRepository));
        _invoiceWriteRepository = invoiceWriteRepository ?? throw new ArgumentNullException(nameof(invoiceWriteRepository));
        _paymentWriteRepository = paymentWriteRepository ?? throw new ArgumentNullException(nameof(paymentWriteRepository));
        _paymentReadRepository = paymentReadRepository ?? throw new ArgumentNullException(nameof(paymentReadRepository));
        _invoiceLineItemReadRepository = invoiceLineItemReadRepository ?? throw new ArgumentNullException(nameof(invoiceLineItemReadRepository));
        _invoiceReadRepository = invoiceReadRepository ?? throw new ArgumentNullException(nameof(invoiceReadRepository));
        _unitOfWork = unitOfWork ?? throw new ArgumentNullException(nameof(unitOfWork));
        _auditLog = auditLog ?? throw new ArgumentNullException(nameof(auditLog));
        _invoicePdfGenerator = invoicePdfGenerator ?? throw new ArgumentNullException(nameof(invoicePdfGenerator));
        _pricingEngine = pricingEngine ?? throw new ArgumentNullException(nameof(pricingEngine));
        _businessDateService = businessDateService ?? throw new ArgumentNullException(nameof(businessDateService));
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<InvoiceLineItemDto>> FindByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken)
    {
        // Legacy: List<InvoiceLineItem> lines = App.InvoiceLines.FindByInvoiceId(invoice_id);
        var lineItems = await _invoiceLineItemReadRepository.FindByInvoiceIdAsync(invoiceId, cancellationToken);

        return lineItems.Select(InvoiceLineItemMapper.ToDto).ToList();
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<PaymentDto>> FindPaymentsByInvoiceIdAsync(long invoiceId, CancellationToken cancellationToken)
    {
        // Legacy: List<Payment> payments = App.Payments.FindByInvoiceId(invoice_id);
        var payments = await _paymentReadRepository.FindByInvoiceIdAsync(invoiceId, cancellationToken);

        return payments.Select(PaymentMapper.ToDto).ToList();
    }

    /// <inheritdoc />
    public async Task<InvoiceDetailDto> GetInvoiceDetailAsync(long invoiceId, CancellationToken cancellationToken)
    {
        // Legacy: Invoice invoice = App.Invoices.FindById(invoice_id);
        Invoice? invoice = await _invoiceWriteRepository.FindByIdAsync(invoiceId, cancellationToken);

        // Legacy: if (invoice == null) { throw new ValidationException("Invoice not found"); }
        if (invoice is null)
        {
            throw new ValidationException("Invoice not found");
        }

        // Legacy: ViewBag.lines = App.InvoiceLines.FindByInvoiceId(invoice_id);
        IReadOnlyList<InvoiceLineItemDto> lines = await FindByInvoiceIdAsync(invoiceId, cancellationToken);

        // Legacy: ViewBag.payments = App.Payments.FindByInvoiceId(invoice_id);
        IReadOnlyList<PaymentDto> payments = await FindPaymentsByInvoiceIdAsync(invoiceId, cancellationToken);

        // Legacy: ViewBag.remaining = App.Billing.RemainingBalance(invoice);
        decimal remaining = await RemainingBalanceAsync(invoice, cancellationToken);

        // Legacy: ViewBag.invoice = invoice;
        return new InvoiceDetailDto(InvoiceMapper.ToDto(invoice), lines, payments, remaining);
    }

    /// <inheritdoc />
    public async Task<Invoice?> FindByReservationIdAsync(long reservationId, CancellationToken cancellationToken)
    {
        // Legacy: Invoice invoice = App.Invoices.FindByReservationId(reservation_id);
        // The invoice is returned as loaded (reservation and line items included), matching the legacy EF query.
        return await _invoiceReadRepository.FindByReservationIdAsync(reservationId, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<Reservation> GetInvoiceReservationAsync(long reservationId, CancellationToken cancellationToken)
    {
        // Legacy: invoice.Reservation (lazy navigation) read by Views/Invoices/Print.cshtml.
        Reservation? reservation = await _reservationReadRepository.FindByIdAsync(reservationId, cancellationToken);

        // Legacy: a missing navigation raised NullReferenceException while rendering the view (HTTP 500).
        if (reservation is null)
        {
            throw new InvalidOperationException("Reservation " + reservationId + " of the invoice does not exist.");
        }

        return reservation;
    }

    /// <inheritdoc />
    public async Task<byte[]> GenerateInvoicePdfAsync(long invoiceId, CancellationToken cancellationToken)
    {
        // Legacy: Invoice invoice = App.Invoices.FindById(invoice_id);
        Invoice? invoice = await _invoiceWriteRepository.FindByIdAsync(invoiceId, cancellationToken);

        // Legacy: if (invoice == null) { throw new ValidationException("Invoice not found"); }
        if (invoice is null)
        {
            throw new ValidationException("Invoice not found");
        }

        // Legacy: List<InvoiceLineItem> lines = App.InvoiceLines.FindByInvoiceId(invoice_id);
        IReadOnlyList<InvoiceLineItem> lines = await _invoiceLineItemReadRepository.FindByInvoiceIdAsync(invoiceId, cancellationToken);

        // Legacy: List<Payment> payments = App.Payments.FindByInvoiceId(invoice_id);
        IReadOnlyList<Payment> payments = await _paymentReadRepository.FindByInvoiceIdAsync(invoiceId, cancellationToken);

        // Legacy: byte[] pdf = App.Pdf.Generate(invoice, lines, payments);
        return _invoicePdfGenerator.Generate(invoice, lines.ToList(), payments.ToList());
    }

    /// <inheritdoc />
    public async Task<bool> ExistsByReservationIdAsync(long reservationId, CancellationToken cancellationToken)
    {
        // Legacy: this.invoiceRepository.ExistsByReservationId(reservationId)
        return await _invoiceReadRepository.ExistsByReservationIdAsync(reservationId, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<Invoice> GenerateInvoiceAsync(long reservationId, CancellationToken cancellationToken)
    {
        // Legacy: Reservation reservation = this.reservationRepository.FindById(reservationId);
        Reservation? reservation = await _reservationReadRepository.FindByIdAsync(reservationId, cancellationToken);

        // Legacy: if (reservation == null) { throw new ValidationException("Reservation not found: " + reservationId); }
        if (reservation is null)
        {
            throw new ValidationException("Reservation not found: " + reservationId);
        }

        // Legacy: BookingStatus status = reservation.BookingStatus;
        BookingStatus status = reservation.BookingStatus;

        // Legacy: if (status != CHECKED_IN && status != CHECKED_OUT) { throw new InvalidStateException(...); }
        if (status != BookingStatus.CHECKED_IN && status != BookingStatus.CHECKED_OUT)
        {
            throw new InvalidStateException("generateInvoice requires CHECKED_IN or CHECKED_OUT, found " + status);
        }

        // Legacy: if (this.invoiceRepository.ExistsByReservationId(reservationId)) { throw new InvalidStateException(...); }
        if (await _invoiceReadRepository.ExistsByReservationIdAsync(reservationId, cancellationToken))
        {
            throw new InvalidStateException("Invoice already exists for reservation_id " + reservationId);
        }

        // Legacy: PricingBreakdown breakdown = this.pricingEngine.CalculateReservationPrice(roomTypeId, ratePlanId, checkIn, checkOut);
        PriceBreakdownDto breakdown = await _pricingEngine.CalculateReservationPriceAsync(
            reservation.Room.RoomType.RoomTypeId,
            reservation.RatePlan.RatePlanId,
            reservation.CheckInDate,
            reservation.CheckOutDate,
            cancellationToken);

        // Legacy: Invoice invoice = new Invoice(); invoice.Reservation = reservation; invoice.ReservationId = reservation.ReservationId;
        Invoice invoice = new Invoice();
        invoice.Reservation = reservation;
        invoice.ReservationId = reservation.ReservationId;

        // Legacy: invoice.InvoiceDate = this.businessDateService.Today();
        invoice.InvoiceDate = _businessDateService.Today();

        // Legacy: invoice.Subtotal / TaxAmount / TotalAmount = breakdown values
        invoice.Subtotal = breakdown.Subtotal;
        invoice.TaxAmount = breakdown.TaxAmount;
        invoice.TotalAmount = breakdown.TotalAmount;

        // Legacy: invoice.InvoiceStatus = InvoiceStatus.UNPAID; (NotMapped property, persisted through StatusCodec)
        invoice.InvoiceStatusCode = StatusCodec.Code(InvoiceStatus.UNPAID);

        // Legacy: IList<decimal> nights = breakdown.NightRates;
        IReadOnlyList<decimal> nights = breakdown.NightRates;

        // Legacy: DateTime nightDate = reservation.CheckInDate;
        DateTime nightDate = reservation.CheckInDate;

        // Legacy: one line item per night, description "Night yyyy-MM-dd", quantity 1, nightly rate as unit price and amount.
        int i;
        for (i = 0; i < nights.Count; i++)
        {
            decimal unit = nights[i];
            InvoiceLineItem line = new InvoiceLineItem();
            line.Description = "Night " + nightDate.ToString("yyyy-MM-dd");
            line.Quantity = 1;
            line.UnitPrice = unit;
            line.Amount = unit;
            invoice.AddLineItem(line);
            nightDate = nightDate.AddDays(1);
        }

        // Legacy: tax line item, description "Tax", quantity 1, tax amount as unit price and amount.
        InvoiceLineItem taxLine = new InvoiceLineItem();
        taxLine.Description = "Tax";
        taxLine.Quantity = 1;
        taxLine.UnitPrice = breakdown.TaxAmount;
        taxLine.Amount = breakdown.TaxAmount;
        invoice.AddLineItem(taxLine);

        // Legacy: Invoice saved = this.invoiceRepository.Save(invoice);
        Invoice saved = await _invoiceWriteRepository.SaveAsync(invoice, cancellationToken);

        // Legacy: this.auditLog.Invoice(reservationId, saved.InvoiceId);
        _auditLog.Invoice(reservationId, saved.InvoiceId);

        // Legacy: return saved;
        return saved;
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<InvoiceRowDto>> ListInvoiceRowsAsync(CancellationToken cancellationToken)
    {
        // Legacy: List<Invoice> invoices = App.Invoices.FindAll();
        List<Invoice> invoices = await _invoiceReadRepository.FindAllAsync(cancellationToken);

        // Legacy: List<InvoiceRow> rows = new List<InvoiceRow>(); for (i = 0; i < invoices.Count; i++) { ... }
        var rows = new List<InvoiceRowDto>();
        int i;
        for (i = 0; i < invoices.Count; i++)
        {
            Invoice invoice = invoices[i];

            // Legacy: row.Invoice = invoice; row.Remaining = App.Billing.RemainingBalance(invoice); rows.Add(row);
            decimal remaining = await RemainingBalanceAsync(invoice, cancellationToken);
            rows.Add(new InvoiceRowDto(InvoiceMapper.ToDto(invoice), remaining));
        }

        return rows;
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<PaymentDto> RecordPaymentAsync(RecordPaymentCommand command, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(command);

        // Legacy: using (DbContextTransaction scope = LocalTx.Begin(this.db)) { ... }
        // A null scope means an ambient transaction already exists; disposing without commit rolls back (legacy using semantics).
        await using ILocalTransactionScope? scope = await _unitOfWork.BeginLocalTransactionAsync(cancellationToken);

        // Legacy: Invoice invoice = this.invoiceRepository.FindById(invoiceId);
        Invoice? invoice = await _invoiceWriteRepository.FindByIdAsync(command.InvoiceId, cancellationToken);
        if (invoice is null)
        {
            throw new ValidationException("Invoice not found: " + command.InvoiceId);
        }

        // Legacy: invoice.InvoiceStatus (getter parsed from InvoiceStatusCode through StatusCodec)
        InvoiceStatus invoiceStatus = StatusCodec.ParseInvoice(invoice.InvoiceStatusCode);
        if (invoiceStatus != InvoiceStatus.UNPAID
            && invoiceStatus != InvoiceStatus.PARTIALLY_PAID)
        {
            throw new ValidationException(
                "recordPayment requires UNPAID or PARTIALLY_PAID, found " + invoiceStatus);
        }

        // Legacy: CanonicalValidators.RequirePositiveAmount(amount);
        CanonicalValidators.RequirePositiveAmount(command.Amount);

        // Legacy: string method = CanonicalValidators.RequirePaymentMethod(paymentMethod);
        string method = CanonicalValidators.RequirePaymentMethod(command.PaymentMethod);

        // Legacy: decimal remaining = RemainingBalance(invoice);
        decimal remaining = await RemainingBalanceAsync(invoice, cancellationToken);
        if (command.Amount > remaining)
        {
            throw new ValidationException("amount exceeds remaining balance " + remaining.ToString("0.00"));
        }

        // Legacy: Payment payment = new Payment(); ... payment.PaymentStatus = PaymentStatus.SUCCESSFUL;
        Payment payment = new Payment();
        payment.Invoice = invoice;
        payment.InvoiceId = invoice.InvoiceId;
        payment.Amount = PricingBreakdown.Round2(command.Amount);
        payment.PaymentMethod = method;
        payment.PaymentStatusCode = StatusCodec.Code(PaymentStatus.SUCCESSFUL);
        payment.PaymentDate = DateTime.Now;
        payment.TransactionReference = "PAY-" + Guid.NewGuid().ToString("N").Substring(0, 12);

        // Legacy: this.paymentRepository.Save(payment);
        await _paymentWriteRepository.SaveAsync(payment, cancellationToken);

        // Legacy: decimal newRemaining = remaining - payment.Amount;
        decimal newRemaining = remaining - payment.Amount;
        if (newRemaining == 0m)
        {
            invoice.InvoiceStatusCode = StatusCodec.Code(InvoiceStatus.PAID);
        }
        else
        {
            invoice.InvoiceStatusCode = StatusCodec.Code(InvoiceStatus.PARTIALLY_PAID);
        }

        // Legacy: this.invoiceRepository.Save(invoice);
        await _invoiceWriteRepository.SaveAsync(invoice, cancellationToken);

        // Legacy: this.auditLog.Payment(invoiceId, payment.PaymentId, payment.Amount.ToString("0.00"));
        _auditLog.Payment(command.InvoiceId, payment.PaymentId, payment.Amount.ToString("0.00"));

        // Legacy: LocalTx.Complete(scope);
        if (scope is not null)
        {
            await scope.CommitAsync(cancellationToken);
        }

        // Legacy: return payment;
        return PaymentMapper.ToDto(payment);
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<PaymentDto>> FindByInvoiceIdAndPaymentStatusAsync(
        long invoiceId,
        PaymentStatus status,
        CancellationToken cancellationToken)
    {
        // Legacy: PaymentRepository.FindByInvoiceIdAndPaymentStatus(invoiceId, status) returns List<Payment>.
        var payments = await _paymentReadRepository.FindByInvoiceIdAndPaymentStatusAsync(
            invoiceId,
            status,
            cancellationToken);

        return payments.Select(PaymentMapper.ToDto).ToList();
    }

    /// <inheritdoc />
    public async Task<decimal> RemainingBalanceAsync(Invoice invoice, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(invoice);

        // Legacy: List<Payment> successful = this.paymentRepository.FindByInvoiceIdAndPaymentStatus(
        //             invoice.InvoiceId, PaymentStatus.SUCCESSFUL);
        IReadOnlyList<Payment> successful = await _paymentReadRepository.FindByInvoiceIdAndPaymentStatusAsync(
            invoice.InvoiceId,
            PaymentStatus.SUCCESSFUL,
            cancellationToken);

        // Legacy: decimal paid = 0m; for (i = 0; i < successful.Count; i++) paid = paid + successful[i].Amount;
        decimal paid = 0m;
        int i;
        for (i = 0; i < successful.Count; i++)
        {
            paid = paid + successful[i].Amount;
        }

        // Legacy: return PricingBreakdown.Round2(invoice.TotalAmount - paid);
        return PricingBreakdown.Round2(invoice.TotalAmount - paid);
    }
}
