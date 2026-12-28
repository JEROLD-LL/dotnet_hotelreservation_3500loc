using Xunit;
using HotelReservation.Application.DTOs;
using HotelReservation.Infrastructure.Services;

namespace HotelReservation.Infrastructure.Tests.Services;

public sealed class DatabaseModelMappingServiceTests
{
    private readonly DatabaseModelMappingService _sut = new();

    [Fact]
    public void GetModelMapping_Always_RemovesPluralizingTableNameConvention()
    {
        var result = _sut.GetModelMapping();

        Assert.Equal(["PluralizingTableNameConvention"], result.RemovedConventions);
    }

    [Fact]
    public void GetModelMapping_Always_MapsUserEntityToUserTable()
    {
        var result = _sut.GetModelMapping();

        var mapping = Assert.Single(result.TableNames);
        Assert.Equal(new DatabaseModelMappingDto.TableNameMappingDto("User", "User"), mapping);
    }

    [Fact]
    public void GetModelMapping_Always_ConfiguresReservationVersionAsConcurrencyToken()
    {
        var result = _sut.GetModelMapping();

        var token = Assert.Single(result.ConcurrencyTokens);
        Assert.Equal("Reservation", token.Entity);
        Assert.Equal("Version", token.Property);
        Assert.Equal("integer", token.PropertyType);
    }

    [Fact]
    public void GetModelMapping_Always_ConfiguresInvoiceLineItemsAsRequiredRelationship()
    {
        var result = _sut.GetModelMapping();

        Assert.Contains(
            new DatabaseModelMappingDto.RelationshipMappingDto("Invoice", "LineItems", "InvoiceLineItem", "InvoiceId", true),
            result.Relationships);
    }

    [Fact]
    public void GetModelMapping_Always_ConfiguresInvoicePaymentsAsRequiredRelationship()
    {
        var result = _sut.GetModelMapping();

        Assert.Contains(
            new DatabaseModelMappingDto.RelationshipMappingDto("Invoice", "Payments", "Payment", "InvoiceId", true),
            result.Relationships);
    }

    [Fact]
    public void GetModelMapping_Always_ReturnsExactlyTwoRelationshipsInLegacyOrder()
    {
        var result = _sut.GetModelMapping();

        Assert.Equal(["LineItems", "Payments"], result.Relationships.Select(r => r.NavigationProperty));
        Assert.All(result.Relationships, r => Assert.True(r.Required));
    }

    [Fact]
    public void GetModelMapping_CalledTwice_ReturnsEqualContent()
    {
        var first = _sut.GetModelMapping();
        var second = _sut.GetModelMapping();

        Assert.Equal(first.RemovedConventions, second.RemovedConventions);
        Assert.Equal(first.TableNames, second.TableNames);
        Assert.Equal(first.ConcurrencyTokens, second.ConcurrencyTokens);
        Assert.Equal(first.Relationships, second.Relationships);
    }
}
