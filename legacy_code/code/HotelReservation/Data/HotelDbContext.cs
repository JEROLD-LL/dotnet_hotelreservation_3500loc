using System.Data.Entity;
using System.Data.Entity.ModelConfiguration.Conventions;
using HotelReservation.Domain;

namespace HotelReservation.Data
{
    public class HotelDbContext : DbContext
    {
        public HotelDbContext()
            : base(ConnectionSettings.Resolve())
        {
            this.Configuration.LazyLoadingEnabled = false;
            this.Configuration.ProxyCreationEnabled = false;
            Database.SetInitializer<HotelDbContext>(null);
        }

        public HotelDbContext(string nameOrConnectionString)
            : base(nameOrConnectionString)
        {
            this.Configuration.LazyLoadingEnabled = false;
            this.Configuration.ProxyCreationEnabled = false;
            Database.SetInitializer<HotelDbContext>(null);
        }

        public DbSet<RoomType> RoomTypes { get; set; }
        public DbSet<Room> Rooms { get; set; }
        public DbSet<RatePlan> RatePlans { get; set; }
        public DbSet<SeasonalRate> SeasonalRates { get; set; }
        public DbSet<Guest> Guests { get; set; }
        public DbSet<Reservation> Reservations { get; set; }
        public DbSet<Invoice> Invoices { get; set; }
        public DbSet<InvoiceLineItem> InvoiceLineItems { get; set; }
        public DbSet<Payment> Payments { get; set; }
        public DbSet<User> Users { get; set; }

        protected override void OnModelCreating(DbModelBuilder modelBuilder)
        {
            modelBuilder.Conventions.Remove<PluralizingTableNameConvention>();
            modelBuilder.Entity<User>().ToTable("User");
            modelBuilder.Entity<Reservation>()
                .Property(r => r.Version)
                .IsConcurrencyToken();
            modelBuilder.Entity<Invoice>()
                .HasMany(i => i.LineItems)
                .WithRequired(l => l.Invoice)
                .HasForeignKey(l => l.InvoiceId);
            modelBuilder.Entity<Invoice>()
                .HasMany(i => i.Payments)
                .WithRequired(p => p.Invoice)
                .HasForeignKey(p => p.InvoiceId);
            base.OnModelCreating(modelBuilder);
        }
    }
}
