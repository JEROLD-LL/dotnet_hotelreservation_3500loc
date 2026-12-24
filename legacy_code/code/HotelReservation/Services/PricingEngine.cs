using System;
using System.Collections.Generic;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Repositories;

namespace HotelReservation.Services
{
    public class PricingEngine
    {
        private readonly RoomTypeRepository roomTypeRepository;
        private readonly RatePlanRepository ratePlanRepository;
        private readonly SeasonalRateRepository seasonalRateRepository;
        private readonly OperationAuditLog auditLog;

        public PricingEngine(RoomTypeRepository roomTypeRepository, RatePlanRepository ratePlanRepository, SeasonalRateRepository seasonalRateRepository, OperationAuditLog auditLog)
        {
            this.roomTypeRepository = roomTypeRepository;
            this.ratePlanRepository = ratePlanRepository;
            this.seasonalRateRepository = seasonalRateRepository;
            this.auditLog = auditLog;
        }

        public PricingBreakdown CalculateReservationPrice(long roomTypeId, long ratePlanId, DateTime checkInDate, DateTime checkOutDate)
        {
            AvailabilityService.ValidateDates(checkInDate, checkOutDate);
            RoomType roomType = this.roomTypeRepository.FindById(roomTypeId);
            if (roomType == null)
            {
                throw new ValidationException("RoomType not found: " + roomTypeId);
            }
            RatePlan ratePlan = this.ratePlanRepository.FindById(ratePlanId);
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
            List<SeasonalRate> windows = this.seasonalRateRepository.FindByRoomTypeId(roomTypeId);
            decimal discount = ratePlan.DiscountPercentage;
            if (discount < 0m || discount > 100m)
            {
                throw new ValidationException("discount_percentage must be 0-100");
            }
            decimal discountFactor = 1m - (discount / 100m);
            PricingBreakdown breakdown = new PricingBreakdown();
            breakdown.Nights = nights;
            decimal subtotal = 0m;
            DateTime cursor = checkInDate.Date;
            while (cursor < checkOutDate.Date)
            {
                decimal multiplier = ResolveMultiplier(windows, cursor);
                decimal nightRate = PricingBreakdown.Round2(roomType.BaseRate * multiplier * discountFactor);
                breakdown.AddNightRate(nightRate);
                subtotal = subtotal + nightRate;
                cursor = cursor.AddDays(1);
            }
            subtotal = PricingBreakdown.Round2(subtotal);
            decimal taxAmount = PricingBreakdown.Round2(subtotal * PricingBreakdown.TAX_RATE);
            decimal totalAmount = PricingBreakdown.Round2(subtotal + taxAmount);
            decimal nightlyRate = PricingBreakdown.Round2(subtotal / nights);
            breakdown.Subtotal = subtotal;
            breakdown.TaxAmount = taxAmount;
            breakdown.TotalAmount = totalAmount;
            breakdown.NightlyRate = nightlyRate;
            this.auditLog.Price(roomTypeId, ratePlanId, totalAmount.ToString("0.00"));
            return breakdown;
        }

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
    }
}
