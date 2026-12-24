using System;
using System.Collections.Generic;
using HotelReservation.Domain;
using HotelReservation.Repositories;

namespace HotelReservation.Services
{
    public class AvailabilityService
    {
        private readonly RoomRepository roomRepository;
        private readonly ReservationRepository reservationRepository;
        private readonly OperationAuditLog auditLog;

        public AvailabilityService(RoomRepository roomRepository, ReservationRepository reservationRepository, OperationAuditLog auditLog)
        {
            this.roomRepository = roomRepository;
            this.reservationRepository = reservationRepository;
            this.auditLog = auditLog;
        }

        public List<Room> CheckAvailability(long roomTypeId, DateTime checkInDate, DateTime checkOutDate)
        {
            ValidateDates(checkInDate, checkOutDate);
            List<RoomStatus> allowed = new List<RoomStatus>();
            allowed.Add(RoomStatus.AVAILABLE);
            allowed.Add(RoomStatus.OCCUPIED);
            List<Room> candidates = this.roomRepository.FindByRoomTypeIdAndRoomStatusIn(roomTypeId, allowed);
            List<Room> result = new List<Room>();
            List<BookingStatus> active = ActiveStatuses();
            int i;
            for (i = 0; i < candidates.Count; i++)
            {
                Room room = candidates[i];
                List<Reservation> activeRows = this.reservationRepository.FindByRoomIdAndBookingStatusIn(room.RoomId, active);
                if (!HasOverlap(activeRows, checkInDate, checkOutDate))
                {
                    result.Add(room);
                }
            }
            this.auditLog.Availability(roomTypeId, checkInDate.ToString("yyyy-MM-dd"), checkOutDate.ToString("yyyy-MM-dd"), result.Count);
            return result;
        }

        public static void ValidateDates(DateTime checkInDate, DateTime checkOutDate)
        {
            CanonicalValidators.RequireStayDates(checkInDate, checkOutDate);
        }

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

        private static List<BookingStatus> ActiveStatuses()
        {
            List<BookingStatus> active = new List<BookingStatus>();
            active.Add(BookingStatus.PENDING);
            active.Add(BookingStatus.CONFIRMED);
            active.Add(BookingStatus.CHECKED_IN);
            return active;
        }
    }
}
