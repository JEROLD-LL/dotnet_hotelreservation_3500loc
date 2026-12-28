// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// HTTP response body for GET /database/model-mapping.
/// </summary>
public sealed record DatabaseModelMappingResponse(
    IReadOnlyList<string> RemovedConventions,
    IReadOnlyList<DatabaseModelMappingResponse.TableNameResponse> TableNames,
    IReadOnlyList<DatabaseModelMappingResponse.ConcurrencyTokenResponse> ConcurrencyTokens,
    IReadOnlyList<DatabaseModelMappingResponse.RelationshipResponse> Relationships)
{
    // NEW CONSTANTS GO HERE

    /// <summary>Entity mapped to an explicit table name.</summary>
    public sealed record TableNameResponse(string Entity, string TableName);

    /// <summary>Property configured as a concurrency token.</summary>
    public sealed record ConcurrencyTokenResponse(string Entity, string Property, string PropertyType);

    /// <summary>Required one-to-many relationship between a principal and a dependent entity.</summary>
    public sealed record RelationshipResponse(
        string PrincipalEntity,
        string NavigationProperty,
        string DependentEntity,
        string ForeignKey,
        bool Required);

    /// <summary>
    /// Maps the application DTO to the HTTP response contract.
    /// </summary>
    public static DatabaseModelMappingResponse FromDto(DatabaseModelMappingDto dto)
    {
        ArgumentNullException.ThrowIfNull(dto);

        return new DatabaseModelMappingResponse(
            dto.RemovedConventions,
            dto.TableNames
                .Select(t => new TableNameResponse(t.Entity, t.TableName))
                .ToList(),
            dto.ConcurrencyTokens
                .Select(c => new ConcurrencyTokenResponse(c.Entity, c.Property, c.PropertyType))
                .ToList(),
            dto.Relationships
                .Select(r => new RelationshipResponse(
                    r.PrincipalEntity,
                    r.NavigationProperty,
                    r.DependentEntity,
                    r.ForeignKey,
                    r.Required))
                .ToList());
    }

    // NEW METHODS GO HERE
}
