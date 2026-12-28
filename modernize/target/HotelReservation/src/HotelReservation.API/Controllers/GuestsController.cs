// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Requests;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Mappings;
using HotelReservation.Application.MasterData;
using HotelReservation.Domain.Enums;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Guest directory and maintenance endpoints (migrated from the legacy <c>AdminController.Guests</c> and <c>AdminController.SaveGuest</c> actions).
/// Requires an authenticated user with the USER role (legacy <c>LoginGateFilter.RoleAllows</c> rule for <c>/admin/guests</c>).
/// </summary>
[Route("api/admin/guests")]
public sealed class GuestsController : ApiControllerBase
{
    // NEW CONSTANTS GO HERE

    /// <summary>Legacy flash message stored by <c>RedirectWithSuccess</c>, returned as the success message.</summary>
    private const string GuestSavedMessage = "Guest saved";

    /// <summary>Message returned for unexpected failures while saving a guest.</summary>
    private const string UnexpectedErrorMessage = "An unexpected error occurred while saving the guest.";

    /// <summary>Message returned for unexpected failures while retrieving the guest directory.</summary>
    private const string GuestListErrorMessage = "An unexpected error occurred while retrieving guests.";

    // NEW ATTRIBUTES GO HERE

    private readonly IMasterDataService _masterDataService;
    private readonly ILogger<GuestsController> _logger;

    /// <summary>
    /// Initializes the controller with the master data use case and logger resolved through dependency injection.
    /// </summary>
    /// <param name="masterDataService">Hotel reference data maintenance use case.</param>
    /// <param name="logger">Logger used to record unexpected failures.</param>
    public GuestsController(IMasterDataService masterDataService, ILogger<GuestsController> logger)
    {
        _masterDataService = masterDataService ?? throw new ArgumentNullException(nameof(masterDataService));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    /// <summary>
    /// List all guests (guest directory).
    /// </summary>
    /// <remarks>
    /// Migrated from <c>AdminController.Guests</c> (<c>[HttpGet] [Route("admin/guests")]</c>).
    /// Legacy loaded the list through <c>App.MasterData.ListGuests()</c> (<c>ViewBag.items</c>) and rendered the
    /// <c>Guests</c> view. Migrated: the same use case call is made and the list is returned as JSON, ordered by
    /// lastName then firstName. An empty array is returned when no guests exist.
    /// </remarks>
    /// <response code="200">The guest directory, ordered by lastName then firstName.</response>
    /// <response code="401">No authenticated user is present.</response>
    /// <response code="403">The authenticated user does not have the USER role.</response>
    /// <response code="500">Unexpected internal error while reading guests from the data store.</response>
    [HttpGet]
    [Authorize(Roles = nameof(UserRole.USER))]
    [ProducesResponseType(typeof(IReadOnlyList<GuestResponse>), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(GuestListErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> GetGuests(CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: ViewBag.items = App.MasterData.ListGuests();
            var guests = await _masterDataService.ListGuestsAsync(cancellationToken);

            var body = guests
                .Select(guest => ToResponse(guest))
                .ToList();

            // Legacy: return View("Guests"). Migrated: the list is returned as JSON.
            return Ok(body);
        }
        catch (Exception ex)
        {
            // Legacy: no catch in AdminController.Guests. The API contract returns the failure as HTTP 500 and logs it.
            _logger.LogError(ex, "Unexpected error while retrieving guests.");
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new GuestListErrorResponse(GuestListErrorMessage, StatusCodes.Status500InternalServerError));
        }
    }

    /// <summary>
    /// Create or update a guest.
    /// </summary>
    /// <remarks>
    /// Migrated from <c>AdminController.SaveGuest</c> (<c>[HttpPost] [Route("admin/guests")]</c>).
    /// When <c>guest_id</c> is supplied and matches an existing guest, that guest is updated (HTTP 200);
    /// an absent, non-numeric or unknown <c>guest_id</c> creates a new guest (HTTP 201).
    /// The <c>email</c> must contain an '@' that is not in the first position; otherwise the request is rejected with HTTP 400.
    /// </remarks>
    /// <response code="200">Existing guest updated and saved successfully.</response>
    /// <response code="201">New guest created and saved successfully.</response>
    /// <response code="400">Validation failure (email missing, blank, or without an '@' at index 1 or later) or invalid state.</response>
    /// <response code="401">No authenticated user is present.</response>
    /// <response code="403">The authenticated user does not have the USER role.</response>
    /// <response code="500">Unexpected internal error while saving the guest.</response>
    [HttpPost]
    [Authorize(Roles = nameof(UserRole.USER))]
    [Consumes("application/x-www-form-urlencoded")]
    [ProducesResponseType(typeof(SaveGuestResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(SaveGuestResponse), StatusCodes.Status201Created)]
    [ProducesResponseType(typeof(SaveGuestErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(typeof(SaveGuestErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<IActionResult> SaveGuest(
        [FromForm] SaveGuestRequest request,
        CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: long? id = FormLong("guest_id"); Guest entity = new Guest(); then existing lookup and field assignment.
            // Legacy: entity.FirstName = Form("first_name"); LastName, Email, Phone and Address are read the same way.
            var command = new SaveGuestCommand(
                FormLong("guest_id"),
                Form("first_name"),
                Form("last_name"),
                Form("email"),
                Form("phone"),
                Form("address"));

            // Legacy: App.MasterData.SaveGuest(entity) (lookup, email validation and save are performed by the use case).
            var (guest, isNew) = await _masterDataService.SaveGuestFromCommandAsync(command, cancellationToken);

            GuestDto dto = GuestMapper.ToDto(guest);
            var body = new SaveGuestResponse(GuestSavedMessage, ToResponse(dto));

            return isNew ? StatusCode(StatusCodes.Status201Created, body) : Ok(body);
        }
        catch (Exception ex) when (ex is ValidationException || ex is InvalidStateException)
        {
            // Legacy: CatchDesk(ex, "/admin/guests") handled ValidationException and InvalidStateException.
            // The API contract returns them as HTTP 400 with the message.
            return BadRequest(new SaveGuestErrorResponse(ex.Message));
        }
        catch (Exception ex)
        {
            // Legacy: CatchDesk rethrew any other exception. The API contract returns it as HTTP 500 and logs it.
            _logger.LogError(ex, "Unexpected error while saving guest {GuestId}.", request.GuestId);
            return StatusCode(
                StatusCodes.Status500InternalServerError,
                new SaveGuestErrorResponse(UnexpectedErrorMessage));
        }
    }

    /// <summary>
    /// Maps the application guest DTO to the HTTP response contract.
    /// The full name is the given name and family name joined by a single space.
    /// </summary>
    private static GuestResponse ToResponse(GuestDto dto)
    {
        return new GuestResponse(
            dto.GuestId,
            dto.FirstName,
            dto.LastName,
            $"{dto.FirstName} {dto.LastName}",
            dto.Email,
            dto.Phone,
            dto.Address);
    }

    // NEW METHODS GO HERE
}
