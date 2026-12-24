using System;
using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;

namespace HotelReservation.Domain
{
    [Table("Reservation")]
    public class Reservation
    {
        [Key]
        [Column("reservation_id")]
        [DatabaseGenerated(DatabaseGeneratedOption.Identity)]
        public long ReservationId { get; set; }

        [Column("guest_id")]
        public long GuestId { get; set; }

        [ForeignKey("GuestId")]
        public virtual Guest Guest { get; set; }

        [Column("room_id")]
        public long RoomId { get; set; }

        [ForeignKey("RoomId")]
        public virtual Room Room { get; set; }

        [Column("rate_plan_id")]
        public long RatePlanId { get; set; }

        [ForeignKey("RatePlanId")]
        public virtual RatePlan RatePlan { get; set; }

        [Column("check_in_date", TypeName = "date")]
        public DateTime CheckInDate { get; set; }

        [Column("check_out_date", TypeName = "date")]
        public DateTime CheckOutDate { get; set; }

        [Column("booking_status")]
        [Required]
        [MaxLength(32)]
        public string BookingStatusCode { get; set; }

        [NotMapped]
        public BookingStatus BookingStatus
        {
            get { return StatusCodec.ParseBooking(this.BookingStatusCode); }
            set { this.BookingStatusCode = StatusCodec.Code(value); }
        }

        [Column("nightly_rate")]
        public decimal NightlyRate { get; set; }

        [Column("total_amount")]
        public decimal TotalAmount { get; set; }

        [Column("version")]
        [ConcurrencyCheck]
        public int Version { get; set; }

        public bool Overlaps(DateTime requestedIn, DateTime requestedOut)
        {
            return this.CheckInDate.Date < requestedOut.Date && this.CheckOutDate.Date > requestedIn.Date;
        }

        public bool IsActiveForOverlap()
        {
            return this.BookingStatus == BookingStatus.PENDING
                || this.BookingStatus == BookingStatus.CONFIRMED
                || this.BookingStatus == BookingStatus.CHECKED_IN;
        }
    }
}
