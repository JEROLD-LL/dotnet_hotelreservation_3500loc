using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;

namespace HotelReservation.Domain
{
    [Table("Guest")]
    public class Guest
    {
        [Key]
        [Column("guest_id")]
        [DatabaseGenerated(DatabaseGeneratedOption.Identity)]
        public long GuestId { get; set; }

        [Column("first_name")]
        [Required]
        [MaxLength(80)]
        public string FirstName { get; set; }

        [Column("last_name")]
        [Required]
        [MaxLength(80)]
        public string LastName { get; set; }

        [NotMapped]
        public string FullName
        {
            get { return this.FirstName + " " + this.LastName; }
        }

        [Column("email")]
        [Required]
        [MaxLength(160)]
        public string Email { get; set; }

        [Column("phone")]
        [Required]
        [MaxLength(40)]
        public string Phone { get; set; }

        [Column("address")]
        [Required]
        [MaxLength(250)]
        public string Address { get; set; }
    }
}
