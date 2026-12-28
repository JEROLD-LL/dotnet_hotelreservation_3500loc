using Xunit;
using HotelReservation.API.Extensions;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.Identity;
using HotelReservation.Infrastructure.Services.Identity;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace HotelReservation.API.Tests.Extensions;

public sealed class ServiceCollectionExtensionsTests
{
    // AddApiServices requires a database connection string (HOTEL_DB or ConnectionStrings:DefaultConnection).
    // The tests supply a dummy value; no connection is ever opened.
    private static IConfiguration ConfigWithConnection() =>
        new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["ConnectionStrings:DefaultConnection"] = "Server=unit-test;Database=HotelReservation;Trusted_Connection=True;",
            })
            .Build();

    [Fact]
    public void AddApiServices_NullServices_ThrowsArgumentNullException()
    {
        var config = new ConfigurationBuilder().Build();

        Assert.Throws<ArgumentNullException>(() => ServiceCollectionExtensions.AddApiServices(null!, config));
    }

    [Fact]
    public void AddApiServices_NullConfiguration_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => new ServiceCollection().AddApiServices(null!));
    }

    [Fact]
    public void AddApiServices_ValidInputs_RegistersModelMappingService()
    {
        var config = ConfigWithConnection();
        var services = new ServiceCollection();

        var returned = services.AddApiServices(config);

        Assert.Same(services, returned);
        Assert.Contains(services, d => d.ServiceType == typeof(IDatabaseModelMappingService));
    }

    [Fact]
    public void AddApiServices_ValidInputs_RegistersSessionContextServiceAsScoped()
    {
        var services = new ServiceCollection();

        services.AddApiServices(ConfigWithConnection());

        var descriptor = Assert.Single(services, d => d.ServiceType == typeof(ISessionContextService));
        Assert.Equal(typeof(SessionContextService), descriptor.ImplementationType);
        Assert.Equal(ServiceLifetime.Scoped, descriptor.Lifetime);
    }

    [Fact]
    public void AddApiServices_ValidInputs_RegistersCurrentUserServiceAndHttpContextAccessor()
    {
        var services = new ServiceCollection();

        services.AddApiServices(ConfigWithConnection());

        var descriptor = Assert.Single(services, d => d.ServiceType == typeof(ICurrentUserService));
        Assert.Equal(typeof(CurrentUserService), descriptor.ImplementationType);
        Assert.Contains(services, d => d.ServiceType == typeof(Microsoft.AspNetCore.Http.IHttpContextAccessor));
    }

    [Fact]
    public void AddApiServices_ValidInputs_RegistersAuthServiceAsScoped()
    {
        var services = new ServiceCollection();

        services.AddApiServices(ConfigWithConnection());

        var descriptor = Assert.Single(services, d => d.ServiceType == typeof(IAuthService));
        Assert.Equal(typeof(AuthService), descriptor.ImplementationType);
        Assert.Equal(ServiceLifetime.Scoped, descriptor.Lifetime);
    }

    [Fact]
    public void AddApiServices_ValidInputs_ResolvesAuthServiceFromScope()
    {
        var services = new ServiceCollection();
        services.AddApiServices(ConfigWithConnection());

        using var provider = services.BuildServiceProvider();
        using var scope = provider.CreateScope();

        var first = scope.ServiceProvider.GetRequiredService<IAuthService>();
        var second = scope.ServiceProvider.GetRequiredService<IAuthService>();

        Assert.IsType<AuthService>(first);
        Assert.Same(first, second);
    }
}
