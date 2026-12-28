// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Domain.Entities;

/// <summary>
/// Guest entity (legacy table "Guest", legacy <c>Domain/Guest.cs</c>).
/// Persistence mapping lives in Infrastructure, not in the Domain layer.
/// </summary>
public class Guest
{
    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Primary key (legacy column "guest_id").
    /// </summary>
    public long GuestId { get; set; }

    /// <summary>
    /// Given name (legacy column "first_name", required, max length 80).
    /// </summary>
    public string FirstName { get; set; } = string.Empty;

    /// <summary>
    /// Family name (legacy column "last_name", required, max length 80).
    /// </summary>
    public string LastName { get; set; } = string.Empty;

    /// <summary>
    /// Contact email (legacy column "email", required, max length 160).
    /// </summary>
    public string Email { get; set; } = string.Empty;

    /// <summary>
    /// Contact phone (legacy column "phone", required, max length 40).
    /// </summary>
    public string Phone { get; set; } = string.Empty;

    /// <summary>
    /// Postal address (legacy column "address", required, max length 250).
    /// </summary>
    public string Address { get; set; } = string.Empty;

    // NEW METHODS GO HERE
}
