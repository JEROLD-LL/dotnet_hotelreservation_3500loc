using HotelReservation.Application.Availability;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Tests.TestSupport;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using Xunit;

namespace HotelReservation.Application.Tests.Availability;

public sealed class AvailabilityServiceTests
{
    private static readonly DateTime In = new(2025, 6, 10);
    private static readonly DateTime Out = new(2025, 6, 15);

    private readonly FakeRoomRepository _rooms = new();
    private readonly FakeReservationReadRepository _reservations = new();
    private readonly RecordingAuditLog _audit = new();
    private readonly AvailabilityService _service;

    public AvailabilityServiceTests()
    {
        _service = new AvailabilityService(_rooms, _reservations, _audit);
    }

    private static Room RoomOfType(long roomId, long typeId) =>
        new() { RoomId = roomId, RoomType = new RoomType { RoomTypeId = typeId }, RoomStatusCode = "AVAILABLE" };

    private static Reservation Booking(DateTime checkIn, DateTime checkOut) =>
        new() { CheckInDate = checkIn, CheckOutDate = checkOut, BookingStatusCode = "CONFIRMED" };

    [Fact]
    public void Constructor_NullDependency_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => new AvailabilityService(null!, _reservations, _audit));
        Assert.Throws<ArgumentNullException>(() => new AvailabilityService(_rooms, null!, _audit));
        Assert.Throws<ArgumentNullException>(() => new AvailabilityService(_rooms, _reservations, null!));
    }

    [Fact]
    public async Task CheckAvailability_NoReservations_ReturnsAllCandidateRooms()
    {
        _rooms.ByTypeResult.Add(RoomOfType(1, 7));
        _rooms.ByTypeResult.Add(RoomOfType(2, 7));
        _rooms.ByTypeResult.Add(RoomOfType(3, 8));

        var result = await _service.CheckAvailabilityAsync(7, In, Out, CancellationToken.None);

        Assert.Equal(new long[] { 1, 2 }, result.Select(r => r.RoomId));
    }

    [Fact]
    public async Task CheckAvailability_OnlyAvailableAndOccupiedRoomsAreCandidates()
    {
        await _service.CheckAvailabilityAsync(7, In, Out, CancellationToken.None);

        Assert.Equal(new[] { RoomStatus.AVAILABLE, RoomStatus.OCCUPIED }, _rooms.RequestedStatuses);
    }

    [Fact]
    public async Task CheckAvailability_OverlappingReservation_ExcludesThatRoom()
    {
        _rooms.ByTypeResult.Add(RoomOfType(1, 7));
        _rooms.ByTypeResult.Add(RoomOfType(2, 7));
        _reservations.ByRoom[1] = new List<Reservation> { Booking(new DateTime(2025, 6, 12), new DateTime(2025, 6, 14)) };

        var result = await _service.CheckAvailabilityAsync(7, In, Out, CancellationToken.None);

        Assert.Equal(new long[] { 2 }, result.Select(r => r.RoomId));
    }

    [Fact]
    public async Task CheckAvailability_BackToBackReservation_RoomStaysAvailable()
    {
        _rooms.ByTypeResult.Add(RoomOfType(1, 7));
        _reservations.ByRoom[1] = new List<Reservation> { Booking(new DateTime(2025, 6, 5), In) };

        var result = await _service.CheckAvailabilityAsync(7, In, Out, CancellationToken.None);

        Assert.Single(result);
    }

    [Fact]
    public async Task CheckAvailability_AllRoomsBooked_ReturnsEmpty()
    {
        _rooms.ByTypeResult.Add(RoomOfType(1, 7));
        _reservations.ByRoom[1] = new List<Reservation> { Booking(In, Out) };

        var result = await _service.CheckAvailabilityAsync(7, In, Out, CancellationToken.None);

        Assert.Empty(result);
    }

    [Fact]
    public async Task CheckAvailability_Success_AuditsWithFormattedDatesAndCount()
    {
        _rooms.ByTypeResult.Add(RoomOfType(1, 7));

        await _service.CheckAvailabilityAsync(7, In, Out, CancellationToken.None);

        Assert.Equal(new[] { "availability:7:2025-06-10:2025-06-15:1" }, _audit.Entries);
    }

    [Fact]
    public async Task CheckAvailability_InvalidDates_ThrowsWithoutQueryingOrAuditing()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.CheckAvailabilityAsync(7, Out, In, CancellationToken.None));

        Assert.Equal("check_out_date must be after check_in_date", ex.Message);
        Assert.Null(_rooms.RequestedStatuses);
        Assert.Empty(_audit.Entries);
    }

    [Fact]
    public void ValidateDates_SameDay_Throws()
    {
        Assert.Throws<ValidationException>(() => AvailabilityService.ValidateDates(In, In));
    }

    [Fact]
    public void ValidateDates_CheckOutAfterCheckIn_DoesNotThrow()
    {
        AvailabilityService.ValidateDates(In, Out);
    }
}
