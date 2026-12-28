using HotelReservation.Application.Identity;
using HotelReservation.API.Options;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Infrastructure.Services.Time;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Availability;
using HotelReservation.Application.Billing;
using HotelReservation.Application.FrontDesk;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Pricing;
using HotelReservation.Application.Reservations;
using HotelReservation.API.Configuration;
using HotelReservation.Infrastructure.Configuration;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace HotelReservation.API.Extensions;

/// <summary>
/// Composition root for the API layer: registers Application use cases, Infrastructure, authentication and Swagger.
/// </summary>
public static class ServiceCollectionExtensions
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Registers controllers, Application use cases, Infrastructure services, JWT authentication and Swagger.
    /// </summary>
    public static IServiceCollection AddApiServices(this IServiceCollection services, IConfiguration configuration)
    {
        ArgumentNullException.ThrowIfNull(services);
        ArgumentNullException.ThrowIfNull(configuration);

        services.AddControllersWithViews();
        services.AddHotelDatabase(configuration);
        services.AddInfrastructure();
        services.AddHotelApplicationServices();
        // Business date source used by BillingService.GenerateInvoice (legacy BusinessDateService).
        // The business time zone is read from the BusinessTimeZone:Id setting; BusinessDateService falls back to its default when it is empty.
        services.AddScoped<IBusinessDateService>(_ => new BusinessDateService(configuration["BusinessTimeZone:Id"]));
        services.AddScoped<ISessionContextService, SessionContextService>();
        services.AddScoped<IAuthService, AuthService>();
        services.AddJwtAuthentication();
        services.AddSwaggerDocumentation(configuration);

        return services;
    }

    /// <summary>
    /// Registers the application use cases that the legacy <c>HotelApp</c> constructor wired manually with <c>new</c>
    /// (<c>MasterData</c>, <c>Availability</c>, <c>Pricing</c>, <c>ReservationsSvc</c>, <c>Billing</c>, <c>CheckIn</c>, <c>Workflow</c>).
    /// Dependencies are resolved by the container instead of being constructed inline.
    /// Lifetimes are scoped so one request shares the same use-case instances, matching the single legacy <c>HotelApp</c> object graph.
    /// Internal backend wiring only: no HTTP endpoint is exposed for these registrations.
    /// </summary>
    public static IServiceCollection AddHotelApplicationServices(this IServiceCollection services)
    {
        ArgumentNullException.ThrowIfNull(services);

        // Legacy: new MasterDataService(roomTypes, rooms, ratePlans, seasonal, guests)
        services.AddScoped<IMasterDataService, MasterDataService>();
        // Legacy: new AvailabilityService(rooms, reservations, audit)
        services.AddScoped<IAvailabilityService, AvailabilityService>();
        // Legacy: new PricingEngine(roomTypes, ratePlans, seasonal, audit)
        services.AddScoped<IPricingEngine, PricingEngine>();
        // Legacy: new ReservationService(db, guests, rooms, ratePlans, reservations, Pricing, audit)
        services.AddScoped<IReservationService, ReservationService>();
        // Legacy: new BillingService(db, reservations, invoices, payments, Pricing, BusinessDate, audit)
        services.AddScoped<IBillingService, BillingService>();
        // Legacy: new CheckInService(db, reservations, rooms, Billing, BusinessDate, audit)
        services.AddScoped<ICheckInService, CheckInService>();
        // Legacy: new FrontDeskWorkflowFacade(Availability, Pricing, ReservationsSvc, CheckIn, Billing, invoices)
        services.AddScoped<FrontDeskWorkflowFacade>();
        // Legacy: HomeController.Index role branching and front-desk list loading (App.MasterData, App.Reservations).
        // Internal backend service only; it is exposed through the HomeController GET / endpoint.
        services.AddScoped<IHomeDashboardService, HomeDashboardService>();
        // Legacy: new UserAdminController's App.Users save logic (UserAdminController.Save).
        // Internal backend service only: no HTTP endpoint is exposed for it.
        services.AddScoped<IUserAdminService, UserAdminService>();

        return services;
    }

    /// <summary>
    /// Binds the <c>ConnectionStrings</c> section and registers <c>HotelDbContext</c>. Replaces the legacy parameterless
    /// <c>HotelApp()</c> constructor's <c>new HotelDbContext()</c>: the connection is resolved through
    /// <see cref="ConnectionStringOptions.Resolve"/> (HOTEL_DB first, then DefaultConnection) and the context is created by the container.
    /// </summary>
    private static IServiceCollection AddHotelDatabase(this IServiceCollection services, IConfiguration configuration)
    {
        IConfigurationSection connectionSection = configuration.GetSection(ConnectionStringOptions.SectionName);
        services.Configure<ConnectionStringOptions>(connectionSection);

        ConnectionStringOptions connectionOptions = connectionSection.Get<ConnectionStringOptions>() ?? new ConnectionStringOptions();
        return services.AddHotelDbContext(connectionOptions.Resolve());
    }

    // NEW METHODS GO HERE
}
