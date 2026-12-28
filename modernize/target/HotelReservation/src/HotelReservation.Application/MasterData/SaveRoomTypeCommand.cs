// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Command carrying the room type values submitted by the caller (legacy <c>AdminController.SaveRoomType</c> form fields).
/// Values are passed as received; the use case applies the legacy lookup, the field assignment and the validation rules.
/// </summary>
/// <param name="RoomTypeId">Identifier of the room type to update, or null to create a new one (legacy <c>room_type_id</c>).</param>
/// <param name="Name">Display name of the room type (legacy <c>name</c>).</param>
/// <param name="Description">Description of the room type (legacy <c>description</c>).</param>
/// <param name="Capacity">Guest capacity of the room type (legacy <c>capacity</c>).</param>
/// <param name="BaseRate">Base nightly rate of the room type (legacy <c>base_rate</c>).</param>
public sealed record SaveRoomTypeCommand(
    long? RoomTypeId,
    string Name,
    string Description,
    int Capacity,
    decimal BaseRate)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
