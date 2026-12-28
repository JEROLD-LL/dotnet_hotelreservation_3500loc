using HotelReservation.API.Models.Responses;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.Application.Billing.Pdf;
using HotelReservation.Application.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers;

/// <summary>
/// System pages endpoints. Migrated from the legacy <c>HomeController.ErrorPage</c> action
/// (<c>[Route("error")]</c>, <c>return View("Error")</c>).
/// </summary>
[Route("api/system")]
public sealed class SystemController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    private const string HtmlContentType = "text/html; charset=utf-8";

    private readonly ISessionContextService _sessionContextService;
    private readonly IInvoiceFolioRenderer _invoiceFolioRenderer;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the controller with the session context service and the shared error page renderer resolved from DI.
    /// </summary>
    public SystemController(
        ISessionContextService sessionContextService,
        IInvoiceFolioRenderer invoiceFolioRenderer)
    {
        _sessionContextService = sessionContextService ?? throw new ArgumentNullException(nameof(sessionContextService));
        _invoiceFolioRenderer = invoiceFolioRenderer ?? throw new ArgumentNullException(nameof(invoiceFolioRenderer));
    }

    /// <summary>
    /// Get the generic error page.
    /// </summary>
    /// <remarks>
    /// Returns the HTML error page (legacy view <c>Home/Error</c>). The page displays the error message stored for the
    /// current user when available (legacy <c>ViewBag.error</c>, populated from TempData), otherwise a default message.
    /// The page includes a link back to the home page (<c>/</c>). This path is public and does not require authentication
    /// or a specific role.
    /// </remarks>
    /// <response code="200">The error page was rendered successfully.</response>
    /// <response code="500">An unexpected server error occurred while rendering the error page.</response>
    [HttpGet("error")]
    [AllowAnonymous]
    [Produces("text/html")]
    [ProducesResponseType(typeof(string), StatusCodes.Status200OK, HtmlContentType)]
    [ProducesResponseType(typeof(string), StatusCodes.Status500InternalServerError, HtmlContentType)]
    public ContentResult ErrorPage()
    {
        // Legacy: ViewBag.error is populated from TempData["error"]; a null value makes the view show the default message.
        var sessionContext = _sessionContextService.GetSessionContext();

        // The renderer applies the legacy "ViewBag.error ?? default" rule when the message is null.
        string html = _invoiceFolioRenderer.RenderErrorPage(sessionContext.Error!);

        return Content(html, HtmlContentType);
    }

    /// <summary>
    /// Get the help (operations) page.
    /// </summary>
    /// <remarks>
    /// Returns the static HTML help view named 'Ops' (legacy <c>HelpController.Index</c>, <c>View("Ops")</c>).
    /// The endpoint takes no parameters and has no request body. No authentication is required, because the legacy
    /// action carries no authorization attribute.
    /// </remarks>
    /// <response code="200">The help (Ops) page was rendered successfully.</response>
    /// <response code="500">An internal server error occurred while rendering the help view.</response>
    [HttpGet("help")]
    [AllowAnonymous]
    [Produces("text/html")]
    [ProducesResponseType(typeof(string), StatusCodes.Status200OK, HtmlContentType)]
    [ProducesResponseType(typeof(string), StatusCodes.Status500InternalServerError, HtmlContentType)]
    public ContentResult Help()
    {
        // Legacy: return View("Ops"); the renderer produces the static operations help HTML.
        string html = _invoiceFolioRenderer.RenderHelpPage();

        return Content(html, HtmlContentType);
    }

    // NEW METHODS GO HERE

    /// <summary>
    /// Get the forbidden (wrong role) page.
    /// </summary>
    /// <remarks>
    /// Returns the 'Forbidden' page that tells the user the requested screen belongs to another role and offers a link
    /// back to the home page (<c>/</c>). Takes no parameters and no request body. The page does not expose any data.
    /// Legacy behavior (<c>HomeController.Forbidden</c>): returns <c>View("Forbidden")</c>.
    /// Authorization (legacy <c>LoginGateFilter</c>): <c>/forbidden</c> is permitted for every authenticated role
    /// (ADMIN, MANAGER, USER); unauthenticated callers are rejected.
    /// </remarks>
    /// <response code="200">The forbidden page was rendered successfully.</response>
    /// <response code="401">Authentication is required to access this resource.</response>
    /// <response code="500">An unexpected error occurred while rendering the forbidden page.</response>
    [HttpGet("forbidden")]
    [Authorize]
    [Produces("text/html")]
    [ProducesResponseType(typeof(string), StatusCodes.Status200OK, HtmlContentType)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public ContentResult Forbidden()
    {
        // Legacy: return View("Forbidden"); the renderer produces the static HTML page.
        string html = _invoiceFolioRenderer.RenderForbiddenPage();

        return Content(html, HtmlContentType);
    }
}
