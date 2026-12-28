// NEW IMPORTS WILL BE ADDED HERE
using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using HotelReservation.Application.Availability;
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.MasterData;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Services;

namespace HotelReservation.Application.Pricing;

/// <summary>
/// Nightly pricing engine. Migrated from legacy HotelReservation.Services.PricingEngine.
/// Calculates the price of a stay (legacy <c>CalculateReservationPrice</c>) with seasonal multipliers,
/// rate-plan discount, tax and rounding. Internal backend service only; it intentionally exposes no HTTP endpoint.
/// </summary>
public class PricingEngine : IPricingEngine
{
    private readonly IRoomTypeRepository _roomTypeRepository;
    private readonly IRatePlanRepository _ratePlanRepository;
    private readonly IPricingReadRepository _pricingReadRepository;
    private readonly IAuditLog _auditLog;

    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the pricing engine with its repositories and audit log (injected via DI).
    /// </summary>
    /// <param name="roomTypeRepository">Room type lookup (legacy <c>roomTypeRepository</c>).</param>
    /// <param name="ratePlanRepository">Rate plan lookup (legacy <c>ratePlanRepository</c>).</param>
    /// <param name="pricingReadRepository">Seasonal rate lookup by room type (legacy <c>seasonalRateRepository</c>).</param>
    /// <param name="auditLog">Audit log for price calculations (legacy <c>auditLog</c>).</param>
    public PricingEngine(
        IRoomTypeRepository roomTypeRepository,
        IRatePlanRepository ratePlanRepository,
        IPricingReadRepository pricingReadRepository,
        IAuditLog auditLog)
    {
        _roomTypeRepository = roomTypeRepository ?? throw new ArgumentNullException(nameof(roomTypeRepository));
        _ratePlanRepository = ratePlanRepository ?? throw new ArgumentNullException(nameof(ratePlanRepository));
        _pricingReadRepository = pricingReadRepository ?? throw new ArgumentNullException(nameof(pricingReadRepository));
        _auditLog = auditLog ?? throw new ArgumentNullException(nameof(auditLog));
    }

    /// <summary>
    /// Calculates the nightly rate and total amount of a stay for a room type and rate plan.
    /// Migrated from legacy <c>PricingEngine.CalculateReservationPrice</c>; the control flow is kept identical.
    /// </summary>
    /// <param name="roomTypeId">Identifier of the room type.</param>
    /// <param name="ratePlanId">Identifier of the rate plan.</param>
    /// <param name="checkInDate">Check-in date.</param>
    /// <param name="checkOutDate">Check-out date.</param>
    /// <param name="cancellationToken">Token used to cancel the calculation.</param>
    /// <returns>The price breakdown of the stay.</returns>
    /// <exception cref="ValidationException">
    /// Thrown when the dates are invalid, the room type or rate plan is missing, the rate plan does not belong to the room type,
    /// the stay is shorter than one night, or the discount is outside 0-100.
    /// </exception>
    public async Task<PriceBreakdownDto> CalculateReservationPriceAsync(
        long roomTypeId,
        long ratePlanId,
        DateTime checkInDate,
        DateTime checkOutDate,
        CancellationToken cancellationToken)
    {
        AvailabilityService.ValidateDates(checkInDate, checkOutDate);
        RoomType? roomType = await _roomTypeRepository.FindByIdAsync(roomTypeId, cancellationToken);
        if (roomType == null)
        {
            throw new ValidationException("RoomType not found: " + roomTypeId);
        }
        RatePlan? ratePlan = await _ratePlanRepository.FindByIdAsync(ratePlanId, cancellationToken);
        if (ratePlan == null)
        {
            throw new ValidationException("RatePlan not found: " + ratePlanId);
        }
        if (roomType.RoomTypeId != ratePlan.RoomTypeId)
        {
            throw new ValidationException("RatePlan.room_type_id does not match RoomType");
        }
        int nights = (int)(checkOutDate.Date - checkInDate.Date).TotalDays;
        if (nights < 1)
        {
            throw new ValidationException("nights must be at least 1");
        }
        List<SeasonalRate> windows = (await _pricingReadRepository.FindSeasonalRatesByRoomTypeIdAsync(roomTypeId, cancellationToken)).ToList();
        decimal discount = ratePlan.DiscountPercentage;
        if (discount < 0m || discount > 100m)
        {
            throw new ValidationException("discount_percentage must be 0-100");
        }
        decimal discountFactor = 1m - (discount / 100m);
        List<decimal> nightRates = new List<decimal>();
        decimal subtotal = 0m;
        DateTime cursor = checkInDate.Date;
        while (cursor < checkOutDate.Date)
        {
            decimal multiplier = ResolveMultiplier(windows, cursor);
            decimal nightRate = PricingBreakdown.Round2(roomType.BaseRate * multiplier * discountFactor);
            nightRates.Add(nightRate);
            subtotal = subtotal + nightRate;
            cursor = cursor.AddDays(1);
        }
        subtotal = PricingBreakdown.Round2(subtotal);
        decimal taxAmount = PricingBreakdown.Round2(subtotal * PricingBreakdown.TAX_RATE);
        decimal totalAmount = PricingBreakdown.Round2(subtotal + taxAmount);
        decimal nightlyRate = PricingBreakdown.Round2(subtotal / nights);
        PriceBreakdownDto breakdown = new PriceBreakdownDto(nightlyRate, totalAmount)
        {
            Nights = nights,
            Subtotal = subtotal,
            TaxAmount = taxAmount
        };
        foreach (decimal rate in nightRates)
        {
            breakdown.AddNightRate(rate);
        }
        _auditLog.Price(roomTypeId, ratePlanId, totalAmount.ToString("0.00"));
        return breakdown;
    }

    /// <summary>
    /// Resolves the seasonal multiplier that applies to a single night.
    /// Collects every seasonal window covering the night. More than one hit is an
    /// overlapping-window configuration error; no hit means the default multiplier of 1.
    /// </summary>
    /// <param name="windows">Seasonal rate windows to evaluate.</param>
    /// <param name="night">The night being priced.</param>
    /// <returns>The rate multiplier of the single covering window, or 1 when none covers the night.</returns>
    /// <exception cref="ValidationException">Thrown when more than one seasonal window covers the night.</exception>
    private decimal ResolveMultiplier(List<SeasonalRate> windows, DateTime night)
    {
        List<SeasonalRate> hits = new List<SeasonalRate>();
        int i;
        for (i = 0; i < windows.Count; i++)
        {
            SeasonalRate window = windows[i];
            if (window.Covers(night))
            {
                hits.Add(window);
            }
        }
        if (hits.Count > 1)
        {
            throw new ValidationException("Overlapping SeasonalRate windows for night " + night.ToString("yyyy-MM-dd"));
        }
        if (hits.Count == 0)
        {
            return 1m;
        }
        return hits[0].RateMultiplier;
    }

    // NEW METHODS GO HERE
}
