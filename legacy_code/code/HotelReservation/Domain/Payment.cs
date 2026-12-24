using System;
using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;
using Newtonsoft.Json;

namespace HotelReservation.Domain
{
    [Table("Payment")]
    public class Payment
    {
        [Key]
        [Column("payment_id")]
        [DatabaseGenerated(DatabaseGeneratedOption.Identity)]
        public long PaymentId { get; set; }

        [Column("invoice_id")]
        public long InvoiceId { get; set; }

        [JsonIgnore]
        [ForeignKey("InvoiceId")]
        public virtual Invoice Invoice { get; set; }

        [Column("amount")]
        public decimal Amount { get; set; }

        [Column("payment_method")]
        [Required]
        [MaxLength(40)]
        public string PaymentMethod { get; set; }

        [Column("payment_status")]
        [Required]
        [MaxLength(32)]
        public string PaymentStatusCode { get; set; }

        [NotMapped]
        public PaymentStatus PaymentStatus
        {
            get { return StatusCodec.ParsePayment(this.PaymentStatusCode); }
            set { this.PaymentStatusCode = StatusCodec.Code(value); }
        }

        [Column("payment_date")]
        public DateTime PaymentDate { get; set; }

        [Column("transaction_reference")]
        [Required]
        [MaxLength(80)]
        public string TransactionReference { get; set; }
    }
}
