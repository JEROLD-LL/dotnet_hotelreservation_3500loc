// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Command carrying the guest form values submitted by the caller (legacy <c>AdminController.SaveGuest</c> form fields).
/// Values are passed as received; the use case applies the legacy lookup and the email rule.
/// </summary>
/// <param name="GuestId">Identifier of the guest to update, or null to create a new one (legacy <c>guest_id</c>).</param>
/// <param name="FirstName">Given name of the guest (legacy <c>first_name</c>).</param>
/// <param name="LastName">Family name of the guest (legacy <c>last_name</c>).</param>
/// <param name="Email">Contact email of the guest (legacy <c>email</c>).</param>
/// <param name="Phone">Contact phone of the guest (legacy <c>phone</c>).</param>
/// <param name="Address">Postal address of the guest (legacy <c>address</c>).</param>
public sealed record SaveGuestCommand(
    long? GuestId,
    string? FirstName,
    string? LastName,
    string? Email,
    string? Phone,
    string? Address)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
