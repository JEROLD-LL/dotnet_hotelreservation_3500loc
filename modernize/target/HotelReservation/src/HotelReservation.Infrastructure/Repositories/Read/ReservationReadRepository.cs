// NEW IMPORTS WILL BE ADDED HERE
using Dapper;
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using HotelReservation.Infrastructure.Configuration;

namespace HotelReservation.Infrastructure.Repositories.Read;

/// <summary>
/// Dapper read repository for reservation lookups.
/// SELECT queries only; writes are handled by EF Core write repositories.
/// </summary>
public sealed class ReservationReadRepository : IReservationReadRepository
{
    /// <summary>
    /// Equivalent of legacy <c>db.Reservations.Where(r => r.RoomId == roomId &amp;&amp; codes.Contains(r.BookingStatusCode))</c>.
    /// The <c>@Codes</c> list is expanded by Dapper into the IN clause; an empty list matches no rows,
    /// the same result as <c>List.Contains</c> on an empty list.
    /// </summary>
    private const string FindByRoomIdAndBookingStatusInSql = """
        SELECT r.reservation_id AS ReservationId,
               r.check_in_date AS CheckInDate,
               r.check_out_date AS CheckOutDate,
               r.booking_status AS BookingStatusCode,
               r.nightly_rate AS NightlyRate,
               r.total_amount AS TotalAmount,
               r.version AS Version
        FROM dbo.Reservation AS r
        WHERE r.room_id = @RoomId
          AND r.booking_status IN @Codes;
        """;

    /// <summary>
    /// Equivalent of legacy <c>db.Reservations.Include("Guest").Include("Room").Include("Room.RoomType")
    /// .Include("RatePlan").OrderByDescending(r => r.ReservationId).ToList()</c>.
    /// LEFT JOINs keep every reservation row even when a related row is missing, matching EF Include behaviour.
    /// Rows are ordered by reservation_id descending, matching <c>OrderByDescending(r => r.ReservationId)</c>.
    /// </summary>
    private const string FindAllReservationsSql = """
        SELECT r.reservation_id AS ReservationId,
               r.check_in_date AS CheckInDate,
               r.check_out_date AS CheckOutDate,
               r.booking_status AS BookingStatusCode,
               r.nightly_rate AS NightlyRate,
               r.total_amount AS TotalAmount,
               r.version AS Version,
               g.guest_id AS GuestId,
               g.first_name AS FirstName,
               g.last_name AS LastName,
               g.email AS Email,
               g.phone AS Phone,
               g.address AS Address,
               rm.room_id AS RoomId,
               rm.room_number AS RoomNumber,
               rm.floor AS Floor,
               rm.room_status AS RoomStatusCode,
               rt.room_type_id AS RoomTypeId,
               rt.name AS Name,
               rt.description AS Description,
               rt.capacity AS Capacity,
               rt.base_rate AS BaseRate,
               rp.rate_plan_id AS RatePlanId,
               rp.room_type_id AS RoomTypeId,
               rp.name AS Name,
               rp.description AS Description,
               rp.discount_percentage AS DiscountPercentage
        FROM dbo.Reservation AS r
        LEFT JOIN dbo.Guest AS g ON g.guest_id = r.guest_id
        LEFT JOIN dbo.Room AS rm ON rm.room_id = r.room_id
        LEFT JOIN dbo.RoomType AS rt ON rt.room_type_id = rm.room_type_id
        LEFT JOIN dbo.RatePlan AS rp ON rp.rate_plan_id = r.rate_plan_id
        ORDER BY r.reservation_id DESC;
        """;

    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Equivalent of legacy <c>db.Reservations.Include("Guest").Include("Room").Include("Room.RoomType")
    /// .Include("RatePlan").FirstOrDefault(r => r.ReservationId == reservationId)</c>.
    /// LEFT JOINs keep the reservation row even when a related row is missing, matching EF Include behaviour.
    /// The reservation segment deliberately omits the guest, room and rate plan foreign key columns so that
    /// <c>splitOn</c> resolves each related segment on its own primary key column.
    /// </summary>
    private const string FindReservationByIdSql = """
        SELECT TOP (1)
               r.reservation_id AS ReservationId,
               r.check_in_date AS CheckInDate,
               r.check_out_date AS CheckOutDate,
               r.booking_status AS BookingStatusCode,
               r.nightly_rate AS NightlyRate,
               r.total_amount AS TotalAmount,
               r.version AS Version,
               g.guest_id AS GuestId,
               g.first_name AS FirstName,
               g.last_name AS LastName,
               g.email AS Email,
               g.phone AS Phone,
               g.address AS Address,
               rm.room_id AS RoomId,
               rm.room_number AS RoomNumber,
               rm.floor AS Floor,
               rm.room_status AS RoomStatusCode,
               rt.room_type_id AS RoomTypeId,
               rt.name AS Name,
               rt.description AS Description,
               rt.capacity AS Capacity,
               rt.base_rate AS BaseRate,
               rp.rate_plan_id AS RatePlanId,
               rp.room_type_id AS RoomTypeId,
               rp.name AS Name,
               rp.description AS Description,
               rp.discount_percentage AS DiscountPercentage
        FROM dbo.Reservation AS r
        LEFT JOIN dbo.Guest AS g ON g.guest_id = r.guest_id
        LEFT JOIN dbo.Room AS rm ON rm.room_id = r.room_id
        LEFT JOIN dbo.RoomType AS rt ON rt.room_type_id = rm.room_type_id
        LEFT JOIN dbo.RatePlan AS rp ON rp.rate_plan_id = r.rate_plan_id
        WHERE r.reservation_id = @ReservationId;
        """;

    // NEW ATTRIBUTES GO HERE

    private readonly IConnectionFactory _connectionFactory;

    /// <summary>
    /// Initializes the repository with the connection factory.
    /// </summary>
    /// <param name="connectionFactory">Factory that creates SQL Server connections.</param>
    public ReservationReadRepository(IConnectionFactory connectionFactory)
    {
        _connectionFactory = connectionFactory ?? throw new ArgumentNullException(nameof(connectionFactory));
    }

    /// <inheritdoc />
    public async Task<Reservation?> FindByIdAsync(long reservationId, CancellationToken cancellationToken)
    {
        var command = new CommandDefinition(
            FindReservationByIdSql,
            new { ReservationId = reservationId },
            cancellationToken: cancellationToken);

        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        var reservations = await connection.QueryAsync<Reservation, Guest, Room, RoomType, RatePlan, Reservation>(
            command,
            (reservation, guest, room, roomType, ratePlan) =>
            {
                // Equivalent of EF Include("Guest").
                if (guest is not null)
                {
                    reservation.Guest = guest;
                }

                // Equivalent of EF Include("Room") and Include("Room.RoomType").
                if (room is not null)
                {
                    if (roomType is not null)
                    {
                        room.RoomType = roomType;
                    }

                    reservation.Room = room;
                }

                // Equivalent of EF Include("RatePlan").
                if (ratePlan is not null)
                {
                    reservation.RatePlan = ratePlan;
                }

                return reservation;
            },
            splitOn: "GuestId,RoomId,RoomTypeId,RatePlanId");

        // Equivalent of FirstOrDefault(): the query is limited to one row by TOP (1).
        return reservations.FirstOrDefault();
    }

    /// <summary>
    /// Maps each booking status to its persisted status code.
    /// Equivalent of legacy <c>ReservationRepository.Codes(IList&lt;BookingStatus&gt;)</c>; used to build
    /// status filters for reservation queries.
    /// </summary>
    /// <param name="statuses">Booking statuses to convert.</param>
    /// <returns>Status codes in the same order as the supplied statuses.</returns>
    private static List<string> Codes(IList<BookingStatus> statuses)
    {
        List<string> codes = new List<string>();
        int i;
        for (i = 0; i < statuses.Count; i++)
        {
            codes.Add(StatusCodec.Code(statuses[i]));
        }
        return codes;
    }

    /// <inheritdoc />
    public async Task<List<Reservation>> FindByRoomIdAndBookingStatusInAsync(
        long roomId,
        IList<BookingStatus> statuses,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(statuses);

        // Legacy: List<string> codes = Codes(statuses);
        List<string> codes = Codes(statuses);

        var command = new CommandDefinition(
            FindByRoomIdAndBookingStatusInSql,
            new { RoomId = roomId, Codes = codes },
            cancellationToken: cancellationToken);

        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        // Legacy: return this.db.Reservations.Where(...).ToList();
        IEnumerable<Reservation> reservations = await connection.QueryAsync<Reservation>(command);
        return reservations.ToList();
    }

    /// <inheritdoc />
    public async Task<List<Reservation>> FindAllAsync(CancellationToken cancellationToken)
    {
        var command = new CommandDefinition(
            FindAllReservationsSql,
            cancellationToken: cancellationToken);

        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        // Legacy: return this.db.Reservations.Include(...)...OrderByDescending(r => r.ReservationId).ToList();
        var reservations = await connection.QueryAsync<Reservation, Guest, Room, RoomType, RatePlan, Reservation>(
            command,
            (reservation, guest, room, roomType, ratePlan) =>
            {
                // Equivalent of EF Include("Guest").
                if (guest is not null)
                {
                    reservation.Guest = guest;
                }

                // Equivalent of EF Include("Room") and Include("Room.RoomType").
                if (room is not null)
                {
                    if (roomType is not null)
                    {
                        room.RoomType = roomType;
                    }

                    reservation.Room = room;
                }

                // Equivalent of EF Include("RatePlan").
                if (ratePlan is not null)
                {
                    reservation.RatePlan = ratePlan;
                }

                return reservation;
            },
            splitOn: "GuestId,RoomId,RoomTypeId,RatePlanId");

        return reservations.ToList();
    }

    // NEW METHODS GO HERE
}
