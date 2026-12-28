// NEW IMPORTS WILL BE ADDED HERE
namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Home screen returned to ADMIN callers (legacy <c>View("HomeAdmin")</c>). No list data is included.
/// </summary>
public sealed record HomeAdminViewResponse() : HomeDashboardViewResponse("HomeAdmin")
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE
