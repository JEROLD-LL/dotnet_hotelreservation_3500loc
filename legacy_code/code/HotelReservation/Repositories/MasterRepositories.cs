using System;
using System.Collections.Generic;
using System.Data.Entity;
using System.Linq;
using HotelReservation.Data;
using HotelReservation.Domain;

namespace HotelReservation.Repositories
{
    public class RoomTypeRepository
    {
        private readonly HotelDbContext db;

        public RoomTypeRepository(HotelDbContext db)
        {
            this.db = db;
        }

        public RoomType FindById(long roomTypeId)
        {
            return this.db.RoomTypes.Find(roomTypeId);
        }

        public List<RoomType> FindAll()
        {
            return this.db.RoomTypes.OrderBy(t => t.RoomTypeId).ToList();
        }

        public long Count()
        {
            return this.db.RoomTypes.Count();
        }

        public RoomType Save(RoomType entity)
        {
            if (entity.RoomTypeId == 0)
            {
                this.db.RoomTypes.Add(entity);
            }
            this.db.SaveChanges();
            return entity;
        }
    }

    public class RoomRepository
    {
        private readonly HotelDbContext db;

        public RoomRepository(HotelDbContext db)
        {
            this.db = db;
        }

        public Room FindById(long roomId)
        {
            return this.db.Rooms.Include("RoomType").FirstOrDefault(r => r.RoomId == roomId);
        }

        public List<Room> FindAll()
        {
            return this.db.Rooms.Include("RoomType").OrderBy(r => r.RoomNumber).ToList();
        }

        public List<Room> FindByRoomTypeIdAndRoomStatusIn(long roomTypeId, IList<RoomStatus> statuses)
        {
            List<string> codes = new List<string>();
            int i;
            for (i = 0; i < statuses.Count; i++)
            {
                codes.Add(StatusCodec.Code(statuses[i]));
            }
            return this.db.Rooms.Include("RoomType")
                .Where(r => r.RoomTypeId == roomTypeId && codes.Contains(r.RoomStatusCode))
                .OrderBy(r => r.RoomNumber)
                .ToList();
        }

        public Room LockById(long roomId)
        {
            this.db.Database.SqlQuery<long>(
                "SELECT room_id FROM dbo.Room WITH (UPDLOCK, ROWLOCK) WHERE room_id = @p0",
                roomId).ToList();
            return FindById(roomId);
        }

        public Room Save(Room entity)
        {
            if (entity.RoomId == 0)
            {
                this.db.Rooms.Add(entity);
            }
            this.db.SaveChanges();
            return entity;
        }
    }

    public class RatePlanRepository
    {
        private readonly HotelDbContext db;

        public RatePlanRepository(HotelDbContext db)
        {
            this.db = db;
        }

        public RatePlan FindById(long ratePlanId)
        {
            return this.db.RatePlans.Include("RoomType").FirstOrDefault(p => p.RatePlanId == ratePlanId);
        }

        public List<RatePlan> FindAll()
        {
            return this.db.RatePlans.Include("RoomType").OrderBy(p => p.RatePlanId).ToList();
        }

        public List<RatePlan> FindByRoomTypeId(long roomTypeId)
        {
            return this.db.RatePlans.Include("RoomType")
                .Where(p => p.RoomTypeId == roomTypeId)
                .OrderBy(p => p.RatePlanId)
                .ToList();
        }

        public RatePlan Save(RatePlan entity)
        {
            if (entity.RatePlanId == 0)
            {
                this.db.RatePlans.Add(entity);
            }
            this.db.SaveChanges();
            return entity;
        }
    }

    public class SeasonalRateRepository
    {
        private readonly HotelDbContext db;

        public SeasonalRateRepository(HotelDbContext db)
        {
            this.db = db;
        }

        public SeasonalRate FindById(long seasonalRateId)
        {
            return this.db.SeasonalRates.Include("RoomType").FirstOrDefault(s => s.SeasonalRateId == seasonalRateId);
        }

        public List<SeasonalRate> FindAll()
        {
            return this.db.SeasonalRates.Include("RoomType").OrderBy(s => s.StartDate).ToList();
        }

        public List<SeasonalRate> FindByRoomTypeId(long roomTypeId)
        {
            return this.db.SeasonalRates.Include("RoomType")
                .Where(s => s.RoomTypeId == roomTypeId)
                .OrderBy(s => s.StartDate)
                .ToList();
        }

        public SeasonalRate Save(SeasonalRate entity)
        {
            if (entity.SeasonalRateId == 0)
            {
                this.db.SeasonalRates.Add(entity);
            }
            this.db.SaveChanges();
            return entity;
        }
    }

    public class GuestRepository
    {
        private readonly HotelDbContext db;

        public GuestRepository(HotelDbContext db)
        {
            this.db = db;
        }

        public Guest FindById(long guestId)
        {
            return this.db.Guests.Find(guestId);
        }

        public List<Guest> FindAll()
        {
            return this.db.Guests.OrderBy(g => g.LastName).ThenBy(g => g.FirstName).ToList();
        }

        public Guest Save(Guest entity)
        {
            if (entity.GuestId == 0)
            {
                this.db.Guests.Add(entity);
            }
            this.db.SaveChanges();
            return entity;
        }
    }

    public class UserRepository
    {
        private readonly HotelDbContext db;

        public UserRepository(HotelDbContext db)
        {
            this.db = db;
        }

        public User FindById(long userId)
        {
            return this.db.Users.Find(userId);
        }

        public User FindByUsername(string username)
        {
            return this.db.Users.FirstOrDefault(u => u.Username == username);
        }

        public List<User> FindAll()
        {
            return this.db.Users.OrderBy(u => u.Username).ToList();
        }

        public long Count()
        {
            return this.db.Users.Count();
        }

        public User Save(User entity)
        {
            if (entity.UserId == 0)
            {
                this.db.Users.Add(entity);
            }
            this.db.SaveChanges();
            return entity;
        }
    }
}
