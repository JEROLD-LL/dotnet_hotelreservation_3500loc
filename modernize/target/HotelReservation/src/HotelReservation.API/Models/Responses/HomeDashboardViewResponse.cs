// NEW IMPORTS WILL BE ADDED HERE
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Base home dashboard response (legacy <c>HomeController.Index</c> view model). The <c>view</c> property is the
/// discriminator that identifies the screen: <c>HomeAdmin</c>, <c>HomeManager</c> or <c>Index</c>.
/// </summary>
/// <param name="View">Name of the screen returned for the caller's role.</param>
public abstract record HomeDashboardViewResponse([property: JsonPropertyName("view")] string View)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE
