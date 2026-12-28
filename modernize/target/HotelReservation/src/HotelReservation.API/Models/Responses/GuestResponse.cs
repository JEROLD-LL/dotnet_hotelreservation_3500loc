// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Guest representation returned by the guest maintenance endpoint.
/// </summary>
/// <param name="GuestId">Identifier of the guest.</param>
/// <param name="FirstName">Given name of the guest.</param>
/// <param name="LastName">Family name of the guest.</param>
/// <param name="FullName">Given name and family name joined by a single space.</param>
/// <param name="Email">Contact email of the guest.</param>
/// <param name="Phone">Contact phone of the guest.</param>
/// <param name="Address">Postal address of the guest.</param>
public sealed record GuestResponse(
    long GuestId,
    string FirstName,
    string LastName,
    string FullName,
    string Email,
    string Phone,
    string Address)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
