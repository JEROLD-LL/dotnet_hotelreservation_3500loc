// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.DTOs;

/// <summary>
/// Guest data embedded in a reservation list item (migrated from legacy <c>Domain/Guest.cs</c> as loaded by
/// <c>ReservationRepository.FindAll</c> with <c>Include("Guest")</c>).
/// </summary>
/// <param name="GuestId">Identifier of the guest (legacy column "guest_id").</param>
/// <param name="FirstName">Given name of the guest.</param>
/// <param name="LastName">Family name of the guest.</param>
/// <param name="FullName">Full name of the guest (first name followed by last name).</param>
/// <param name="Email">Contact email of the guest.</param>
/// <param name="Phone">Contact phone of the guest.</param>
/// <param name="Address">Postal address of the guest.</param>
public sealed record ReservationListGuestDto(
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
