using System;

namespace HotelReservation.Domain
{
    public static class StatusCodec
    {
        public static BookingStatus ParseBooking(string value)
        {
            if (string.IsNullOrEmpty(value))
            {
                throw new ArgumentException("booking_status is required");
            }
            return (BookingStatus)Enum.Parse(typeof(BookingStatus), value);
        }

        public static RoomStatus ParseRoom(string value)
        {
            if (string.IsNullOrEmpty(value))
            {
                throw new ArgumentException("room_status is required");
            }
            return (RoomStatus)Enum.Parse(typeof(RoomStatus), value);
        }

        public static InvoiceStatus ParseInvoice(string value)
        {
            if (string.IsNullOrEmpty(value))
            {
                throw new ArgumentException("invoice_status is required");
            }
            return (InvoiceStatus)Enum.Parse(typeof(InvoiceStatus), value);
        }

        public static PaymentStatus ParsePayment(string value)
        {
            if (string.IsNullOrEmpty(value))
            {
                throw new ArgumentException("payment_status is required");
            }
            return (PaymentStatus)Enum.Parse(typeof(PaymentStatus), value);
        }

        public static UserRole ParseRole(string value)
        {
            if (string.IsNullOrEmpty(value))
            {
                throw new ArgumentException("user_role is required");
            }
            return (UserRole)Enum.Parse(typeof(UserRole), value);
        }

        public static string Code(BookingStatus status)
        {
            return status.ToString();
        }

        public static string Code(RoomStatus status)
        {
            return status.ToString();
        }

        public static string Code(InvoiceStatus status)
        {
            return status.ToString();
        }

        public static string Code(PaymentStatus status)
        {
            return status.ToString();
        }

        public static string Code(UserRole role)
        {
            return role.ToString();
        }
    }
}
