// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Session context endpoint (migrated from the legacy <c>CurrentUserFilter.OnActionExecuting</c>).
/// Returns the current session user together with pending flash messages.
/// </summary>
[Route("session")]
public sealed class SessionController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    private readonly ISessionContextService _sessionContextService;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the controller with the session context service resolved from DI.
    /// </summary>
    public SessionController(ISessionContextService sessionContextService)
    {
        _sessionContextService = sessionContextService ?? throw new ArgumentNullException(nameof(sessionContextService));
    }

    /// <summary>
    /// Get the current session user and flash messages.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>CurrentUserFilter.OnActionExecuting</c>. Reads the session user (<c>currentUser</c>) and the
    /// pending <c>success</c> and <c>error</c> flash messages. A missing or expired session does not produce 401 or 403:
    /// the endpoint returns 200 with <c>currentUser</c> set to null, because the legacy filter never blocked requests.
    /// The password hash is never returned.
    /// </remarks>
    /// <response code="200">Session context returned. <c>currentUser</c> is null when no user is logged in. <c>success</c> and <c>error</c> are null when no flash message is pending.</response>
    /// <response code="500">Internal server error while reading the session or flash messages.</response>
    [HttpGet("current-user")]
    [AllowAnonymous]
    [ProducesResponseType(typeof(SessionContextResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public ActionResult<SessionContextResponse> GetCurrentUser()
    {
        var sessionContext = _sessionContextService.GetSessionContext();

        return Ok(SessionContextResponse.FromDto(sessionContext));
    }

    // NEW METHODS GO HERE
}
