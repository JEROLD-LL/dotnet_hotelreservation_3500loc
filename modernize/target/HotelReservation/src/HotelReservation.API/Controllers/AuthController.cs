// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.ViewModels;
using HotelReservation.Application.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Authentication endpoints (migrated from the legacy <c>LoginController</c>).
/// The sign-in page route is kept at the legacy absolute path <c>/login</c>.
/// </summary>
public sealed class AuthController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    private readonly IAuthService _authService;

    /// <summary>
    /// Initializes the controller with the authentication service resolved through dependency injection.
    /// </summary>
    /// <param name="authService">Authentication use-case service.</param>
    public AuthController(IAuthService authService)
    {
        _authService = authService ?? throw new ArgumentNullException(nameof(authService));
    }

    /// <summary>
    /// Display the staff sign-in page.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>LoginController.LoginForm</c>, which returned <c>View("Login")</c>. The legacy action performs
    /// no data access and no business logic; it only renders the sign-in page. The page renders a username/password form
    /// that submits via POST to <c>/login</c>. An optional error message is shown only when one is available. This endpoint
    /// is public and has no request parameters.
    /// </remarks>
    /// <response code="200">The staff sign-in page was rendered successfully. The response body is a full HTML document.</response>
    /// <response code="500">Internal server error occurred while rendering the sign-in page.</response>
    [HttpGet("/login")]
    [AllowAnonymous]
    [Produces("text/html")]
    [ProducesResponseType(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public IActionResult LoginForm()
    {
        var page = new LoginPageViewModel(ErrorMessage: null);

        return Content(page.ToHtml(), "text/html; charset=utf-8");
    }

    /// <summary>
    /// Log out the current user.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>LoginController.Logout</c> (<c>[HttpPost] [Route("logout")]</c>). Executes
    /// <c>IAuthService.Logout()</c>, which performs no additional work, then clears and abandons the session.
    /// The legacy <c>Session.Clear()</c> and <c>Session.Abandon()</c> calls have no server-side equivalent in the
    /// stateless JWT Bearer API, so no session state is held or cleared here; the client discards its token.
    /// The client is redirected to <c>/login</c>. This endpoint is public, takes no request parameters or body,
    /// and can be called even when no user is logged in.
    /// </remarks>
    /// <response code="302">The session was cleared and abandoned. The client must follow the redirect to <c>/login</c>.</response>
    /// <response code="500">Unexpected server error occurred while logging out or clearing the session.</response>
    [HttpPost("/logout")]
    [AllowAnonymous]
    [ProducesResponseType(StatusCodes.Status302Found)]
    [ProducesResponseType(StatusCodes.Status500InternalServerError)]
    public IActionResult Logout()
    {
        _authService.Logout();

        return Redirect("/login");
    }

    // NEW METHODS GO HERE
}
