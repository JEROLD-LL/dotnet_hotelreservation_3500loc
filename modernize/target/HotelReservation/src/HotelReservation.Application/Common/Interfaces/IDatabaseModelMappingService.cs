// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;

namespace HotelReservation.Application.Common.Interfaces;

/// <summary>
/// Contract for reading the database model mapping configuration
/// (migrated from legacy <c>HotelDbContext.OnModelCreating</c>).
/// </summary>
public interface IDatabaseModelMappingService
{
    /// <summary>
    /// Returns the model mapping configuration. Read-only; no side effects.
    /// </summary>
    DatabaseModelMappingDto GetModelMapping();

    // NEW METHODS GO HERE
}
