using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;

namespace HotelReservation.Domain
{
    [Table("Room")]
    public class Room
    {
        [Key]
        [Column("room_id")]
        [DatabaseGenerated(DatabaseGeneratedOption.Identity)]
        public long RoomId { get; set; }

        [Column("room_type_id")]
        public long RoomTypeId { get; set; }

        [ForeignKey("RoomTypeId")]
        public virtual RoomType RoomType { get; set; }

        [Column("room_number")]
        [Required]
        [MaxLength(20)]
        public string RoomNumber { get; set; }

        [Column("floor")]
        public int Floor { get; set; }

        [Column("room_status")]
        [Required]
        [MaxLength(32)]
        public string RoomStatusCode { get; set; }

        [NotMapped]
        public RoomStatus RoomStatus
        {
            get { return StatusCodec.ParseRoom(this.RoomStatusCode); }
            set { this.RoomStatusCode = StatusCodec.Code(value); }
        }
    }
}
