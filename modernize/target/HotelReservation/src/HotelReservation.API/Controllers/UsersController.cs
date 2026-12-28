using HotelReservation.Application.DTOs;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Requests;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Identity;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Staff user endpoints (migrated from the legacy <c>UserAdminController.List</c> and <c>UserAdminController.Save</c> actions).
/// Exposes the staff user list (GET) and the create/update action (POST). Requires an authenticated user with the ADMIN role
/// (legacy <c>LoginGateFilter.RoleAllows</c> rule for <c>/admin/users</c>).
/// </summary>
[Route("api/admin/users")]
public sealed class UsersController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    /// <summary>Message returned for unexpected failures while retrieving staff users.</summary>
    private const string ListErrorMessage = "An unexpected error occurred while retrieving staff users.";

    /// <summary>Legacy redirect target after a successful save (<c>RedirectWithSuccess("/admin/users", ...)</c>).</summary>
    private const string UsersUrl = "/admin/users";

    /// <summary>Legacy flash message after a successful save.</summary>
    private const string SavedMessage = "User saved";

    /// <summary>Message returned for unexpected failures while saving a user.</summary>
    private const string UnexpectedErrorMessage = "An unexpected error occurred while saving the user";

    // NEW ATTRIBUTES GO HERE

    private readonly IUserAdminService _userAdminService;
    private readonly ILogger<UsersController> _logger;

    /// <summary>
    /// Initializes the controller with the user administration use case and logger resolved through dependency injection.
    /// </summary>
    /// <param name="userAdminService">User maintenance use case.</param>
    /// <param name="logger">Logger used to record unexpected failures.</param>
    public UsersController(IUserAdminService userAdminService, ILogger<UsersController> logger)
    {
        _userAdminService = userAdminService ?? throw new ArgumentNullException(nameof(userAdminService));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    /// <summary>
    /// List all staff users together with the assignable role names.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>UserAdminController.List</c> (<c>[HttpGet] [Route("admin/users")]</c>).
    /// Legacy put the users (<c>App.Users.FindAll()</c>) and the role names (<c>System.Enum.GetNames(typeof(UserRole))</c>)
    /// into the view and rendered <c>~/Views/Admin/Users.cshtml</c>. Migrated: the same two collections are returned as JSON,
    /// users ordered by username. The password hash is never returned. No request input is accepted.
    /// </remarks>
    /// <response code="200">The staff users ordered by username together with the assignable role names.</response>
    /// <response code="401">No authenticated user is present.</response>
    /// <response code="403">The authenticated user does not have the ADMIN role.</response>
    /// <response code="500">Unexpected internal error while reading staff users from the data store.</response>
    [HttpGet]
    [Authorize(Roles = nameof(UserRole.ADMIN))]
    [ProducesResponseType(typeof(AdminUserListResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(AdminUserListErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> ListUsers(CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: ViewBag.items = App.Users.FindAll(); ViewBag.roles = System.Enum.GetNames(typeof(UserRole));
            AdminUserListDto list = await _userAdminService.ListUsersAsync(cancellationToken);

            var body = new AdminUserListResponse(
                list.Items.Select(user => ToResponse(user)).ToList(),
                list.Roles);

            // Legacy: return View("~/Views/Admin/Users.cshtml"). Migrated: the two collections are returned as JSON.
            return Ok(body);
        }
        catch (Exception ex)
        {
            // Legacy: no catch in UserAdminController.List. The API contract returns the failure as HTTP 500 and logs it.
            _logger.LogError(ex, "Unexpected error while retrieving staff users.");
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new AdminUserListErrorResponse(ListErrorMessage));
        }
    }

    /// <summary>
    /// Create or update a staff user.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>UserAdminController.Save</c> (<c>[HttpPost] [Route("admin/users")]</c>).
    /// When <c>user_id</c> identifies an existing user, that user is updated; otherwise a new user is created.
    /// <c>username</c> and <c>display_name</c> are trimmed. <c>user_role</c> must be ADMIN, MANAGER or USER.
    /// <c>active</c> is a checkbox-style field: when present the user is activated, when absent it is deactivated.
    /// <c>password</c> is hashed with SHA-256 before storage and is required for a new user; a blank password on update keeps the existing hash.
    /// On success the legacy redirect to <c>/admin/users</c> is returned with the flash message <c>User saved</c>.
    /// </remarks>
    /// <response code="302">User saved successfully. Redirects to <c>/admin/users</c> with the flash message <c>User saved</c>.</response>
    /// <response code="400">Validation or business rule failure (for example a new user without a password, or an invalid user_role).</response>
    /// <response code="401">No authenticated user is present.</response>
    /// <response code="403">The authenticated user does not have the ADMIN role.</response>
    /// <response code="500">Unexpected internal error while saving the user.</response>
    [HttpPost]
    [Authorize(Roles = nameof(UserRole.ADMIN))]
    [Consumes("application/x-www-form-urlencoded")]
    [ProducesResponseType(StatusCodes.Status302Found)]
    [ProducesResponseType(typeof(SaveUserErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(SaveUserErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> SaveUser(
        [FromForm] SaveUserRequest request,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: long? id = FormLong("user_id");
            // The form has already been buffered by model binding, so the legacy FormLong rule reads the same value.
            long? userId = FormLong("user_id");

            // Legacy: Form("username"), Form("display_name"), Form("user_role"), Form("active") != null and Form("password")
            // are passed as received; the use case applies trimming, role parsing, password and new-user rules.
            var command = new SaveUserCommand(
                userId,
                request.Username,
                request.DisplayName,
                request.UserRole,
                request.Active is not null,
                request.Password);

            // Legacy: entity lookup, field assignment, hashing and App.Users.Save(entity) are performed by the use case.
            await _userAdminService.SaveUserAsync(command, cancellationToken);

            // Legacy: return RedirectWithSuccess("/admin/users", "User saved");
            return RedirectWithSuccess(UsersUrl, SavedMessage);
        }
        catch (Exception ex) when (ex is ValidationException || ex is InvalidStateException)
        {
            // Legacy: CatchDesk(ex, "/admin/users") handled validation and state failures as business failures.
            // The API contract returns the message as HTTP 400.
            return BadRequest(new SaveUserErrorResponse(StatusCodes.Status400BadRequest, ex.Message));
        }
        catch (Exception ex)
        {
            // Legacy: CatchDesk rethrew any other exception. The API contract returns it as HTTP 500 and logs it.
            _logger.LogError(ex, "Unexpected error while saving a staff user.");
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new SaveUserErrorResponse(StatusCodes.Status500InternalServerError, UnexpectedErrorMessage));
        }
    }

    /// <summary>
    /// Maps the sanitized user data to the staff user response item (the password hash is never present in <see cref="UserDto"/>).
    /// </summary>
    /// <param name="user">Sanitized user data from the use case.</param>
    /// <returns>The staff user response item.</returns>
    private static AdminUserResponse ToResponse(UserDto user)
    {
        ArgumentNullException.ThrowIfNull(user);

        return new AdminUserResponse(
            user.UserId,
            user.Username,
            user.DisplayName,
            user.UserRoleCode,
            user.Active);
    }

    // NEW METHODS GO HERE
}
