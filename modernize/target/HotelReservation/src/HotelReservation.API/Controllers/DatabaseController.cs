// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.Common.Interfaces;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Database metadata endpoints (from legacy HotelDbContext.OnModelCreating).
/// </summary>
[Route("database")]
public sealed class DatabaseController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    private readonly IDatabaseModelMappingService _databaseModelMappingService;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the controller with the model mapping service resolved from DI.
    /// </summary>
    public DatabaseController(IDatabaseModelMappingService databaseModelMappingService)
    {
        _databaseModelMappingService = databaseModelMappingService ?? throw new ArgumentNullException(nameof(databaseModelMappingService));
    }

    /// <summary>
    /// Get database model mapping configuration.
    /// </summary>
    /// <remarks>
    /// Returns the Entity Framework model mapping configuration that the legacy
    /// <c>HotelDbContext.OnModelCreating(DbModelBuilder)</c> method applies. Read-only; no side effects.
    /// </remarks>
    /// <response code="200">The database model mapping configuration was returned successfully.</response>
    /// <response code="401">Unauthorized. No authenticated staff session.</response>
    /// <response code="403">Forbidden. The authenticated user does not have the required role.</response>
    /// <response code="500">Internal server error. Unexpected failure while reading the model mapping configuration.</response>
    [HttpGet("model-mapping")]
    [Authorize]
    [ProducesResponseType(typeof(DatabaseModelMappingResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public ActionResult<DatabaseModelMappingResponse> GetDatabaseModelMapping()
    {
        var mapping = _databaseModelMappingService.GetModelMapping();

        return Ok(DatabaseModelMappingResponse.FromDto(mapping));
    }

    // NEW METHODS GO HERE
}
