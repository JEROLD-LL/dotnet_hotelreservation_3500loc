// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Guest data (migrated from legacy <c>Domain/Guest.cs</c>).
/// </summary>
/// <param name="GuestId">Identifier of the guest (legacy column "guest_id").</param>
/// <param name="FirstName">Given name of the guest.</param>
/// <param name="LastName">Family name of the guest.</param>
/// <param name="Email">Contact email of the guest.</param>
/// <param name="Phone">Contact phone of the guest.</param>
/// <param name="Address">Postal address of the guest.</param>
public sealed record GuestDto(
    long GuestId,
    string FirstName,
    string LastName,
    string Email,
    string Phone,
    string Address)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
