using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;

namespace HotelReservation.Domain
{
    [Table("RatePlan")]
    public class RatePlan
    {
        [Key]
        [Column("rate_plan_id")]
        [DatabaseGenerated(DatabaseGeneratedOption.Identity)]
        public long RatePlanId { get; set; }

        [Column("room_type_id")]
        public long RoomTypeId { get; set; }

        [ForeignKey("RoomTypeId")]
        public virtual RoomType RoomType { get; set; }

        [Column("name")]
        [Required]
        [MaxLength(120)]
        public string Name { get; set; }

        [Column("description")]
        [Required]
        [MaxLength(500)]
        public string Description { get; set; }

        [Column("discount_percentage")]
        public decimal DiscountPercentage { get; set; }
    }
}
