using HotelReservation.Application.Billing;
using HotelReservation.Application.Billing.Pdf;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.Identity;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Pricing;
using HotelReservation.Application.Reservations;
using HotelReservation.Infrastructure.Configuration;
using HotelReservation.Infrastructure.Persistence.Contexts;
using HotelReservation.Infrastructure.Repositories;
using HotelReservation.Infrastructure.Repositories.Read;
using HotelReservation.Infrastructure.Repositories.Write;
using HotelReservation.Infrastructure.Services.Audit;
using HotelReservation.Infrastructure.Services.Documents;
using HotelReservation.Infrastructure.Services.Identity;
using Microsoft.Extensions.DependencyInjection;
using Xunit;

namespace HotelReservation.Infrastructure.Tests.Configuration;

[Collection("HOTEL_DB environment variable")]
public sealed class HotelServiceRegistrationTests
{
    [Theory]
    [InlineData(typeof(IRoomTypeRepository), typeof(RoomTypeRepository))]
    [InlineData(typeof(IGuestRepository), typeof(GuestRepository))]
    [InlineData(typeof(IUserRepository), typeof(UserRepository))]
    [InlineData(typeof(IRatePlanRepository), typeof(RatePlanRepository))]
    [InlineData(typeof(ISeasonalRateRepository), typeof(SeasonalRateRepository))]
    [InlineData(typeof(IRoomRepository), typeof(RoomRepository))]
    [InlineData(typeof(IReservationWriteRepository), typeof(ReservationRepository))]
    [InlineData(typeof(IUnitOfWork), typeof(UnitOfWork))]
    [InlineData(typeof(IInvoiceWriteRepository), typeof(InvoiceRepository))]
    [InlineData(typeof(IPaymentWriteRepository), typeof(PaymentRepository))]
    [InlineData(typeof(IAuditLog), typeof(AuditLogService))]
    [InlineData(typeof(IInvoicePdfGenerator), typeof(InvoicePdfGenerator))]
    [InlineData(typeof(IInvoiceFolioRenderer), typeof(InvoiceFolioHtmlRenderer))]
    public void AddHotelPersistenceServices_RegistersPortAsScoped(Type port, Type implementation)
    {
        var services = new ServiceCollection();

        var returned = services.AddHotelPersistenceServices();

        Assert.Same(services, returned);
        var descriptor = Assert.Single(services, d => d.ServiceType == port);
        Assert.Equal(implementation, descriptor.ImplementationType);
        Assert.Equal(ServiceLifetime.Scoped, descriptor.Lifetime);
    }

    [Theory]
    [InlineData(typeof(IPricingReadRepository), typeof(PricingReadRepository))]
    [InlineData(typeof(IReservationReadRepository), typeof(ReservationReadRepository))]
    [InlineData(typeof(IPaymentReadRepository), typeof(PaymentReadRepository))]
    [InlineData(typeof(IInvoiceLineItemReadRepository), typeof(InvoiceLineItemReadRepository))]
    [InlineData(typeof(IInvoiceReadRepository), typeof(InvoiceReadRepository))]
    public void AddHotelReadServices_RegistersDapperReadPortAsScoped(Type port, Type implementation)
    {
        var services = new ServiceCollection();

        services.AddHotelReadServices();

        var descriptor = Assert.Single(services, d => d.ServiceType == port);
        Assert.Equal(implementation, descriptor.ImplementationType);
        Assert.Equal(ServiceLifetime.Scoped, descriptor.Lifetime);
    }

    [Fact]
    public void AddHotelReadServices_RegistersConnectionFactoryAsSingleton()
    {
        var services = new ServiceCollection();

        services.AddHotelReadServices();

        var descriptor = Assert.Single(services, d => d.ServiceType == typeof(IConnectionFactory));
        Assert.Equal(ServiceLifetime.Singleton, descriptor.Lifetime);
    }

    [Fact]
    public void AddInfrastructure_RegistersPasswordHasherAsSingleton()
    {
        var services = new ServiceCollection();

        services.AddInfrastructure();

        var descriptor = Assert.Single(services, d => d.ServiceType == typeof(IPasswordHasher));
        Assert.Equal(typeof(Sha256PasswordHasher), descriptor.ImplementationType);
        Assert.Equal(ServiceLifetime.Singleton, descriptor.Lifetime);
    }

    [Fact]
    public void AddHotelPersistenceServices_NullServices_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => DependencyInjection.AddHotelPersistenceServices(null!));
        Assert.Throws<ArgumentNullException>(() => DependencyInjection.AddHotelReadServices(null!));
        Assert.Throws<ArgumentNullException>(() => DependencyInjection.AddHotelDbContext(null!, "x"));
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    public void AddHotelDbContext_BlankConnectionString_Throws(string? connectionString)
    {
        Assert.ThrowsAny<ArgumentException>(() => new ServiceCollection().AddHotelDbContext(connectionString!));
    }

    [Fact]
    public void AddHotelDbContext_ValidConnectionString_RegistersDbContext()
    {
        var services = new ServiceCollection();

        services.AddHotelDbContext("Server=unit-test;Database=x;");

        Assert.Contains(services, d => d.ServiceType == typeof(HotelDbContext));
    }
}
