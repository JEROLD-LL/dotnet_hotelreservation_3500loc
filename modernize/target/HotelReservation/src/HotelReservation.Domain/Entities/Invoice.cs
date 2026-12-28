using System;
// NEW IMPORTS WILL BE ADDED HERE
using System.Collections.Generic;

namespace HotelReservation.Domain.Entities
{
    /// <summary>
    /// Invoice entity (legacy table "Invoice"). Migrated members: the parameterless constructor, which initializes
    /// <see cref="LineItems"/> and <see cref="Payments"/>.
    /// Persistence mapping lives in Infrastructure (InvoiceConfiguration), not in the Domain layer.
    /// </summary>
    public class Invoice
    {
        /// <summary>
        /// Primary key (legacy property <c>InvoiceId</c>). Read by <c>BillingService.RemainingBalance</c>.
        /// </summary>
        public long InvoiceId { get; set; }

        /// <summary>
        /// Total amount billed on the invoice (legacy property <c>TotalAmount</c>). Read by <c>BillingService.RemainingBalance</c>.
        /// </summary>
        public decimal TotalAmount { get; set; }

        /// <summary>
        /// Persisted invoice status code (legacy column "invoice_status", required, max length 32).
        /// Stored as the enum member name produced by <c>StatusCodec.Code(InvoiceStatus)</c>; read and written
        /// through <c>StatusCodec.ParseInvoice</c> / <c>StatusCodec.Code</c> (legacy <c>InvoiceStatus</c> NotMapped property).
        /// </summary>
        public string InvoiceStatusCode { get; set; } = string.Empty;

        /// <summary>
        /// Foreign key to the reservation the invoice belongs to (legacy column "reservation_id").
        /// </summary>
        public long ReservationId { get; set; }

        /// <summary>
        /// Business date of the invoice (legacy column "invoice_date", type date).
        /// </summary>
        public DateTime InvoiceDate { get; set; }

        /// <summary>
        /// Subtotal before tax (legacy column "subtotal").
        /// </summary>
        public decimal Subtotal { get; set; }

        /// <summary>
        /// Tax amount (legacy column "tax_amount").
        /// </summary>
        public decimal TaxAmount { get; set; }

        /// <summary>
        /// Navigation to the reservation the invoice belongs to (legacy virtual property <c>Reservation</c>,
        /// loaded by <c>Include("Reservation")</c>). Nullable and not pre-initialized so that EF Core writes
        /// never cascade a placeholder reservation.
        /// </summary>
        public Reservation? Reservation { get; set; }

        // NEW ATTRIBUTES GO HERE

        /// <summary>
        /// Invoice line items (legacy virtual collection <c>LineItems</c>).
        /// Initialized to an empty list by the constructor.
        /// </summary>
        public ICollection<InvoiceLineItem> LineItems { get; set; }

        /// <summary>
        /// Payments recorded against the invoice (legacy virtual collection <c>Payments</c>).
        /// Initialized to an empty list by the constructor.
        /// </summary>
        public ICollection<Payment> Payments { get; set; }

        /// <summary>
        /// Creates an invoice with empty line item and payment collections.
        /// Migrated from the legacy <c>Invoice()</c> constructor.
        /// </summary>
        public Invoice()
        {
            this.LineItems = new List<InvoiceLineItem>();
            this.Payments = new List<Payment>();
        }

        /// <summary>
        /// Adds a line item to this invoice and sets the item's back-reference to this invoice.
        /// Migrated from the legacy <c>Invoice.AddLineItem(InvoiceLineItem item)</c> method.
        /// </summary>
        /// <param name="item">The invoice line item to add.</param>
        public void AddLineItem(InvoiceLineItem item)
        {
            this.LineItems.Add(item);
            item.Invoice = this;
        }

        // NEW METHODS GO HERE
    }
}
