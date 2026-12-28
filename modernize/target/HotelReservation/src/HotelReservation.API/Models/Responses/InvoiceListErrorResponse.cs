// NEW IMPORTS WILL BE ADDED HERE
using System.Text.Json.Serialization;

namespace HotelReservation.API.Models.Responses;

/// <summary>
/// Error body returned by the invoice list endpoint for unexpected failures (API contract <c>ErrorResponse</c>).
/// </summary>
/// <param name="Code">Machine-readable error code, e.g. <c>INTERNAL_SERVER_ERROR</c> (<c>code</c>).</param>
/// <param name="Message">Human-readable error message (<c>message</c>).</param>
public sealed record InvoiceListErrorResponse(
    [property: JsonPropertyName("code")] string Code,
    [property: JsonPropertyName("message")] string Message)
{
    // NEW CONSTANTS GO HERE

    // NEW METHODS GO HERE
}
