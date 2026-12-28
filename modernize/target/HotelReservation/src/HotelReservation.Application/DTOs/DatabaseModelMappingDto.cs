// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Describes the entity model mapping applied by the legacy
/// <c>HotelDbContext.OnModelCreating(DbModelBuilder)</c> method.
/// </summary>
public sealed record DatabaseModelMappingDto(
    IReadOnlyList<string> RemovedConventions,
    IReadOnlyList<DatabaseModelMappingDto.TableNameMappingDto> TableNames,
    IReadOnlyList<DatabaseModelMappingDto.ConcurrencyTokenMappingDto> ConcurrencyTokens,
    IReadOnlyList<DatabaseModelMappingDto.RelationshipMappingDto> Relationships)
{
    // NEW CONSTANTS GO HERE

    /// <summary>Entity mapped to an explicit table name.</summary>
    public sealed record TableNameMappingDto(string Entity, string TableName);

    /// <summary>Property configured as a concurrency token.</summary>
    public sealed record ConcurrencyTokenMappingDto(string Entity, string Property, string PropertyType);

    /// <summary>Required one-to-many relationship between a principal and a dependent entity.</summary>
    public sealed record RelationshipMappingDto(
        string PrincipalEntity,
        string NavigationProperty,
        string DependentEntity,
        string ForeignKey,
        bool Required);

    // NEW METHODS GO HERE
}
