// NEW IMPORTS WILL BE ADDED HERE
using System.ComponentModel.DataAnnotations;
using System.Security.Claims;
using HotelReservation.API.Authorization;
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Responses;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Configuration;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Login gate access check for a requested application path (migrated from the legacy
/// <c>LoginGateFilter.OnActionExecuting</c>). Decides pass-through (200) or redirect (302) to
/// <c>/login</c> or <c>/forbidden</c>. Performs no data-store access and has no side effects.
/// </summary>
[Route("")]
public sealed class LoginGateController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    private const string AuthEnabledSettingKey = "Hotel:Auth:Enabled";
    private const string DisabledSettingValue = "false";
    private const string RootContextPath = "/";
    private const string LoginPath = "/login";
    private const string ForbiddenPath = "/forbidden";
    private const char PathParameterSeparator = ';';

    private readonly IConfiguration _configuration;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the controller with configuration resolved from DI.
    /// </summary>
    public LoginGateController(IConfiguration configuration)
    {
        _configuration = configuration ?? throw new ArgumentNullException(nameof(configuration));
    }

    /// <summary>
    /// Check login gate access for a path.
    /// </summary>
    /// <remarks>
    /// Applies the legacy <c>LoginGateFilter.OnActionExecuting</c> decision to the requested path.
    /// Decision order: auth gate disabled (200); path normalisation; public paths (200);
    /// no authenticated user or empty role code (302 to /login); role not allowed (302 to /forbidden); otherwise 200.
    /// An unknown stored role code surfaces as 500. Anonymous callers are redirected, not rejected with 401.
    /// </remarks>
    /// <param name="path">Requested application path relative to the application root, without the query string (e.g. <c>reservations</c>). Multi-segment paths must be percent-encoded (e.g. <c>admin%2Frooms</c>).</param>
    /// <response code="200">The request passes the login gate. The response body is empty.</response>
    /// <response code="302">Redirect by the login gate: to {context}/login for unauthenticated callers, or to {context}/forbidden for callers whose role is not permitted.</response>
    /// <response code="401">Unauthorized. Documented for API consistency; not returned by the legacy filter.</response>
    /// <response code="403">Forbidden. Documented for API consistency; not returned by the legacy filter.</response>
    /// <response code="500">Internal server error. The stored role code is not a valid UserRole.</response>
    [HttpGet("{path}")]
    [ProducesResponseType(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status302Found)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public IActionResult CheckLoginGate(
        [FromRoute][Required][StringLength(2048, MinimumLength = 1)] string path)
    {
        if (!IsAuthEnabled())
        {
            return Ok();
        }

        string context = ResolveContext();
        string normalizedPath = NormalizePath(context, path);

        if (AuthorizationPolicies.IsPublic(normalizedPath))
        {
            return Ok();
        }

        string? userRoleCode = ResolveUserRoleCode();
        if (string.IsNullOrEmpty(userRoleCode))
        {
            return Redirect(LoginGateUrlHelper.AppendContext(context, LoginPath));
        }

        UserRole userRole = Enum.Parse<UserRole>(userRoleCode);
        if (!AuthorizationPolicies.RoleAllows(normalizedPath, userRole))
        {
            return Redirect(LoginGateUrlHelper.AppendContext(context, ForbiddenPath));
        }

        return Ok();
    }

    /// <summary>
    /// Reads the <c>hotel.auth.enabled</c> setting. Missing or any value other than "false" (case-insensitive) keeps the gate enabled.
    /// </summary>
    private bool IsAuthEnabled()
    {
        bool authEnabled = true;
        string? setting = _configuration[AuthEnabledSettingKey];
        if (setting != null && setting.Equals(DisabledSettingValue, StringComparison.OrdinalIgnoreCase))
        {
            authEnabled = false;
        }

        return authEnabled;
    }

    /// <summary>
    /// Resolves the application context path (legacy ApplicationPath). The root context is "/".
    /// </summary>
    private string ResolveContext()
    {
        return string.IsNullOrEmpty(Request.PathBase.Value) ? RootContextPath : Request.PathBase.Value;
    }

    /// <summary>
    /// Normalises the request path exactly as the legacy filter: strips the context prefix when it is not "/",
    /// removes everything from the first ';', and maps an empty value to "/".
    /// </summary>
    private string NormalizePath(string context, string routePath)
    {
        string path = (Request.PathBase.Value ?? string.Empty) + RootContextPath + routePath;

        if (context != null && context != RootContextPath && path.StartsWith(context, StringComparison.Ordinal))
        {
            path = path.Substring(context.Length);
        }

        int semi = path.IndexOf(PathParameterSeparator);
        if (semi >= 0)
        {
            path = path.Substring(0, semi);
        }

        if (string.IsNullOrEmpty(path))
        {
            path = RootContextPath;
        }

        return path;
    }

    /// <summary>
    /// Returns the role code of the authenticated principal (replaces the legacy session user's UserRoleCode).
    /// Returns null when the caller is not authenticated.
    /// </summary>
    private string? ResolveUserRoleCode()
    {
        if (User.Identity?.IsAuthenticated != true)
        {
            return null;
        }

        return User.FindFirst(ClaimTypes.Role)?.Value;
    }

    // NEW METHODS GO HERE
}
