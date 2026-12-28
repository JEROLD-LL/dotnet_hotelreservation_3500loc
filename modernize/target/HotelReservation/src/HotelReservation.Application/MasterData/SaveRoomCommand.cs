// NEW IMPORTS WILL BE ADDED HERE
using System;

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Command carrying the room values submitted by the caller (legacy <c>AdminController.SaveRoom</c> form fields).
/// Floor and room status are kept as the raw submitted text so that they are parsed by the use case in the same
/// order as the legacy action (room type lookup first, then floor, then room status).
/// </summary>
/// <param name="RoomId">Identifier of the room to update, or null to create a new room (legacy <c>room_id</c> read through FormLong).</param>
/// <param name="RoomTypeId">Identifier of the room type (legacy <c>room_type_id</c> read through FormLong).</param>
/// <param name="RoomNumber">Room number (legacy <c>room_number</c>).</param>
/// <param name="Floor">Raw floor text (legacy <c>floor</c>, parsed as an integer).</param>
/// <param name="RoomStatus">Raw room status text (legacy <c>room_status</c>, parsed case-sensitively as a <c>RoomStatus</c>).</param>
public sealed record SaveRoomCommand(
    long? RoomId,
    long? RoomTypeId,
    string? RoomNumber,
    string? Floor,
    string? RoomStatus)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
