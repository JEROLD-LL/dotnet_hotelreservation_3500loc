using System;
using System.Collections.Generic;
using System.Data.Entity;
using HotelReservation.Data;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Repositories;

namespace HotelReservation.Services
{
    public class ReservationService
    {
        private readonly HotelDbContext db;
        private readonly GuestRepository guestRepository;
        private readonly RoomRepository roomRepository;
        private readonly RatePlanRepository ratePlanRepository;
        private readonly ReservationRepository reservationRepository;
        private readonly PricingEngine pricingEngine;
        private readonly OperationAuditLog auditLog;

        public ReservationService(
            HotelDbContext db,
            GuestRepository guestRepository,
            RoomRepository roomRepository,
            RatePlanRepository ratePlanRepository,
            ReservationRepository reservationRepository,
            PricingEngine pricingEngine,
            OperationAuditLog auditLog)
        {
            this.db = db;
            this.guestRepository = guestRepository;
            this.roomRepository = roomRepository;
            this.ratePlanRepository = ratePlanRepository;
            this.reservationRepository = reservationRepository;
            this.pricingEngine = pricingEngine;
            this.auditLog = auditLog;
        }

        public Reservation CreateReservation(long guestId, long roomId, long ratePlanId, DateTime checkInDate, DateTime checkOutDate)
        {
            AvailabilityService.ValidateDates(checkInDate, checkOutDate);
            using (DbContextTransaction scope = LocalTx.Begin(this.db))
            {
                Guest guest = this.guestRepository.FindById(guestId);
                if (guest == null)
                {
                    throw new ValidationException("Guest not found: " + guestId);
                }
                RatePlan ratePlan = this.ratePlanRepository.FindById(ratePlanId);
                if (ratePlan == null)
                {
                    throw new ValidationException("RatePlan not found: " + ratePlanId);
                }
                Room room = this.roomRepository.LockById(roomId);
                if (room == null)
                {
                    throw new ValidationException("Room not found: " + roomId);
                }
                if (room.RoomStatus == RoomStatus.MAINTENANCE || room.RoomStatus == RoomStatus.OUT_OF_SERVICE)
                {
                    throw new ValidationException("Room is " + room.RoomStatus + " and cannot be booked");
                }
                if (room.RoomTypeId != ratePlan.RoomTypeId)
                {
                    throw new ValidationException("RatePlan does not apply to this Room.room_type_id");
                }
                List<BookingStatus> active = new List<BookingStatus>();
                active.Add(BookingStatus.PENDING);
                active.Add(BookingStatus.CONFIRMED);
                active.Add(BookingStatus.CHECKED_IN);
                List<Reservation> overlapping = this.reservationRepository.LockOverlapping(
                    roomId, checkInDate.Date, checkOutDate.Date, active);
                if (overlapping.Count > 0)
                {
                    throw new ValidationException("DoubleBooking: overlapping active Reservation for room_id " + roomId);
                }
                PricingBreakdown price = this.pricingEngine.CalculateReservationPrice(
                    room.RoomTypeId, ratePlanId, checkInDate.Date, checkOutDate.Date);
                Reservation reservation = new Reservation();
                reservation.Guest = guest;
                reservation.GuestId = guest.GuestId;
                reservation.Room = room;
                reservation.RoomId = room.RoomId;
                reservation.RatePlan = ratePlan;
                reservation.RatePlanId = ratePlan.RatePlanId;
                reservation.CheckInDate = checkInDate.Date;
                reservation.CheckOutDate = checkOutDate.Date;
                reservation.BookingStatus = BookingStatus.PENDING;
                reservation.NightlyRate = price.NightlyRate;
                reservation.TotalAmount = price.TotalAmount;
                reservation.Version = 1;
                Reservation saved = this.reservationRepository.Save(reservation);
                this.auditLog.CreateReservation(saved.ReservationId, roomId);
                LocalTx.Complete(scope);
                return saved;
            }
        }

        public Reservation ConfirmReservation(long reservationId)
        {
            using (DbContextTransaction scope = LocalTx.Begin(this.db))
            {
                Reservation reservation = Load(reservationId);
                reservation.BookingStatus = ReservationStateMachine.Confirm(reservation.BookingStatus);
                Reservation saved = this.reservationRepository.Save(reservation);
                this.auditLog.Confirm(reservationId);
                LocalTx.Complete(scope);
                return saved;
            }
        }

        public Reservation CancelReservation(long reservationId)
        {
            using (DbContextTransaction scope = LocalTx.Begin(this.db))
            {
                Reservation reservation = Load(reservationId);
                reservation.BookingStatus = ReservationStateMachine.Cancel(reservation.BookingStatus);
                Reservation saved = this.reservationRepository.Save(reservation);
                this.auditLog.Cancel(reservationId);
                LocalTx.Complete(scope);
                return saved;
            }
        }

        private Reservation Load(long reservationId)
        {
            Reservation reservation = this.reservationRepository.FindById(reservationId);
            if (reservation == null)
            {
                throw new ValidationException("Reservation not found: " + reservationId);
            }
            return reservation;
        }
    }

    internal static class LocalTx
    {
        public static DbContextTransaction Begin(HotelDbContext db)
        {
            if (db.Database.CurrentTransaction != null)
            {
                return null;
            }
            return db.Database.BeginTransaction();
        }

        public static void Complete(DbContextTransaction scope)
        {
            if (scope != null)
            {
                scope.Commit();
            }
        }
    }
}
