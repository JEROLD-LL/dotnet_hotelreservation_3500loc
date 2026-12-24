using System;
using System.Data.Entity;
using HotelReservation.Data;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Repositories;

namespace HotelReservation.Services
{
    public class CheckInService
    {
        private readonly HotelDbContext db;
        private readonly ReservationRepository reservationRepository;
        private readonly RoomRepository roomRepository;
        private readonly BillingService billingService;
        private readonly BusinessDateService businessDateService;
        private readonly OperationAuditLog auditLog;

        public CheckInService(
            HotelDbContext db,
            ReservationRepository reservationRepository,
            RoomRepository roomRepository,
            BillingService billingService,
            BusinessDateService businessDateService,
            OperationAuditLog auditLog)
        {
            this.db = db;
            this.reservationRepository = reservationRepository;
            this.roomRepository = roomRepository;
            this.billingService = billingService;
            this.businessDateService = businessDateService;
            this.auditLog = auditLog;
        }

        public Reservation ProcessCheckIn(long reservationId)
        {
            using (DbContextTransaction scope = LocalTx.Begin(this.db))
            {
                Reservation reservation = Load(reservationId);
                BookingStatus next = ReservationStateMachine.CheckIn(reservation.BookingStatus);
                Room room = reservation.Room;
                if (room.RoomStatus != RoomStatus.AVAILABLE)
                {
                    throw new InvalidStateException(
                        "processCheckIn requires Room.room_status AVAILABLE, found " + room.RoomStatus);
                }
                DateTime businessDate = this.businessDateService.Today();
                if (businessDate < reservation.CheckInDate || !(businessDate < reservation.CheckOutDate))
                {
                    throw new InvalidStateException(
                        "processCheckIn requires business_date in [check_in_date, check_out_date)");
                }
                reservation.BookingStatus = next;
                room.RoomStatus = RoomStatus.OCCUPIED;
                this.roomRepository.Save(room);
                Reservation saved = this.reservationRepository.Save(reservation);
                this.auditLog.CheckIn(reservationId);
                LocalTx.Complete(scope);
                return saved;
            }
        }

        public Invoice ProcessCheckOut(long reservationId)
        {
            using (DbContextTransaction scope = LocalTx.Begin(this.db))
            {
                Reservation reservation = Load(reservationId);
                reservation.BookingStatus = ReservationStateMachine.CheckOut(reservation.BookingStatus);
                Room room = reservation.Room;
                room.RoomStatus = RoomStatus.AVAILABLE;
                this.roomRepository.Save(room);
                this.reservationRepository.Save(reservation);
                Invoice invoice = this.billingService.GenerateInvoice(reservationId);
                this.auditLog.CheckOut(reservationId, invoice.InvoiceId);
                LocalTx.Complete(scope);
                return invoice;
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
}
