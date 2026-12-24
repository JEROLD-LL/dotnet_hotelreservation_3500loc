using System;
using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;

namespace HotelReservation.Domain
{
    [Table("SeasonalRate")]
    public class SeasonalRate
    {
        [Key]
        [Column("seasonal_rate_id")]
        [DatabaseGenerated(DatabaseGeneratedOption.Identity)]
        public long SeasonalRateId { get; set; }

        [Column("room_type_id")]
        public long RoomTypeId { get; set; }

        [ForeignKey("RoomTypeId")]
        public virtual RoomType RoomType { get; set; }

        [Column("start_date", TypeName = "date")]
        public DateTime StartDate { get; set; }

        [Column("end_date", TypeName = "date")]
        public DateTime EndDate { get; set; }

        [Column("rate_multiplier")]
        public decimal RateMultiplier { get; set; }

        public bool Covers(DateTime night)
        {
            DateTime d = night.Date;
            return this.StartDate.Date <= d && d <= this.EndDate.Date;
        }

        public bool OverlapsWindow(DateTime otherStart, DateTime otherEnd)
        {
            return this.StartDate.Date <= otherEnd.Date && otherStart.Date <= this.EndDate.Date;
        }
    }
}
