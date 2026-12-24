using System;
using HotelReservation.Exceptions;

namespace HotelReservation.Services
{
    public static class CanonicalValidators
    {
        public static void RequirePositiveCapacity(int? capacity)
        {
            if (!capacity.HasValue || capacity.Value < 1)
            {
                throw new ValidationException("capacity must be at least 1");
            }
        }

        public static void RequireNonNegativeMoney(decimal? value, string field)
        {
            if (!value.HasValue || value.Value < 0m)
            {
                throw new ValidationException(field + " must be >= 0");
            }
        }

        public static void RequireDiscountPercent(decimal? discount)
        {
            if (!discount.HasValue || discount.Value < 0m || discount.Value > 100m)
            {
                throw new ValidationException("discount_percentage must be 0-100");
            }
        }

        public static void RequireStayDates(DateTime? checkInDate, DateTime? checkOutDate)
        {
            if (!checkInDate.HasValue || !checkOutDate.HasValue)
            {
                throw new ValidationException("check_in_date and check_out_date are required");
            }
            if (!(checkOutDate.Value.Date > checkInDate.Value.Date))
            {
                throw new ValidationException("check_out_date must be after check_in_date");
            }
        }

        public static void RequireEmail(string email)
        {
            if (string.IsNullOrEmpty(email) || email.Trim().Length == 0 || email.IndexOf('@') < 1)
            {
                throw new ValidationException("email is required");
            }
        }

        public static bool DatesOverlap(DateTime aStart, DateTime aEnd, DateTime bStart, DateTime bEnd)
        {
            return aStart.Date <= bEnd.Date && bStart.Date <= aEnd.Date;
        }

        public static bool ReservationOverlap(DateTime existingIn, DateTime existingOut, DateTime requestedIn, DateTime requestedOut)
        {
            return existingIn.Date < requestedOut.Date && existingOut.Date > requestedIn.Date;
        }

        public static void RequirePositiveAmount(decimal? amount)
        {
            if (!amount.HasValue || amount.Value <= 0m)
            {
                throw new ValidationException("amount must be greater than 0");
            }
        }

        public static string RequirePaymentMethod(string paymentMethod)
        {
            if (string.IsNullOrEmpty(paymentMethod) || paymentMethod.Trim().Length == 0)
            {
                return "CASH";
            }
            return paymentMethod.Trim();
        }

        public static int Nights(DateTime checkInDate, DateTime checkOutDate)
        {
            RequireStayDates(checkInDate, checkOutDate);
            return (int)(checkOutDate.Date - checkInDate.Date).TotalDays;
        }
    }
}
