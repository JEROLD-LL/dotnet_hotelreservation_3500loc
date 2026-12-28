using System;
using System.Collections.Generic;
using HotelReservation.Domain.Entities;
// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Domain.Services
{
    /// <summary>
    /// Pure domain policy for room stay overlap detection.
    /// Migrated from legacy <c>AvailabilityService.HasOverlap</c> (static). Contains no framework or persistence dependencies.
    /// </summary>
    public static class ReservationOverlapPolicy
    {
        // NEW CONSTANTS GO HERE

        /// <summary>
        /// Returns true when any reservation in <paramref name="existing"/> has a stay that overlaps the requested window.
        /// Overlap rule: existing check-in is before the requested check-out (date part) AND
        /// existing check-out is after the requested check-in (date part).
        /// A check-out on the same day as the requested check-in is therefore not a conflict.
        /// </summary>
        /// <param name="existing">Active reservations to test against the requested stay.</param>
        /// <param name="requestedIn">Requested check-in date.</param>
        /// <param name="requestedOut">Requested check-out date.</param>
        /// <returns>True when at least one reservation overlaps; otherwise false.</returns>
        public static bool HasOverlap(IList<Reservation> existing, DateTime requestedIn, DateTime requestedOut)
        {
            int i;
            for (i = 0; i < existing.Count; i++)
            {
                Reservation row = existing[i];
                if (row.CheckInDate < requestedOut.Date && row.CheckOutDate > requestedIn.Date)
                {
                    return true;
                }
            }
            return false;
        }

        // NEW METHODS GO HERE
    }
}
