using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Persistence.Configurations;
// NEW IMPORTS WILL BE ADDED HERE
using Microsoft.EntityFrameworkCore;

namespace HotelReservation.Infrastructure.Persistence.Contexts;

/// <summary>
/// EF Core 9 DbContext used for Create and Update operations (replaces the EF6 <c>HotelDbContext</c>).
/// The context is created by the dependency injection container. Its connection is supplied through
/// <see cref="DbContextOptions{TContext}"/> (see <c>DependencyInjection.AddHotelDbContext</c>) instead of
/// being resolved inside the context, which replaces the legacy parameterless constructor.
/// Lazy loading and proxies are not enabled in EF Core, which matches the legacy configuration
/// (LazyLoadingEnabled = false, ProxyCreationEnabled = false).
/// </summary>
public class HotelDbContext : DbContext
{
    /// <summary>
    /// Initializes the context with DI-provided options.
    /// </summary>
    /// <param name="options">Context options carrying the SQL Server connection.</param>
    public HotelDbContext(DbContextOptions<HotelDbContext> options)
        : base(options)
    {
    }

    /// <summary>Guest table (legacy <c>db.Guests</c>).</summary>
    public DbSet<Guest> Guests => Set<Guest>();

    /// <summary>Room table (legacy <c>db.Rooms</c>).</summary>
    public DbSet<Room> Rooms => Set<Room>();

    /// <summary>Rate plan table (legacy <c>db.RatePlans</c>).</summary>
    public DbSet<RatePlan> RatePlans => Set<RatePlan>();

    /// <summary>Reservation table (legacy <c>db.Reservations</c>).</summary>
    public DbSet<Reservation> Reservations => Set<Reservation>();

    /// <summary>Seasonal rate table (legacy <c>db.SeasonalRates</c>).</summary>
    public DbSet<SeasonalRate> SeasonalRates => Set<SeasonalRate>();

    /// <summary>User table (legacy <c>db.Users</c>).</summary>
    public DbSet<User> Users => Set<User>();

    /// <summary>Invoice table (legacy <c>db.Invoices</c>).</summary>
    public DbSet<Invoice> Invoices => Set<Invoice>();

    /// <summary>Payment table (legacy <c>db.Payments</c>).</summary>
    public DbSet<Payment> Payments => Set<Payment>();

    /// <summary>Invoice line item table (legacy <c>db.InvoiceLineItems</c>).</summary>
    public DbSet<InvoiceLineItem> InvoiceLineItems => Set<InvoiceLineItem>();

    // NEW ATTRIBUTES GO HERE

    /// <inheritdoc />
    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        base.OnModelCreating(modelBuilder);

        // Legacy: modelBuilder.Entity<User>().ToTable("User") (EF6 OnModelCreating)
        modelBuilder.ApplyConfiguration(new UserConfiguration());

        // Legacy: modelBuilder.Entity<SeasonalRate>() mapping ([Table("SeasonalRate")] and column attributes)
        modelBuilder.ApplyConfiguration(new SeasonalRateConfiguration());

        // Legacy: modelBuilder.Entity<Invoice>() ([Table("Invoice")] and column attributes)
        modelBuilder.ApplyConfiguration(new InvoiceConfiguration());

        // Legacy: modelBuilder.Entity<Payment>() ([Table("Payment")] and column attributes)
        modelBuilder.ApplyConfiguration(new PaymentConfiguration());

        // Legacy: modelBuilder.Entity<InvoiceLineItem>() ([Table("InvoiceLineItem")] and column attributes)
        modelBuilder.ApplyConfiguration(new InvoiceLineItemConfiguration());
    }

    // NEW METHODS GO HERE
}
