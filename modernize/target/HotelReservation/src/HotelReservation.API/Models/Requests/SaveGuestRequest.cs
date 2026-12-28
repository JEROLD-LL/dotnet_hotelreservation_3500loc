// NEW IMPORTS WILL BE ADDED HERE
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Models.Requests;

/// <summary>
/// Create or update payload for a guest, submitted as an HTML form (<c>application/x-www-form-urlencoded</c>).
/// Equivalent of the legacy form fields <c>guest_id</c>, <c>first_name</c>, <c>last_name</c>, <c>email</c>,
/// <c>phone</c> and <c>address</c> read by <c>AdminController.SaveGuest</c>.
/// Values are bound as text so that the legacy lookup rules (non-numeric <c>guest_id</c> creates a new guest)
/// and the legacy email rule are applied by the application layer, not by model binding.
/// </summary>
public sealed class SaveGuestRequest
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Identifier of an existing guest to update. Absent, non-numeric, or an identifier that does not exist creates a new guest.
    /// </summary>
    [FromForm(Name = "guest_id")]
    public string? GuestId { get; init; }

    /// <summary>
    /// Given name of the guest.
    /// </summary>
    [FromForm(Name = "first_name")]
    public string? FirstName { get; init; }

    /// <summary>
    /// Family name of the guest.
    /// </summary>
    [FromForm(Name = "last_name")]
    public string? LastName { get; init; }

    /// <summary>
    /// Contact email of the guest. Must contain an '@' that is not in the first position (validated by the application service).
    /// </summary>
    [FromForm(Name = "email")]
    public string? Email { get; init; }

    /// <summary>
    /// Contact phone of the guest.
    /// </summary>
    [FromForm(Name = "phone")]
    public string? Phone { get; init; }

    /// <summary>
    /// Postal address of the guest.
    /// </summary>
    [FromForm(Name = "address")]
    public string? Address { get; init; }

    // NEW METHODS GO HERE
}
