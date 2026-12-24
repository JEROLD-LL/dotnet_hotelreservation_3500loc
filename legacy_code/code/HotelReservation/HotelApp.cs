using System;
using HotelReservation.Data;
using HotelReservation.Pdf;
using HotelReservation.Repositories;
using HotelReservation.Services;

namespace HotelReservation
{
    public class HotelApp : IDisposable
    {
        private readonly HotelDbContext db;
        private bool disposed;

        public HotelApp()
            : this(new HotelDbContext())
        {
        }

        public HotelApp(HotelDbContext db)
        {
            this.db = db;
            OperationAuditLog audit = new OperationAuditLog();
            RoomTypeRepository roomTypes = new RoomTypeRepository(db);
            RoomRepository rooms = new RoomRepository(db);
            RatePlanRepository ratePlans = new RatePlanRepository(db);
            SeasonalRateRepository seasonal = new SeasonalRateRepository(db);
            GuestRepository guests = new GuestRepository(db);
            UserRepository users = new UserRepository(db);
            ReservationRepository reservations = new ReservationRepository(db);
            InvoiceRepository invoices = new InvoiceRepository(db);
            InvoiceLineItemRepository lines = new InvoiceLineItemRepository(db);
            PaymentRepository payments = new PaymentRepository(db);
            this.Db = db;
            this.RoomTypes = roomTypes;
            this.Rooms = rooms;
            this.RatePlans = ratePlans;
            this.SeasonalRates = seasonal;
            this.Guests = guests;
            this.Users = users;
            this.Reservations = reservations;
            this.Invoices = invoices;
            this.InvoiceLines = lines;
            this.Payments = payments;
            this.AuditLog = audit;
            this.BusinessDate = new BusinessDateService();
            this.Auth = new AuthService(users);
            this.MasterData = new MasterDataService(roomTypes, rooms, ratePlans, seasonal, guests);
            this.Availability = new AvailabilityService(rooms, reservations, audit);
            this.Pricing = new PricingEngine(roomTypes, ratePlans, seasonal, audit);
            this.ReservationsSvc = new ReservationService(db, guests, rooms, ratePlans, reservations, this.Pricing, audit);
            this.Billing = new BillingService(db, reservations, invoices, payments, this.Pricing, this.BusinessDate, audit);
            this.CheckIn = new CheckInService(db, reservations, rooms, this.Billing, this.BusinessDate, audit);
            this.Workflow = new FrontDeskWorkflowFacade(
                this.Availability, this.Pricing, this.ReservationsSvc, this.CheckIn, this.Billing, invoices);
            this.Pdf = new InvoicePdfGenerator();
        }

        public HotelDbContext Db { get; private set; }
        public RoomTypeRepository RoomTypes { get; private set; }
        public RoomRepository Rooms { get; private set; }
        public RatePlanRepository RatePlans { get; private set; }
        public SeasonalRateRepository SeasonalRates { get; private set; }
        public GuestRepository Guests { get; private set; }
        public UserRepository Users { get; private set; }
        public ReservationRepository Reservations { get; private set; }
        public InvoiceRepository Invoices { get; private set; }
        public InvoiceLineItemRepository InvoiceLines { get; private set; }
        public PaymentRepository Payments { get; private set; }
        public OperationAuditLog AuditLog { get; private set; }
        public BusinessDateService BusinessDate { get; private set; }
        public AuthService Auth { get; private set; }
        public MasterDataService MasterData { get; private set; }
        public AvailabilityService Availability { get; private set; }
        public PricingEngine Pricing { get; private set; }
        public ReservationService ReservationsSvc { get; private set; }
        public BillingService Billing { get; private set; }
        public CheckInService CheckIn { get; private set; }
        public FrontDeskWorkflowFacade Workflow { get; private set; }
        public InvoicePdfGenerator Pdf { get; private set; }

        public void Dispose()
        {
            if (!this.disposed)
            {
                this.db.Dispose();
                this.disposed = true;
            }
        }
    }
}
