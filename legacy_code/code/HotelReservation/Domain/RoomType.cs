using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;

namespace HotelReservation.Domain
{
    [Table("RoomType")]
    public class RoomType
    {
        [Key]
        [Column("room_type_id")]
        [DatabaseGenerated(DatabaseGeneratedOption.Identity)]
        public long RoomTypeId { get; set; }

        [Column("name")]
        [Required]
        [MaxLength(120)]
        public string Name { get; set; }

        [Column("description")]
        [Required]
        [MaxLength(500)]
        public string Description { get; set; }

        [Column("capacity")]
        public int Capacity { get; set; }

        [Column("base_rate")]
        public decimal BaseRate { get; set; }
    }
}
