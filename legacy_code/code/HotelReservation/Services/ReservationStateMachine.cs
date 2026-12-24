using HotelReservation.Domain;
using HotelReservation.Exceptions;

namespace HotelReservation.Services
{
    public static class ReservationStateMachine
    {
        public static BookingStatus Confirm(BookingStatus current)
        {
            if (current != BookingStatus.PENDING)
            {
                throw new InvalidStateException("confirmReservation requires booking_status PENDING, found " + current);
            }
            return BookingStatus.CONFIRMED;
        }

        public static BookingStatus Cancel(BookingStatus current)
        {
            if (current != BookingStatus.PENDING && current != BookingStatus.CONFIRMED)
            {
                throw new InvalidStateException("cancelReservation requires PENDING or CONFIRMED, found " + current);
            }
            return BookingStatus.CANCELLED;
        }

        public static BookingStatus CheckIn(BookingStatus current)
        {
            if (current != BookingStatus.CONFIRMED)
            {
                throw new InvalidStateException("processCheckIn requires booking_status CONFIRMED, found " + current);
            }
            return BookingStatus.CHECKED_IN;
        }

        public static BookingStatus CheckOut(BookingStatus current)
        {
            if (current != BookingStatus.CHECKED_IN)
            {
                throw new InvalidStateException("processCheckOut requires booking_status CHECKED_IN, found " + current);
            }
            return BookingStatus.CHECKED_OUT;
        }

        public static bool IsActiveOverlapStatus(BookingStatus status)
        {
            return status == BookingStatus.PENDING
                || status == BookingStatus.CONFIRMED
                || status == BookingStatus.CHECKED_IN;
        }
    }
}
