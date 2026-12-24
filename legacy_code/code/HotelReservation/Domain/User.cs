using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;

namespace HotelReservation.Domain
{
    [Table("User")]
    public class User
    {
        [Key]
        [Column("user_id")]
        [DatabaseGenerated(DatabaseGeneratedOption.Identity)]
        public long UserId { get; set; }

        [Column("username")]
        [Required]
        [MaxLength(80)]
        public string Username { get; set; }

        [Column("password_hash")]
        [Required]
        [MaxLength(128)]
        public string PasswordHash { get; set; }

        [Column("display_name")]
        [Required]
        [MaxLength(120)]
        public string DisplayName { get; set; }

        [Column("user_role")]
        [Required]
        [MaxLength(32)]
        public string UserRoleCode { get; set; }

        [NotMapped]
        public UserRole UserRole
        {
            get { return StatusCodec.ParseRole(this.UserRoleCode); }
            set { this.UserRoleCode = StatusCodec.Code(value); }
        }

        [Column("active")]
        public bool Active { get; set; }

        public bool IsActive()
        {
            return this.Active;
        }
    }
}
