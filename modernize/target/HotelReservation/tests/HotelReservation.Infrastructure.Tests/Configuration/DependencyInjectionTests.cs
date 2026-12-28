using Xunit;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Infrastructure.Configuration;
using HotelReservation.Infrastructure.Services;
using HotelReservation.Infrastructure.Services.Identity;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;

namespace HotelReservation.Infrastructure.Tests.Configuration;

public sealed class DependencyInjectionTests
{
    [Fact]
    public void AddInfrastructure_NullServices_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => DependencyInjection.AddInfrastructure(null!));
    }

    [Fact]
    public void AddInfrastructure_Always_RegistersModelMappingServiceAsScoped()
    {
        var services = new ServiceCollection();

        var returned = services.AddInfrastructure();

        Assert.Same(services, returned);
        var descriptor = Assert.Single(services, d => d.ServiceType == typeof(IDatabaseModelMappingService));
        Assert.Equal(typeof(DatabaseModelMappingService), descriptor.ImplementationType);
        Assert.Equal(ServiceLifetime.Scoped, descriptor.Lifetime);
    }

    [Fact]
    public void AddInfrastructure_Always_ResolvesModelMappingService()
    {
        using var provider = new ServiceCollection().AddInfrastructure().BuildServiceProvider();
        using var scope = provider.CreateScope();

        var service = scope.ServiceProvider.GetRequiredService<IDatabaseModelMappingService>();

        Assert.IsType<DatabaseModelMappingService>(service);
    }

    [Fact]
    public void AddInfrastructure_Always_RegistersCurrentUserServiceAsScoped()
    {
        var services = new ServiceCollection();

        services.AddInfrastructure();

        var descriptor = Assert.Single(services, d => d.ServiceType == typeof(ICurrentUserService));
        Assert.Equal(typeof(CurrentUserService), descriptor.ImplementationType);
        Assert.Equal(ServiceLifetime.Scoped, descriptor.Lifetime);
    }

    [Fact]
    public void AddInfrastructure_Always_RegistersHttpContextAccessor()
    {
        var services = new ServiceCollection();

        services.AddInfrastructure();

        Assert.Contains(services, d => d.ServiceType == typeof(IHttpContextAccessor));
    }

    [Fact]
    public void AddInfrastructure_Always_ResolvesCurrentUserService()
    {
        using var provider = new ServiceCollection().AddInfrastructure().BuildServiceProvider();
        using var scope = provider.CreateScope();

        var service = scope.ServiceProvider.GetRequiredService<ICurrentUserService>();

        Assert.IsType<CurrentUserService>(service);
        Assert.Null(service.GetCurrentUser());
    }
}
