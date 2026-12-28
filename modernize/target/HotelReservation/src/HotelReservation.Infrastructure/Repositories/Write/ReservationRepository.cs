// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Reservations;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using HotelReservation.Infrastructure.Persistence.Contexts;
using Microsoft.EntityFrameworkCore;

namespace HotelReservation.Infrastructure.Repositories.Write;

/// <summary>
/// EF Core persistence for reservations (migrated from legacy <c>ReservationRepository.LockOverlapping</c>
/// and <c>ReservationRepository.Save</c>).
/// </summary>
public sealed class ReservationRepository : IReservationWriteRepository
{
    // NEW CONSTANTS GO HERE

    private readonly HotelDbContext _dbContext;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the repository with the EF Core context.
    /// </summary>
    /// <param name="dbContext">EF Core context used for the overlap lock and the save.</param>
    public ReservationRepository(HotelDbContext dbContext)
    {
        _dbContext = dbContext ?? throw new ArgumentNullException(nameof(dbContext));
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<Reservation>> FindByRoomIdAndBookingStatusInAsync(
        long roomId,
        IList<BookingStatus> statuses,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(statuses);

        // Legacy: List<string> codes = Codes(statuses);
        List<string> codes = Codes(statuses);

        // Legacy: return this.db.Reservations
        //     .Where(r => r.RoomId == roomId && codes.Contains(r.BookingStatusCode))
        //     .ToList();
        // RoomId is reached through the Room navigation (same pattern as RoomRepository).
        List<Reservation> reservations = await _dbContext.Reservations
            .Where(r => r.Room.RoomId == roomId && codes.Contains(r.BookingStatusCode))
            .ToListAsync(cancellationToken);

        return reservations;
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<IReadOnlyList<Reservation>> LockOverlappingAsync(
        long roomId,
        DateTime checkInDate,
        DateTime checkOutDate,
        IReadOnlyList<BookingStatus> statuses,
        CancellationToken cancellationToken)
    {
        string inList = QuotedCodes(statuses);

        // Legacy SQL kept verbatim. Placeholders are converted from @p0/@p1/@p2 to EF positional {0}/{1}/{2}
        // with the same argument order: {0} = roomId, {1} = checkInDate.Date, {2} = checkOutDate.Date.
        string sql =
            "SELECT reservation_id AS ReservationId, guest_id AS GuestId, room_id AS RoomId, rate_plan_id AS RatePlanId, " +
            "check_in_date AS CheckInDate, check_out_date AS CheckOutDate, booking_status AS BookingStatusCode, " +
            "nightly_rate AS NightlyRate, total_amount AS TotalAmount, version AS Version " +
            "FROM dbo.Reservation WITH (UPDLOCK, ROWLOCK) " +
            "WHERE room_id = {0} " +
            "AND booking_status IN (" + inList + ") " +
            "AND check_in_date < {2} " +
            "AND check_out_date > {1}";

        List<Reservation> overlapping = await _dbContext.Reservations
            .FromSqlRaw(sql, roomId, checkInDate.Date, checkOutDate.Date)
            .ToListAsync(cancellationToken);

        return overlapping;
    }

    /// <inheritdoc />
    public async Task<Reservation> SaveAsync(Reservation entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        if (entity.ReservationId == 0)
        {
            _dbContext.Reservations.Add(entity);
        }
        else
        {
            // The entity may come from the Dapper read repository (detached). Attach it, keep the loaded
            // Version as the concurrency original value and mark it Modified so the changed booking status is written.
            int loadedVersion = entity.Version;
            _dbContext.Reservations.Attach(entity);
            _dbContext.Entry(entity).Property(r => r.Version).OriginalValue = loadedVersion;
            entity.Version = loadedVersion + 1;
            _dbContext.Entry(entity).State = EntityState.Modified;
        }

        await _dbContext.SaveChangesAsync(cancellationToken);
        return entity;
    }

    /// <summary>
    /// Maps each booking status to its persisted status code (legacy <c>ReservationRepository.Codes</c>).
    /// Used by EF Core LINQ filters that need a list of codes to match against <c>BookingStatusCode</c>.
    /// </summary>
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

    /// <summary>
    /// Builds the quoted, comma-separated list of status codes for the IN clause
    /// (legacy <c>ReservationRepository.QuotedCodes</c>; single quotes are doubled).
    /// </summary>
    private static string QuotedCodes(IReadOnlyList<BookingStatus> statuses)
    {
        List<string> parts = new List<string>();
        for (int i = 0; i < statuses.Count; i++)
        {
            parts.Add("'" + StatusCodec.Code(statuses[i]).Replace("'", "''") + "'");
        }

        return string.Join(",", parts.ToArray());
    }
}
