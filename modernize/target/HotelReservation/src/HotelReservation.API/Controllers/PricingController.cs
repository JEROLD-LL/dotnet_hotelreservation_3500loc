// NEW IMPORTS WILL BE ADDED HERE
using System;
using System.Net;
using System.Threading;
using System.Threading.Tasks;
using HotelReservation.API.Controllers.Common;
using HotelReservation.API.Models.Responses;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Pricing;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers;

/// <summary>
/// Price endpoint (migrated from the legacy <c>HotelApiController.Price</c> action, <c>[HttpGet] [Route("api/price")]</c>).
/// Query parameters are read exactly as in the legacy action: <c>room_type_id</c>, <c>rate_plan_id</c>,
/// <c>check_in_date</c> and <c>check_out_date</c>. Missing or unparseable values are not validated here and fail as
/// unhandled exceptions (HTTP 500). Business rule violations raised by the pricing use case are returned as HTTP 400.
/// The endpoint is anonymous, as in the legacy application (no authorization attribute).
/// </summary>
[Route("api/price")]
public sealed class PricingController : ApiControllerBase
{
    /// <summary>Error type reported for business rule violations (legacy literal <c>"ValidationException"</c>).</summary>
    private const string ValidationErrorType = "ValidationException";

    // NEW CONSTANTS GO HERE

    private readonly IPricingEngine _pricingEngine;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the controller with the pricing use case resolved through dependency injection.
    /// </summary>
    /// <param name="pricingEngine">Pricing use case (legacy <c>App.Pricing</c>).</param>
    public PricingController(IPricingEngine pricingEngine)
    {
        _pricingEngine = pricingEngine ?? throw new ArgumentNullException(nameof(pricingEngine));
    }

    /// <summary>
    /// Calculates the reservation price breakdown for a room type and rate plan between two dates.
    /// </summary>
    /// <remarks>
    /// Query parameters:
    /// <list type="bullet">
    /// <item><description><c>room_type_id</c> (int64, required): identifier of the room type to price.</description></item>
    /// <item><description><c>rate_plan_id</c> (int64, required): identifier of the rate plan to apply. Must belong to the room type.</description></item>
    /// <item><description><c>check_in_date</c> (date, required): check-in date (inclusive). Only the date part is used.</description></item>
    /// <item><description><c>check_out_date</c> (date, required): check-out date (exclusive). Must be after <c>check_in_date</c>. Only the date part is used.</description></item>
    /// </list>
    /// Each night's rate is the room type base rate multiplied by the matching seasonal multiplier and the rate plan discount
    /// factor, rounded to 2 decimals. Tax is 10% of the subtotal and the total is subtotal plus tax.
    /// </remarks>
    /// <param name="cancellationToken">Token used to cancel the calculation.</param>
    /// <returns>The price breakdown of the stay.</returns>
    /// <response code="200">Price breakdown calculated successfully.</response>
    /// <response code="400">Validation failure, such as an unknown room type or rate plan, a rate plan that does not belong to the room type, a stay shorter than one night, an invalid discount percentage, or overlapping seasonal rate windows.</response>
    /// <response code="500">Unexpected server error, for example a missing or unparseable <c>room_type_id</c>, <c>rate_plan_id</c>, <c>check_in_date</c> or <c>check_out_date</c>.</response>
    [HttpGet]
    [ProducesResponseType(typeof(PriceBreakdownResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status400BadRequest)]
    [ProducesResponseType(typeof(ApiErrorResponse), StatusCodes.Status500InternalServerError)]
    public async Task<ActionResult> Price(CancellationToken cancellationToken)
    {
        try
        {
            // Legacy: PricingBreakdown breakdown = App.Pricing.CalculateReservationPrice(
            //     FormLong("room_type_id").Value, FormLong("rate_plan_id").Value,
            //     FormDate("check_in_date"), FormDate("check_out_date"));
            PriceBreakdownDto breakdown = await _pricingEngine.CalculateReservationPriceAsync(
                FormLong("room_type_id").Value,
                FormLong("rate_plan_id").Value,
                FormDate("check_in_date"),
                FormDate("check_out_date"),
                cancellationToken);

            // Legacy: return JsonNet(breakdown);
            return JsonNet(ToResponse(breakdown));
        }
        catch (ValidationException ex)
        {
            // Legacy: return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
            return ApiError(HttpStatusCode.BadRequest, ValidationErrorType, ex.Message);
        }
    }

    /// <summary>
    /// Maps the application price breakdown to the HTTP price breakdown contract (legacy <c>PricingBreakdown</c> members).
    /// </summary>
    /// <param name="breakdown">Price breakdown returned by the pricing use case.</param>
    /// <returns>The price breakdown response.</returns>
    private static PriceBreakdownResponse ToResponse(PriceBreakdownDto breakdown)
    {
        return new PriceBreakdownResponse(
            breakdown.Nights,
            breakdown.NightlyRate,
            breakdown.Subtotal,
            breakdown.TaxAmount,
            breakdown.TotalAmount,
            breakdown.NightRates);
    }

    // NEW METHODS GO HERE
}
