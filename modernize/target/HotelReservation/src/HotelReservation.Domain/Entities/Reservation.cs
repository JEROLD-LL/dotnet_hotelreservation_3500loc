using HotelReservation.Domain.Enums;
// NEW IMPORTS WILL BE ADDED HERE
using System;

namespace HotelReservation.Domain.Entities
{
    /// <summary>
    /// Reservation entity (legacy table "Reservation"). Migrated members: <see cref="BookingStatus"/>, <see cref="Overlaps"/>, <see cref="IsActiveForOverlap"/>.
    /// Persistence mapping lives in Infrastructure (ReservationConfiguration), not in the Domain layer.
    /// </summary>
    public class Reservation
    {
        /// <summary>
        /// Persisted booking status code (legacy column "booking_status", max length 32).
        /// </summary>
        public string BookingStatusCode { get; set; } = string.Empty;

        /// <summary>
        /// Booking status parsed from <see cref="BookingStatusCode"/> through the migrated StatusCodec.
        /// Migrated from the legacy getter. The legacy setter (StatusCodec.Code) is not migrated yet.
        /// </summary>
        public BookingStatus BookingStatus => StatusCodec.ParseBooking(this.BookingStatusCode);

        /// <summary>
        /// Primary key (legacy column "reservation_id").
        /// </summary>
        public long ReservationId { get; set; }

        /// <summary>
        /// Navigation to the guest (legacy virtual property <c>Guest</c>, loaded by <c>Include("Guest")</c>).
        /// </summary>
        public Guest Guest { get; set; } = new();

        /// <summary>
        /// Navigation to the room (legacy virtual property <c>Room</c>, loaded by <c>Include("Room")</c>).
        /// </summary>
        public Room Room { get; set; } = new();

        /// <summary>
        /// Navigation to the rate plan (legacy virtual property <c>RatePlan</c>, loaded by <c>Include("RatePlan")</c>).
        /// </summary>
        public RatePlan RatePlan { get; set; } = new();

        /// <summary>
        /// Nightly rate applied to the reservation (legacy column "nightly_rate").
        /// </summary>
        public decimal NightlyRate { get; set; }

        /// <summary>
        /// Total amount of the reservation (legacy column "total_amount").
        /// </summary>
        public decimal TotalAmount { get; set; }

        /// <summary>
        /// Row version used for optimistic concurrency (legacy column "version").
        /// </summary>
        public int Version { get; set; }

        // NEW ATTRIBUTES GO HERE

        /// <summary>
        /// Check-in date (legacy column "check_in_date", type date).
        /// </summary>
        public DateTime CheckInDate { get; set; }

        /// <summary>
        /// Check-out date (legacy column "check_out_date", type date).
        /// </summary>
        public DateTime CheckOutDate { get; set; }

        /// <summary>
        /// Returns whether the reservation holds a room for overlap checks
        /// (PENDING, CONFIRMED or CHECKED_IN).
        /// Migrated from legacy Reservation.IsActiveForOverlap().
        /// </summary>
        /// <returns>True when the booking status is PENDING, CONFIRMED or CHECKED_IN; otherwise false.</returns>
        public bool IsActiveForOverlap()
        {
            return this.BookingStatus == BookingStatus.PENDING
                || this.BookingStatus == BookingStatus.CONFIRMED
                || this.BookingStatus == BookingStatus.CHECKED_IN;
        }

        // NEW METHODS GO HERE

        /// <summary>
        /// Returns whether this reservation's stay overlaps the requested stay window.
        /// A check-out on the same day as the requested check-in (or a check-in on the same
        /// day as the requested check-out) is not a conflict.
        /// Migrated from legacy Reservation.Overlaps(DateTime requestedIn, DateTime requestedOut).
        /// </summary>
        /// <param name="requestedIn">Requested check-in date.</param>
        /// <param name="requestedOut">Requested check-out date.</param>
        /// <returns>True when the stays overlap; otherwise false.</returns>
        public bool Overlaps(DateTime requestedIn, DateTime requestedOut)
        {
            return this.CheckInDate.Date < requestedOut.Date && this.CheckOutDate.Date > requestedIn.Date;
        }
    }
}
