using System;
using System.Configuration;

namespace HotelReservation.Data
{
    public static class ConnectionSettings
    {
        public const string EnvVar = "HOTEL_DB";

        public static string Resolve()
        {
            string env = Environment.GetEnvironmentVariable(EnvVar);
            if (!string.IsNullOrEmpty(env))
            {
                return env;
            }
            ConnectionStringSettings setting = ConfigurationManager.ConnectionStrings["HotelDbContext"];
            if (setting == null || string.IsNullOrEmpty(setting.ConnectionString))
            {
                throw new InvalidOperationException("HotelDbContext connection string is missing.");
            }
            return setting.ConnectionString;
        }
    }
}
