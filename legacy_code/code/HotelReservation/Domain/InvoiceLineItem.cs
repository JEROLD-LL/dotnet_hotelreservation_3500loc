using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;
using Newtonsoft.Json;

namespace HotelReservation.Domain
{
    [Table("InvoiceLineItem")]
    public class InvoiceLineItem
    {
        [Key]
        [Column("invoice_line_item_id")]
        [DatabaseGenerated(DatabaseGeneratedOption.Identity)]
        public long InvoiceLineItemId { get; set; }

        [Column("invoice_id")]
        public long InvoiceId { get; set; }

        [JsonIgnore]
        [ForeignKey("InvoiceId")]
        public virtual Invoice Invoice { get; set; }

        [Column("description")]
        [Required]
        [MaxLength(250)]
        public string Description { get; set; }

        [Column("quantity")]
        public int Quantity { get; set; }

        [Column("unit_price")]
        public decimal UnitPrice { get; set; }

        [Column("amount")]
        public decimal Amount { get; set; }
    }
}
