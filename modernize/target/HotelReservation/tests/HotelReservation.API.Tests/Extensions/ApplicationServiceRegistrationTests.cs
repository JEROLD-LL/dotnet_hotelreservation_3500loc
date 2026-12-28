using HotelReservation.API.Extensions;
using HotelReservation.Application.Availability;
using HotelReservation.Application.Billing;
using HotelReservation.Application.FrontDesk;
using HotelReservation.Application.Identity;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Pricing;
using HotelReservation.Application.Reservations;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Xunit;

namespace HotelReservation.API.Tests.Extensions;

public sealed class ApplicationServiceRegistrationTests
{
    [Fact]
    public void AddHotelApplicationServices_NullServices_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => ServiceCollectionExtensions.AddHotelApplicationServices(null!));
    }

    [Theory]
    [InlineData(typeof(IMasterDataService), typeof(MasterDataService))]
    [InlineData(typeof(IAvailabilityService), typeof(AvailabilityService))]
    [InlineData(typeof(IPricingEngine), typeof(PricingEngine))]
    [InlineData(typeof(IReservationService), typeof(ReservationService))]
    [InlineData(typeof(IBillingService), typeof(BillingService))]
    [InlineData(typeof(ICheckInService), typeof(CheckInService))]
    [InlineData(typeof(IUserAdminService), typeof(UserAdminService))]
    public void AddHotelApplicationServices_RegistersUseCaseAsScoped(Type service, Type implementation)
    {
        var services = new ServiceCollection();

        var returned = services.AddHotelApplicationServices();

        Assert.Same(services, returned);
        var descriptor = Assert.Single(services, d => d.ServiceType == service);
        Assert.Equal(implementation, descriptor.ImplementationType);
        Assert.Equal(ServiceLifetime.Scoped, descriptor.Lifetime);
    }

    [Fact]
    public void AddHotelApplicationServices_RegistersFrontDeskWorkflowFacadeAsScoped()
    {
        var services = new ServiceCollection();

        services.AddHotelApplicationServices();

        var descriptor = Assert.Single(services, d => d.ServiceType == typeof(FrontDeskWorkflowFacade));
        Assert.Equal(ServiceLifetime.Scoped, descriptor.Lifetime);
    }

    [Fact]
    public void AddHotelApplicationServices_CheckInService_IsRegisteredExactlyOnce()
    {
        var services = new ServiceCollection();

        services.AddHotelApplicationServices();

        Assert.Single(services, d => d.ServiceType == typeof(ICheckInService));
    }

    [Fact]
    public void AddApiServices_FullCompositionRoot_ResolvesCheckInServiceAsScopedInstance()
    {
        var config = new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["ConnectionStrings:DefaultConnection"] = "Server=unit-test;Database=HotelReservation;Trusted_Connection=True;",
            })
            .Build();
        var services = new ServiceCollection();
        services.AddLogging();
        services.AddSingleton<IConfiguration>(config);
        services.AddApiServices(config);
        using var provider = services.BuildServiceProvider();
        using var scope = provider.CreateScope();

        var first = scope.ServiceProvider.GetRequiredService<ICheckInService>();
        var second = scope.ServiceProvider.GetRequiredService<ICheckInService>();

        Assert.IsType<CheckInService>(first);
        Assert.Same(first, second);
    }

    [Fact]
    public void AddHotelApplicationServices_CheckInService_CannotBeResolvedWithoutInfrastructureRegistrations()
    {
        // The application registrations alone do not wire repositories, the unit of work or the audit log.
        var services = new ServiceCollection();
        services.AddHotelApplicationServices();
        using var provider = services.BuildServiceProvider();
        using var scope = provider.CreateScope();

        Assert.Throws<InvalidOperationException>(() => scope.ServiceProvider.GetRequiredService<ICheckInService>());
    }

    // ---- Known incomplete wiring (characterisation): FrontDeskWorkflowFacade still takes an IDisposable that is never registered.

    [Fact]
    public void AddHotelApplicationServices_FrontDeskWorkflowFacade_CannotBeResolvedBecauseConstructorTakesIDisposable()
    {
        var services = new ServiceCollection();
        services.AddHotelApplicationServices();
        using var provider = services.BuildServiceProvider();
        using var scope = provider.CreateScope();

        Assert.Throws<InvalidOperationException>(() => scope.ServiceProvider.GetRequiredService<FrontDeskWorkflowFacade>());
    }
}
