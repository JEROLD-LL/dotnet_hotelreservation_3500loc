using System;
using System.Configuration;

namespace HotelReservation.Services
{
    public class BusinessDateService
    {
        private readonly TimeZoneInfo zone;
        private DateTime? fixedUtc;

        public BusinessDateService()
            : this(ConfigurationManager.AppSettings["hotel.business-timezone"])
        {
        }

        public BusinessDateService(string windowsTimeZoneId)
        {
            string id = windowsTimeZoneId;
            if (string.IsNullOrEmpty(id))
            {
                id = "India Standard Time";
            }
            this.zone = TimeZoneInfo.FindSystemTimeZoneById(id);
        }

        public DateTime Today()
        {
            DateTime utc = this.fixedUtc.HasValue ? this.fixedUtc.Value : DateTime.UtcNow;
            return TimeZoneInfo.ConvertTimeFromUtc(DateTime.SpecifyKind(utc, DateTimeKind.Utc), this.zone).Date;
        }

        public void SetClock(DateTime utcInstant)
        {
            this.fixedUtc = DateTime.SpecifyKind(utcInstant, DateTimeKind.Utc);
        }

        public TimeZoneInfo GetZone()
        {
            return this.zone;
        }
    }
}
