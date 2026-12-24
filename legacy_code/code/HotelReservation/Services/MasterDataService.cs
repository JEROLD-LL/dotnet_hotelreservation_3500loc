using System.Collections.Generic;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Repositories;

namespace HotelReservation.Services
{
    public class MasterDataService
    {
        private readonly RoomTypeRepository roomTypeRepository;
        private readonly RoomRepository roomRepository;
        private readonly RatePlanRepository ratePlanRepository;
        private readonly SeasonalRateRepository seasonalRateRepository;
        private readonly GuestRepository guestRepository;

        public MasterDataService(
            RoomTypeRepository roomTypeRepository,
            RoomRepository roomRepository,
            RatePlanRepository ratePlanRepository,
            SeasonalRateRepository seasonalRateRepository,
            GuestRepository guestRepository)
        {
            this.roomTypeRepository = roomTypeRepository;
            this.roomRepository = roomRepository;
            this.ratePlanRepository = ratePlanRepository;
            this.seasonalRateRepository = seasonalRateRepository;
            this.guestRepository = guestRepository;
        }

        public RoomType SaveRoomType(RoomType entity)
        {
            CanonicalValidators.RequirePositiveCapacity(entity.Capacity);
            CanonicalValidators.RequireNonNegativeMoney(entity.BaseRate, "base_rate");
            return this.roomTypeRepository.Save(entity);
        }

        public Room SaveRoom(Room entity)
        {
            if (string.IsNullOrEmpty(entity.RoomStatusCode))
            {
                entity.RoomStatus = RoomStatus.AVAILABLE;
            }
            return this.roomRepository.Save(entity);
        }

        public RatePlan SaveRatePlan(RatePlan entity)
        {
            CanonicalValidators.RequireDiscountPercent(entity.DiscountPercentage);
            return this.ratePlanRepository.Save(entity);
        }

        public SeasonalRate SaveSeasonalRate(SeasonalRate entity)
        {
            if (entity.EndDate < entity.StartDate)
            {
                throw new ValidationException("end_date must be on or after start_date");
            }
            if (entity.RateMultiplier <= 0m)
            {
                throw new ValidationException("rate_multiplier must be > 0");
            }
            List<SeasonalRate> existing = this.seasonalRateRepository.FindByRoomTypeId(entity.RoomTypeId);
            int i;
            for (i = 0; i < existing.Count; i++)
            {
                SeasonalRate other = existing[i];
                if (entity.SeasonalRateId != 0 && entity.SeasonalRateId == other.SeasonalRateId)
                {
                    continue;
                }
                if (other.OverlapsWindow(entity.StartDate, entity.EndDate))
                {
                    throw new ValidationException("SeasonalRate windows for the same room_type_id must not overlap");
                }
            }
            return this.seasonalRateRepository.Save(entity);
        }

        public Guest SaveGuest(Guest entity)
        {
            CanonicalValidators.RequireEmail(entity.Email);
            return this.guestRepository.Save(entity);
        }

        public List<RoomType> ListRoomTypes()
        {
            return this.roomTypeRepository.FindAll();
        }

        public List<Room> ListRooms()
        {
            return this.roomRepository.FindAll();
        }

        public List<RatePlan> ListRatePlans()
        {
            return this.ratePlanRepository.FindAll();
        }

        public List<SeasonalRate> ListSeasonalRates()
        {
            return this.seasonalRateRepository.FindAll();
        }

        public List<Guest> ListGuests()
        {
            return this.guestRepository.FindAll();
        }
    }
}
