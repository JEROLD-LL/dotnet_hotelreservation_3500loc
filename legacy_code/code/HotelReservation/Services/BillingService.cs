using System;
using System.Collections.Generic;
using System.Data.Entity;
using HotelReservation.Data;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Repositories;

namespace HotelReservation.Services
{
    public class BillingService
    {
        private readonly HotelDbContext db;
        private readonly ReservationRepository reservationRepository;
        private readonly InvoiceRepository invoiceRepository;
        private readonly PaymentRepository paymentRepository;
        private readonly PricingEngine pricingEngine;
        private readonly BusinessDateService businessDateService;
        private readonly OperationAuditLog auditLog;

        public BillingService(
            HotelDbContext db,
            ReservationRepository reservationRepository,
            InvoiceRepository invoiceRepository,
            PaymentRepository paymentRepository,
            PricingEngine pricingEngine,
            BusinessDateService businessDateService,
            OperationAuditLog auditLog)
        {
            this.db = db;
            this.reservationRepository = reservationRepository;
            this.invoiceRepository = invoiceRepository;
            this.paymentRepository = paymentRepository;
            this.pricingEngine = pricingEngine;
            this.businessDateService = businessDateService;
            this.auditLog = auditLog;
        }

        public Invoice GenerateInvoice(long reservationId)
        {
            Reservation reservation = this.reservationRepository.FindById(reservationId);
            if (reservation == null)
            {
                throw new ValidationException("Reservation not found: " + reservationId);
            }
            BookingStatus status = reservation.BookingStatus;
            if (status != BookingStatus.CHECKED_IN && status != BookingStatus.CHECKED_OUT)
            {
                throw new InvalidStateException("generateInvoice requires CHECKED_IN or CHECKED_OUT, found " + status);
            }
            if (this.invoiceRepository.ExistsByReservationId(reservationId))
            {
                throw new InvalidStateException("Invoice already exists for reservation_id " + reservationId);
            }
            PricingBreakdown breakdown = this.pricingEngine.CalculateReservationPrice(
                reservation.Room.RoomTypeId,
                reservation.RatePlanId,
                reservation.CheckInDate,
                reservation.CheckOutDate);
            Invoice invoice = new Invoice();
            invoice.Reservation = reservation;
            invoice.ReservationId = reservation.ReservationId;
            invoice.InvoiceDate = this.businessDateService.Today();
            invoice.Subtotal = breakdown.Subtotal;
            invoice.TaxAmount = breakdown.TaxAmount;
            invoice.TotalAmount = breakdown.TotalAmount;
            invoice.InvoiceStatus = InvoiceStatus.UNPAID;
            IList<decimal> nights = breakdown.NightRates;
            DateTime nightDate = reservation.CheckInDate;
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
            InvoiceLineItem taxLine = new InvoiceLineItem();
            taxLine.Description = "Tax";
            taxLine.Quantity = 1;
            taxLine.UnitPrice = breakdown.TaxAmount;
            taxLine.Amount = breakdown.TaxAmount;
            invoice.AddLineItem(taxLine);
            Invoice saved = this.invoiceRepository.Save(invoice);
            this.auditLog.Invoice(reservationId, saved.InvoiceId);
            return saved;
        }

        public Payment RecordPayment(long invoiceId, decimal amount, string paymentMethod)
        {
            using (DbContextTransaction scope = LocalTx.Begin(this.db))
            {
                Invoice invoice = this.invoiceRepository.FindById(invoiceId);
                if (invoice == null)
                {
                    throw new ValidationException("Invoice not found: " + invoiceId);
                }
                if (invoice.InvoiceStatus != InvoiceStatus.UNPAID
                    && invoice.InvoiceStatus != InvoiceStatus.PARTIALLY_PAID)
                {
                    throw new ValidationException(
                        "recordPayment requires UNPAID or PARTIALLY_PAID, found " + invoice.InvoiceStatus);
                }
                CanonicalValidators.RequirePositiveAmount(amount);
                string method = CanonicalValidators.RequirePaymentMethod(paymentMethod);
                decimal remaining = RemainingBalance(invoice);
                if (amount > remaining)
                {
                    throw new ValidationException("amount exceeds remaining balance " + remaining.ToString("0.00"));
                }
                Payment payment = new Payment();
                payment.Invoice = invoice;
                payment.InvoiceId = invoice.InvoiceId;
                payment.Amount = PricingBreakdown.Round2(amount);
                payment.PaymentMethod = method;
                payment.PaymentStatus = PaymentStatus.SUCCESSFUL;
                payment.PaymentDate = DateTime.Now;
                payment.TransactionReference = "PAY-" + Guid.NewGuid().ToString("N").Substring(0, 12);
                this.paymentRepository.Save(payment);
                decimal newRemaining = remaining - payment.Amount;
                if (newRemaining == 0m)
                {
                    invoice.InvoiceStatus = InvoiceStatus.PAID;
                }
                else
                {
                    invoice.InvoiceStatus = InvoiceStatus.PARTIALLY_PAID;
                }
                this.invoiceRepository.Save(invoice);
                this.auditLog.Payment(invoiceId, payment.PaymentId, payment.Amount.ToString("0.00"));
                LocalTx.Complete(scope);
                return payment;
            }
        }

        public decimal RemainingBalance(Invoice invoice)
        {
            List<Payment> successful = this.paymentRepository.FindByInvoiceIdAndPaymentStatus(
                invoice.InvoiceId, PaymentStatus.SUCCESSFUL);
            decimal paid = 0m;
            int i;
            for (i = 0; i < successful.Count; i++)
            {
                paid = paid + successful[i].Amount;
            }
            return PricingBreakdown.Round2(invoice.TotalAmount - paid);
        }
    }
}
