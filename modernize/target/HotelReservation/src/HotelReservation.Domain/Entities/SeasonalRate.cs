// NEW IMPORTS WILL BE ADDED HERE
using System;

namespace HotelReservation.Domain.Entities
{
    /// <summary>
    /// Seasonal rate entity (maps to the SeasonalRate table) describing a date range
    /// in which a seasonal multiplier applies.
    /// </summary>
    public class SeasonalRate
    {
        /// <summary>
        /// Primary key (legacy column "seasonal_rate_id"). Zero for a new, unsaved seasonal rate.
        /// </summary>
        public long SeasonalRateId { get; set; }

        /// <summary>
        /// Foreign key to the room type (legacy column "room_type_id").
        /// </summary>
        public long RoomTypeId { get; set; }

        /// <summary>
        /// Navigation to the room type (legacy virtual property <c>RoomType</c>).
        /// Nullable so that a new seasonal rate that only carries <see cref="RoomTypeId"/> does not
        /// cascade an unintended room type insert, matching the legacy null navigation.
        /// </summary>
        public RoomType? RoomType { get; set; }

        /// <summary>
        /// Nightly multiplier applied during the seasonal window (legacy column "rate_multiplier").
        /// </summary>
        public decimal RateMultiplier { get; set; }

        // NEW ATTRIBUTES GO HERE

        /// <summary>First date (inclusive) of the seasonal range.</summary>
        public DateTime StartDate { get; set; }

        /// <summary>Last date (inclusive) of the seasonal range.</summary>
        public DateTime EndDate { get; set; }

        /// <summary>
        /// Returns true when the given night falls within the seasonal range.
        /// Only the date portion is compared; both bounds are inclusive.
        /// </summary>
        /// <param name="night">The night to check.</param>
        /// <returns>True if StartDate.Date &lt;= night.Date &lt;= EndDate.Date.</returns>
        public bool Covers(DateTime night)
        {
            DateTime d = night.Date;
            return this.StartDate.Date <= d && d <= this.EndDate.Date;
        }

        /// <summary>
        /// Returns true when the seasonal range overlaps the window [otherStart, otherEnd].
        /// Both bounds are inclusive and compared on the date portion only.
        /// Migrated from legacy SeasonalRate.OverlapsWindow(DateTime otherStart, DateTime otherEnd).
        /// </summary>
        /// <param name="otherStart">Start of the window to test.</param>
        /// <param name="otherEnd">End of the window to test.</param>
        /// <returns>True if StartDate.Date &lt;= otherEnd.Date &amp;&amp; otherStart.Date &lt;= EndDate.Date.</returns>
        public bool OverlapsWindow(DateTime otherStart, DateTime otherEnd)
        {
            return this.StartDate.Date <= otherEnd.Date && otherStart.Date <= this.EndDate.Date;
        }

        // NEW METHODS GO HERE
    }
}
