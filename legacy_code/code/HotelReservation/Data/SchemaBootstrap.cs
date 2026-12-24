using System;
using System.Data.SqlClient;
using System.IO;
using System.Text;
using System.Threading;

namespace HotelReservation.Data
{
    public static class SchemaBootstrap
    {
        public static void EnsureCreatedAndSeeded()
        {
            string cs = ConnectionSettings.Resolve();
            EnsureDatabase(cs);
            string sqlRoot = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Sql");
            ExecuteFile(cs, Path.Combine(sqlRoot, "schema.sql"));
            ExecuteFile(cs, Path.Combine(sqlRoot, "seed.sql"));
        }

        public static void EnsureDatabase(string connectionString)
        {
            SqlException last = null;
            int attempt;
            for (attempt = 0; attempt < 20; attempt++)
            {
                try
                {
                    TryEnsureDatabase(connectionString);
                    return;
                }
                catch (SqlException ex)
                {
                    last = ex;
                    Thread.Sleep(2000);
                }
            }
            if (last != null)
            {
                throw last;
            }
        }

        private static void TryEnsureDatabase(string connectionString)
        {
            SqlConnectionStringBuilder builder = new SqlConnectionStringBuilder(connectionString);
            string catalog = builder.InitialCatalog;
            builder.InitialCatalog = "master";
            using (SqlConnection conn = new SqlConnection(builder.ConnectionString))
            {
                conn.Open();
                using (SqlCommand cmd = conn.CreateCommand())
                {
                    cmd.CommandText =
                        "IF DB_ID(@name) IS NULL CREATE DATABASE [" + catalog.Replace("]", "]]") + "]";
                    cmd.Parameters.AddWithValue("@name", catalog);
                    cmd.ExecuteNonQuery();
                }
            }
        }

        public static void ExecuteFile(string connectionString, string path)
        {
            if (!File.Exists(path))
            {
                throw new FileNotFoundException("SQL file missing: " + path);
            }
            string sql = File.ReadAllText(path, Encoding.UTF8);
            using (SqlConnection conn = new SqlConnection(connectionString))
            {
                conn.Open();
                using (SqlCommand cmd = conn.CreateCommand())
                {
                    cmd.CommandTimeout = 120;
                    cmd.CommandText = sql;
                    cmd.ExecuteNonQuery();
                }
            }
        }
    }
}
