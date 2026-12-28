// NEW IMPORTS WILL BE ADDED HERE
namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Home screen returned to MANAGER callers (legacy <c>View("HomeManager")</c>). No list data is included.
/// </summary>
public sealed record HomeManagerViewResponse() : HomeDashboardViewResponse("HomeManager")
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE
