using Xunit;
using HotelReservation.API.Controllers;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.DTOs;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Tests.Controllers;

public sealed class DatabaseControllerTests
{
    private sealed class StubMappingService(DatabaseModelMappingDto? dto = null, Exception? failure = null)
        : IDatabaseModelMappingService
    {
        public int Calls { get; private set; }

        public DatabaseModelMappingDto GetModelMapping()
        {
            Calls++;
            if (failure is not null)
            {
                throw failure;
            }

            return dto!;
        }
    }

    [Fact]
    public void Constructor_NullService_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => new DatabaseController(null!));
    }

    [Fact]
    public void GetDatabaseModelMapping_ServiceReturnsMapping_ReturnsOkWithMappedResponse()
    {
        var dto = new DatabaseModelMappingDto(
            ["PluralizingTableNameConvention"],
            [new DatabaseModelMappingDto.TableNameMappingDto("User", "User")],
            [],
            []);
        var service = new StubMappingService(dto);
        var sut = new DatabaseController(service);

        var result = sut.GetDatabaseModelMapping();

        var ok = Assert.IsType<OkObjectResult>(result.Result);
        var body = Assert.IsType<DatabaseModelMappingResponse>(ok.Value);
        Assert.Equal(["PluralizingTableNameConvention"], body.RemovedConventions);
        Assert.Equal("User", Assert.Single(body.TableNames).TableName);
        Assert.Equal(1, service.Calls);
    }

    [Fact]
    public void GetDatabaseModelMapping_ServiceThrows_PropagatesException()
    {
        var sut = new DatabaseController(new StubMappingService(failure: new InvalidOperationException("boom")));

        var ex = Assert.Throws<InvalidOperationException>(() => sut.GetDatabaseModelMapping());

        Assert.Equal("boom", ex.Message);
    }

    [Fact]
    public void GetDatabaseModelMapping_Endpoint_RequiresAuthorizationAndMapsToGetModelMapping()
    {
        var method = typeof(DatabaseController).GetMethod(nameof(DatabaseController.GetDatabaseModelMapping))!;

        Assert.NotNull(method.GetCustomAttributes(typeof(AuthorizeAttribute), true).SingleOrDefault());
        var get = Assert.IsType<HttpGetAttribute>(Assert.Single(method.GetCustomAttributes(typeof(HttpGetAttribute), true)));
        Assert.Equal("model-mapping", get.Template);
        var route = Assert.IsType<RouteAttribute>(Assert.Single(typeof(DatabaseController).GetCustomAttributes(typeof(RouteAttribute), false)));
        Assert.Equal("database", route.Template);
    }
}
