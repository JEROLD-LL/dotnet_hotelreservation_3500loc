using System;
using System.Data.SqlClient;
using System.IO;
using HotelReservation.Data;

namespace HotelReservation.Tests
{
    public static class TestHarness
    {
        public static string ConnectionString()
        {
            return ConnectionSettings.Resolve();
        }

        public static string SqlFolder()
        {
            string dir = TestContextDir();
            int i;
            for (i = 0; i < 8; i++)
            {
                string candidate = Path.Combine(dir, "HotelReservation", "Sql");
                if (File.Exists(Path.Combine(candidate, "schema.sql")))
                {
                    return candidate;
                }
                string sibling = Path.Combine(dir, "Sql");
                if (File.Exists(Path.Combine(sibling, "schema.sql")))
                {
                    return sibling;
                }
                DirectoryInfo parent = Directory.GetParent(dir);
                if (parent == null)
                {
                    break;
                }
                dir = parent.FullName;
            }
            throw new DirectoryNotFoundException("Could not locate HotelReservation/Sql");
        }

        public static void EnsureSchema()
        {
            string cs = ConnectionString();
            SchemaBootstrap.EnsureDatabase(cs);
            SchemaBootstrap.ExecuteFile(cs, Path.Combine(SqlFolder(), "schema.sql"));
            SchemaBootstrap.ExecuteFile(cs, Path.Combine(SqlFolder(), "seed.sql"));
        }

        public static void ClearOperationalData()
        {
            using (SqlConnection conn = new SqlConnection(ConnectionString()))
            {
                conn.Open();
                using (SqlCommand cmd = conn.CreateCommand())
                {
                    cmd.CommandText =
                        "DELETE FROM dbo.Payment; " +
                        "DELETE FROM dbo.InvoiceLineItem; " +
                        "DELETE FROM dbo.Invoice; " +
                        "DELETE FROM dbo.Reservation;";
                    cmd.ExecuteNonQuery();
                }
            }
        }

        private static string TestContextDir()
        {
            return AppDomain.CurrentDomain.BaseDirectory;
        }
    }
}
