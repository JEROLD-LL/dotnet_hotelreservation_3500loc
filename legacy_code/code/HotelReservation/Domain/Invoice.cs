using System;
using System.Collections.Generic;
using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;

namespace HotelReservation.Domain
{
    [Table("Invoice")]
    public class Invoice
    {
        public Invoice()
        {
            this.LineItems = new List<InvoiceLineItem>();
            this.Payments = new List<Payment>();
        }

        [Key]
        [Column("invoice_id")]
        [DatabaseGenerated(DatabaseGeneratedOption.Identity)]
        public long InvoiceId { get; set; }

        [Column("reservation_id")]
        public long ReservationId { get; set; }

        [ForeignKey("ReservationId")]
        public virtual Reservation Reservation { get; set; }

        [Column("invoice_date", TypeName = "date")]
        public DateTime InvoiceDate { get; set; }

        [Column("subtotal")]
        public decimal Subtotal { get; set; }

        [Column("tax_amount")]
        public decimal TaxAmount { get; set; }

        [Column("total_amount")]
        public decimal TotalAmount { get; set; }

        [Column("invoice_status")]
        [Required]
        [MaxLength(32)]
        public string InvoiceStatusCode { get; set; }

        [NotMapped]
        public InvoiceStatus InvoiceStatus
        {
            get { return StatusCodec.ParseInvoice(this.InvoiceStatusCode); }
            set { this.InvoiceStatusCode = StatusCodec.Code(value); }
        }

        public virtual ICollection<InvoiceLineItem> LineItems { get; set; }

        public virtual ICollection<Payment> Payments { get; set; }

        public void AddLineItem(InvoiceLineItem item)
        {
            this.LineItems.Add(item);
            item.Invoice = this;
        }
    }
}
