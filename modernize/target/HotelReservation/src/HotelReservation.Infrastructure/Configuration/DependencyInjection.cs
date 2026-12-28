using HotelReservation.Infrastructure.Services.Identity;
using HotelReservation.Infrastructure.Persistence.Contexts;
using Microsoft.EntityFrameworkCore;
using HotelReservation.Application.Pricing;
using HotelReservation.Infrastructure.Repositories.Read;
using HotelReservation.Application.Reservations;
using HotelReservation.Application.MasterData;
using HotelReservation.Infrastructure.Repositories;
using HotelReservation.Application.Identity;
using HotelReservation.Application.Billing;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Billing.Pdf;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Infrastructure.Repositories.Write;
using HotelReservation.Infrastructure.Services;
using HotelReservation.Infrastructure.Services.Audit;
using Microsoft.Extensions.DependencyInjection;

namespace HotelReservation.Infrastructure.Configuration;

/// <summary>
/// Registers Infrastructure implementations of application ports.
/// </summary>
public static class DependencyInjection
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Adds the Infrastructure services to the dependency injection container.
    /// </summary>
    public static IServiceCollection AddInfrastructure(this IServiceCollection services)
    {
        ArgumentNullException.ThrowIfNull(services);

        services.AddScoped<IDatabaseModelMappingService, DatabaseModelMappingService>();
        services.AddHttpContextAccessor();
        services.AddScoped<ICurrentUserService, CurrentUserService>();
        // Legacy: AuthService.HashPassword (static SHA-256 helper). Stateless, so a singleton is sufficient.
        services.AddSingleton<IPasswordHasher, Sha256PasswordHasher>();
        services.AddHotelPersistenceServices();
        services.AddHotelReadServices();

        return services;
    }

    /// <summary>
    /// Registers the write-side repositories and Infrastructure services that the legacy
    /// <c>HotelApp</c> constructor created with <c>new</c>.
    /// Registrations are scoped so one request shares the same instances (same <c>HotelDbContext</c>,
    /// same audit log, same business date service), matching the single legacy <c>HotelApp</c> object graph.
    /// The <c>HotelDbContext</c> itself is supplied by the container (legacy <c>db</c> parameter) and is disposed by it.
    /// </summary>
    public static IServiceCollection AddHotelPersistenceServices(this IServiceCollection services)
    {
        ArgumentNullException.ThrowIfNull(services);

        // Legacy: new RoomTypeRepository(db), new RoomRepository(db), ... (one per legacy repository)
        services.AddScoped<RoomTypeRepository>();
        services.AddScoped<RoomRepository>();
        services.AddScoped<RatePlanRepository>();
        services.AddScoped<SeasonalRateRepository>();
        services.AddScoped<GuestRepository>();
        services.AddScoped<UserRepository>();
        services.AddScoped<ReservationRepository>();
        services.AddScoped<InvoiceRepository>();
        // Legacy: new InvoiceLineItemRepository(db) is served by the Dapper read port IInvoiceLineItemReadRepository (registered in AddHotelReadServices).
        services.AddScoped<PaymentRepository>();

        // Write-side ports used by ReservationService (CreateReservation): EF Core repositories and unit of work.
        // Scoped so that they share the same HotelDbContext, and therefore the same ambient transaction.
        services.AddScoped<IRoomTypeRepository, RoomTypeRepository>();
        services.AddScoped<IGuestRepository, GuestRepository>();
        services.AddScoped<IUserRepository, UserRepository>();
        services.AddScoped<IRatePlanRepository, RatePlanRepository>();
        services.AddScoped<ISeasonalRateRepository, SeasonalRateRepository>();
        services.AddScoped<IRoomRepository, RoomRepository>();
        services.AddScoped<IReservationWriteRepository, ReservationRepository>();
        services.AddScoped<IUnitOfWork, UnitOfWork>();

        // Write-side ports used by BillingService (RecordPayment): EF Core repositories sharing the same HotelDbContext
        // and therefore the same ambient transaction started by IUnitOfWork.
        services.AddScoped<IInvoiceWriteRepository, InvoiceRepository>();
        services.AddScoped<IPaymentWriteRepository, PaymentRepository>();

        // Legacy: new OperationAuditLog(), new InvoicePdfGenerator() (BusinessDateService is not migrated yet, so it is not registered)
        services.AddScoped<IAuditLog, AuditLogService>();
        services.AddScoped<IInvoicePdfGenerator, HotelReservation.Infrastructure.Services.Documents.InvoicePdfGenerator>();

        // Legacy: Views/Invoices/Print.cshtml and Views/Home/Error.cshtml rendering (FrontDeskController.PrintInvoice view).
        services.AddScoped<IInvoiceFolioRenderer, HotelReservation.Infrastructure.Services.Documents.InvoiceFolioHtmlRenderer>();

        return services;
    }

    /// <summary>
    /// Registers <see cref="HotelDbContext"/> (EF Core 9.0.5, SQL Server). Replaces the legacy parameterless
    /// <c>HotelApp()</c> constructor's <c>new HotelDbContext()</c>: the connection string is resolved by the
    /// composition root (HOTEL_DB first, then configured connection) and the context is created by the container.
    /// </summary>
    /// <param name="services">The service collection.</param>
    /// <param name="connectionString">Resolved SQL Server connection string.</param>
    public static IServiceCollection AddHotelDbContext(this IServiceCollection services, string connectionString)
    {
        ArgumentNullException.ThrowIfNull(services);
        ArgumentException.ThrowIfNullOrWhiteSpace(connectionString);

        services.AddDbContext<HotelDbContext>(options => options.UseSqlServer(connectionString));

        return services;
    }

    /// <summary>
    /// Registers the Dapper read repositories and the SQL Server connection factory used by the read side
    /// (legacy <c>RatePlanRepository</c> lookups via <c>Include("RoomType")</c>).
    /// <see cref="DatabaseOptions"/> is bound from the "ConnectionStrings" section (Options Pattern);
    /// the HOTEL_DB environment variable takes precedence over DefaultConnection inside <see cref="ConnectionFactory"/>.
    /// </summary>
    public static IServiceCollection AddHotelReadServices(this IServiceCollection services)
    {
        ArgumentNullException.ThrowIfNull(services);

        services.AddOptions<DatabaseOptions>().BindConfiguration(DatabaseOptions.SectionName);
        services.AddSingleton<IConnectionFactory, ConnectionFactory>();

        // Legacy: new RatePlanRepository(db) (FindByRoomTypeId read path, Dapper)
        services.AddScoped<IPricingReadRepository, PricingReadRepository>();

        // Legacy: new ReservationRepository(db) (FindById read path, Dapper)
        services.AddScoped<IReservationReadRepository, ReservationReadRepository>();

        // Legacy: new PaymentRepository(db) (FindByInvoiceIdAndPaymentStatus read path, Dapper)
        services.AddScoped<IPaymentReadRepository, PaymentReadRepository>();

        // Legacy: new InvoiceLineItemRepository(db) (FindByInvoiceId read path, Dapper)
        services.AddScoped<IInvoiceLineItemReadRepository, InvoiceLineItemReadRepository>();

        // Legacy: new InvoiceRepository(db) (FindByReservationId read path, Dapper)
        services.AddScoped<IInvoiceReadRepository, InvoiceReadRepository>();

        // Legacy: App.Users.FindAll() (UserRepository.FindAll read path, Dapper)
        services.AddScoped<IUserReadRepository, UserReadRepository>();

        return services;
    }

    // NEW METHODS GO HERE
}
