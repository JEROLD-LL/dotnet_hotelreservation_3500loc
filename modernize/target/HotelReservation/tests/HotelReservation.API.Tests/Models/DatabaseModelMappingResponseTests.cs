using Xunit;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.DTOs;

namespace HotelReservation.API.Tests.Models;

public sealed class DatabaseModelMappingResponseTests
{
    [Fact]
    public void FromDto_NullDto_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => DatabaseModelMappingResponse.FromDto(null!));
    }

    [Fact]
    public void FromDto_PopulatedDto_MapsEveryCollection()
    {
        var dto = new DatabaseModelMappingDto(
            ["ConventionA"],
            [new DatabaseModelMappingDto.TableNameMappingDto("User", "UserTable")],
            [new DatabaseModelMappingDto.ConcurrencyTokenMappingDto("Reservation", "Version", "integer")],
            [new DatabaseModelMappingDto.RelationshipMappingDto("Invoice", "Payments", "Payment", "InvoiceId", true)]);

        var response = DatabaseModelMappingResponse.FromDto(dto);

        Assert.Equal(["ConventionA"], response.RemovedConventions);
        Assert.Equal(new DatabaseModelMappingResponse.TableNameResponse("User", "UserTable"), Assert.Single(response.TableNames));
        Assert.Equal(
            new DatabaseModelMappingResponse.ConcurrencyTokenResponse("Reservation", "Version", "integer"),
            Assert.Single(response.ConcurrencyTokens));
        Assert.Equal(
            new DatabaseModelMappingResponse.RelationshipResponse("Invoice", "Payments", "Payment", "InvoiceId", true),
            Assert.Single(response.Relationships));
    }

    [Fact]
    public void FromDto_NotRequiredRelationship_PreservesRequiredFlag()
    {
        var dto = new DatabaseModelMappingDto(
            [],
            [],
            [],
            [new DatabaseModelMappingDto.RelationshipMappingDto("A", "Bs", "B", "AId", false)]);

        var response = DatabaseModelMappingResponse.FromDto(dto);

        Assert.False(Assert.Single(response.Relationships).Required);
    }

    [Fact]
    public void FromDto_EmptyDto_ReturnsEmptyCollections()
    {
        var response = DatabaseModelMappingResponse.FromDto(new DatabaseModelMappingDto([], [], [], []));

        Assert.Empty(response.RemovedConventions);
        Assert.Empty(response.TableNames);
        Assert.Empty(response.ConcurrencyTokens);
        Assert.Empty(response.Relationships);
    }
}
