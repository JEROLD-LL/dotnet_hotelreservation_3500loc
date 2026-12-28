using HotelReservation.Application.Exceptions;
using HotelReservation.Application.MasterData;
using HotelReservation.Application.Tests.TestSupport;
using HotelReservation.Domain.Entities;
using Xunit;

namespace HotelReservation.Application.Tests.MasterData;

public sealed class MasterDataServiceTests
{
    private readonly FakePricingReadRepository _pricing = new();
    private readonly FakeSeasonalRateRepository _seasonal = new();
    private readonly FakeRoomTypeRepository _roomTypes = new();
    private readonly FakeRoomRepository _rooms = new();
    private readonly FakeRatePlanRepository _ratePlans = new();
    private readonly FakeGuestRepository _guests = new();
    private readonly MasterDataService _service;

    public MasterDataServiceTests()
    {
        _service = new MasterDataService(_pricing, _seasonal, _roomTypes, _rooms, _ratePlans, _guests);
        _roomTypes.Store[2] = new RoomType { RoomTypeId = 2, Name = "Suite", Capacity = 4, BaseRate = 200m };
    }

    [Fact]
    public void Constructor_NullDependency_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => new MasterDataService(null!, _seasonal, _roomTypes, _rooms, _ratePlans, _guests));
        Assert.Throws<ArgumentNullException>(() => new MasterDataService(_pricing, _seasonal, _roomTypes, _rooms, _ratePlans, null!));
    }

    // ---- listing (seasonal rates / room types)

    [Fact]
    public async Task ListSeasonalRates_ReturnsRepositoryRowsInOrder()
    {
        var first = Season(1, 2, "2025-07-01", "2025-07-31");
        var second = Season(2, 2, "2025-09-01", "2025-09-30");
        _pricing.SeasonalRates.Add(first);
        _pricing.SeasonalRates.Add(second);

        var result = await _service.ListSeasonalRatesAsync(CancellationToken.None);

        Assert.Equal(2, result.Count);
        Assert.Same(first, result[0]);
        Assert.Same(second, result[1]);
    }

    [Fact]
    public async Task ListSeasonalRates_NoRows_ReturnsEmpty()
    {
        var result = await _service.ListSeasonalRatesAsync(CancellationToken.None);

        Assert.Empty(result);
    }

    [Fact]
    public async Task ListRoomTypes_MapsEveryRoomTypeToDtoInRepositoryOrder()
    {
        _roomTypes.Store[1] = new RoomType { RoomTypeId = 1, Name = "Single", Description = "Small", Capacity = 1, BaseRate = 80m };

        var result = await _service.ListRoomTypesAsync(CancellationToken.None);

        Assert.Equal(2, result.Count);
        Assert.Equal(new HotelReservation.Application.DTOs.RoomTypeDto(1, "Single", "Small", 1, 80m), result[0]);
        Assert.Equal(2, result[1].RoomTypeId);
        Assert.Equal("Suite", result[1].Name);
        Assert.Equal(4, result[1].Capacity);
        Assert.Equal(200m, result[1].BaseRate);
    }

    [Fact]
    public async Task ListRatePlans_MapsEveryRatePlanWithRoomTypeInIdOrder()
    {
        var suite = _roomTypes.Store[2];
        _ratePlans.Store[9] = new RatePlan { RatePlanId = 9, RoomTypeId = 2, RoomType = suite, Name = "Promo", Description = "Summer", DiscountPercentage = 12.5m };
        _ratePlans.Store[3] = new RatePlan { RatePlanId = 3, RoomTypeId = 2, RoomType = suite, Name = "Early", Description = "Bird", DiscountPercentage = 10m };

        var result = await _service.ListRatePlansAsync(CancellationToken.None);

        Assert.Equal(2, result.Count);
        Assert.Equal(new[] { 3L, 9L }, result.Select(p => p.RatePlanId));
        Assert.Equal(
            new HotelReservation.Application.DTOs.RatePlanDto(
                3, 2, "Early", "Bird", 10m, new HotelReservation.Application.DTOs.RoomTypeDto(2, "Suite", string.Empty, 4, 200m)),
            result[0] with { RoomType = result[0].RoomType with { Description = string.Empty } });
        Assert.Equal("Suite", result[1].RoomType.Name);
        Assert.Equal(12.5m, result[1].DiscountPercentage);
    }

    [Fact]
    public async Task ListRatePlans_NoRows_ReturnsEmpty()
    {
        var result = await _service.ListRatePlansAsync(CancellationToken.None);

        Assert.Empty(result);
    }

    [Fact]
    public async Task ListRoomTypes_NoRows_ReturnsEmpty()
    {
        _roomTypes.Store.Clear();

        var result = await _service.ListRoomTypesAsync(CancellationToken.None);

        Assert.Empty(result);
    }

    [Fact]
    public async Task ListGuests_MapsEveryGuestToDtoInRepositoryOrder()
    {
        _guests.Store[2] = new Guest { GuestId = 2, FirstName = "Grace", LastName = "Hopper", Email = "g@x.com", Phone = "222", Address = "Navy" };
        _guests.Store[1] = new Guest { GuestId = 1, FirstName = "Ada", LastName = "Lovelace", Email = "a@x.com", Phone = "111", Address = "Main" };

        var result = await _service.ListGuestsAsync(CancellationToken.None);

        Assert.Equal(2, result.Count);
        Assert.Equal(new HotelReservation.Application.DTOs.GuestDto(1, "Ada", "Lovelace", "a@x.com", "111", "Main"), result[0]);
        Assert.Equal(new HotelReservation.Application.DTOs.GuestDto(2, "Grace", "Hopper", "g@x.com", "222", "Navy"), result[1]);
    }

    [Fact]
    public async Task ListGuests_NoRows_ReturnsEmpty()
    {
        var result = await _service.ListGuestsAsync(CancellationToken.None);

        Assert.Empty(result);
    }

    [Fact]
    public async Task ListGuests_RepositoryFails_Propagates()
    {
        var service = new MasterDataService(_pricing, _seasonal, _roomTypes, _rooms, _ratePlans, new ThrowingGuestRepository());

        await Assert.ThrowsAsync<InvalidOperationException>(() => service.ListGuestsAsync(CancellationToken.None));
    }

    [Fact]
    public async Task ListRooms_MapsEveryRoomToDtoInRepositoryOrder()
    {
        var suite = _roomTypes.Store[2];
        _rooms.Store[2] = new Room { RoomId = 2, RoomNumber = "202", Floor = 2, RoomStatusCode = "OCCUPIED", RoomType = suite };
        _rooms.Store[1] = new Room { RoomId = 1, RoomNumber = "101", Floor = 1, RoomStatusCode = "AVAILABLE", RoomType = suite };

        var result = await _service.ListRoomsAsync(CancellationToken.None);

        Assert.Equal(2, result.Count);
        Assert.Equal(new HotelReservation.Application.DTOs.RoomDto(1, "101", 1, HotelReservation.Domain.Enums.RoomStatus.AVAILABLE), result[0]);
        Assert.Equal(new HotelReservation.Application.DTOs.RoomDto(2, "202", 2, HotelReservation.Domain.Enums.RoomStatus.OCCUPIED), result[1]);
    }

    [Fact]
    public async Task ListRooms_NoRows_ReturnsEmpty()
    {
        var result = await _service.ListRoomsAsync(CancellationToken.None);

        Assert.Empty(result);
    }

    [Fact]
    public async Task ListRooms_UnknownStatusCode_Throws()
    {
        _rooms.Store[1] = new Room { RoomId = 1, RoomNumber = "101", RoomStatusCode = "BOGUS", RoomType = _roomTypes.Store[2] };

        await Assert.ThrowsAnyAsync<ArgumentException>(() => _service.ListRoomsAsync(CancellationToken.None));
    }

    [Fact]
    public async Task ListRoomsWithRoomType_ReturnsRepositoryEntitiesWithRoomTypeInOrder()
    {
        var suite = _roomTypes.Store[2];
        var second = new Room { RoomId = 2, RoomNumber = "202", RoomStatusCode = "AVAILABLE", RoomType = suite };
        var first = new Room { RoomId = 1, RoomNumber = "101", RoomStatusCode = "AVAILABLE", RoomType = suite };
        _rooms.Store[2] = second;
        _rooms.Store[1] = first;

        var result = await _service.ListRoomsWithRoomTypeAsync(CancellationToken.None);

        Assert.Equal(2, result.Count);
        Assert.Same(first, result[0]);
        Assert.Same(second, result[1]);
        Assert.Same(suite, result[0].RoomType);
    }

    [Fact]
    public async Task ListRoomsWithRoomType_NoRows_ReturnsEmpty()
    {
        var result = await _service.ListRoomsWithRoomTypeAsync(CancellationToken.None);

        Assert.Empty(result);
    }

    [Fact]
    public async Task ListRooms_RepositoryFails_Propagates()
    {
        var service = new MasterDataService(_pricing, _seasonal, _roomTypes, new ThrowingRoomRepository(), _ratePlans, _guests);

        await Assert.ThrowsAsync<InvalidOperationException>(() => service.ListRoomsAsync(CancellationToken.None));
        await Assert.ThrowsAsync<InvalidOperationException>(() => service.ListRoomsWithRoomTypeAsync(CancellationToken.None));
    }

    private sealed class ThrowingRoomRepository : IRoomRepository
    {
        public Task<Room?> FindByIdAsync(long roomId, CancellationToken cancellationToken) => throw new InvalidOperationException("db");

        public Task<Room?> LockByIdAsync(long roomId, CancellationToken cancellationToken) => throw new InvalidOperationException("db");

        public Task<List<Room>> FindAllAsync(CancellationToken cancellationToken) => throw new InvalidOperationException("db");

        public Task<Room> SaveAsync(Room entity, CancellationToken cancellationToken) => throw new InvalidOperationException("db");

        public Task<IReadOnlyList<Room>> FindByRoomTypeIdAndRoomStatusInAsync(
            long roomTypeId, IList<HotelReservation.Domain.Enums.RoomStatus> statuses, CancellationToken cancellationToken) =>
            throw new InvalidOperationException("db");
    }

    private sealed class ThrowingGuestRepository : IGuestRepository
    {
        public Task<Guest?> FindByIdAsync(long guestId, CancellationToken cancellationToken) => throw new InvalidOperationException("db");

        public Task<List<Guest>> FindAllAsync(CancellationToken cancellationToken) => throw new InvalidOperationException("db");

        public Task<Guest> SaveAsync(Guest entity, CancellationToken cancellationToken) => throw new InvalidOperationException("db");
    }

    // ---- seasonal rates

    private static SeasonalRate Season(long id, long typeId, string start, string end, decimal multiplier = 1.2m) => new()
    {
        SeasonalRateId = id, RoomTypeId = typeId, StartDate = DateTime.Parse(start), EndDate = DateTime.Parse(end), RateMultiplier = multiplier,
    };

    [Fact]
    public async Task SaveSeasonalRate_ValidNonOverlapping_Saves()
    {
        _pricing.SeasonalRates.Add(Season(1, 2, "2025-07-01", "2025-07-31"));
        var entity = Season(0, 2, "2025-08-01", "2025-08-31");

        var saved = await _service.SaveSeasonalRateAsync(entity, CancellationToken.None);

        Assert.Same(entity, saved);
        Assert.Same(entity, _seasonal.Saved);
    }

    [Fact]
    public async Task SaveSeasonalRate_EndBeforeStart_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveSeasonalRateAsync(Season(0, 2, "2025-08-10", "2025-08-09"), CancellationToken.None));

        Assert.Equal("end_date must be on or after start_date", ex.Message);
    }

    [Fact]
    public async Task SaveSeasonalRate_SingleDayWindow_IsAllowed()
    {
        var saved = await _service.SaveSeasonalRateAsync(Season(0, 2, "2025-08-10", "2025-08-10"), CancellationToken.None);

        Assert.NotNull(saved);
    }

    [Theory]
    [InlineData("0")]
    [InlineData("-1")]
    public async Task SaveSeasonalRate_NonPositiveMultiplier_Throws(string multiplier)
    {
        var entity = Season(0, 2, "2025-08-01", "2025-08-31", decimal.Parse(multiplier));

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.SaveSeasonalRateAsync(entity, CancellationToken.None));

        Assert.Equal("rate_multiplier must be > 0", ex.Message);
    }

    [Fact]
    public async Task SaveSeasonalRate_OverlapsOtherWindowOfSameRoomType_Throws()
    {
        _pricing.SeasonalRates.Add(Season(1, 2, "2025-07-01", "2025-07-31"));

        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveSeasonalRateAsync(Season(0, 2, "2025-07-31", "2025-08-15"), CancellationToken.None));

        Assert.Equal("SeasonalRate windows for the same room_type_id must not overlap", ex.Message);
        Assert.Null(_seasonal.Saved);
    }

    [Fact]
    public async Task SaveSeasonalRate_SameDatesOnDifferentRoomType_IsAllowed()
    {
        _pricing.SeasonalRates.Add(Season(1, 3, "2025-07-01", "2025-07-31"));

        var saved = await _service.SaveSeasonalRateAsync(Season(0, 2, "2025-07-01", "2025-07-31"), CancellationToken.None);

        Assert.NotNull(saved);
    }

    [Fact]
    public async Task SaveSeasonalRate_UpdatingExistingWindow_IgnoresItself()
    {
        _pricing.SeasonalRates.Add(Season(1, 2, "2025-07-01", "2025-07-31"));

        var saved = await _service.SaveSeasonalRateAsync(Season(1, 2, "2025-07-05", "2025-07-25"), CancellationToken.None);

        Assert.NotNull(saved);
    }

    [Fact]
    public async Task SaveSeasonalRate_Null_Throws()
    {
        await Assert.ThrowsAsync<ArgumentNullException>(() => _service.SaveSeasonalRateAsync(null!, CancellationToken.None));
    }

    [Fact]
    public async Task SaveSeasonalRateFromCommand_New_AttachesRoomTypeAndReportsIsNew()
    {
        var command = new SaveSeasonalRateCommand(null, 2, new DateTime(2025, 8, 1), new DateTime(2025, 8, 31), 1.3m);

        var (rate, isNew) = await _service.SaveSeasonalRateFromCommandAsync(command, CancellationToken.None);

        Assert.True(isNew);
        Assert.Equal(2, rate.RoomTypeId);
        Assert.Same(_roomTypes.Store[2], rate.RoomType);
        Assert.Equal(1.3m, rate.RateMultiplier);
        Assert.Equal(new DateTime(2025, 8, 1), rate.StartDate);
    }

    [Fact]
    public async Task SaveSeasonalRateFromCommand_Existing_UpdatesAndIsNotNew()
    {
        _seasonal.Store[9] = Season(9, 2, "2025-07-01", "2025-07-31");
        _pricing.SeasonalRates.Add(_seasonal.Store[9]);
        var command = new SaveSeasonalRateCommand(9, 2, new DateTime(2025, 7, 5), new DateTime(2025, 7, 20), 2m);

        var (rate, isNew) = await _service.SaveSeasonalRateFromCommandAsync(command, CancellationToken.None);

        Assert.False(isNew);
        Assert.Equal(2m, rate.RateMultiplier);
        Assert.Equal(new DateTime(2025, 7, 20), rate.EndDate);
    }

    [Fact]
    public async Task SaveSeasonalRateFromCommand_UnknownId_FallsBackToNewRecord()
    {
        var command = new SaveSeasonalRateCommand(404, 2, new DateTime(2025, 8, 1), new DateTime(2025, 8, 31), 1.1m);

        var (_, isNew) = await _service.SaveSeasonalRateFromCommandAsync(command, CancellationToken.None);

        Assert.True(isNew);
    }

    [Fact]
    public async Task SaveSeasonalRateFromCommand_UnknownRoomType_Throws()
    {
        var command = new SaveSeasonalRateCommand(null, 404, new DateTime(2025, 8, 1), new DateTime(2025, 8, 31), 1.1m);

        var ex = await Assert.ThrowsAsync<ValidationException>(() => _service.SaveSeasonalRateFromCommandAsync(command, CancellationToken.None));

        Assert.Equal("RoomType not found", ex.Message);
    }

    // ---- room types

    [Fact]
    public async Task SaveRoomType_Valid_Saves()
    {
        var saved = await _service.SaveRoomTypeAsync(new RoomType { Capacity = 1, BaseRate = 0m }, CancellationToken.None);

        Assert.Equal(500, saved.RoomTypeId);
    }

    [Fact]
    public async Task SaveRoomType_ZeroCapacity_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveRoomTypeAsync(new RoomType { Capacity = 0, BaseRate = 10m }, CancellationToken.None));

        Assert.Equal("capacity must be at least 1", ex.Message);
    }

    [Fact]
    public async Task SaveRoomType_NegativeBaseRate_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveRoomTypeAsync(new RoomType { Capacity = 2, BaseRate = -1m }, CancellationToken.None));

        Assert.Equal("base_rate must be >= 0", ex.Message);
        Assert.Null(_roomTypes.Saved);
    }

    [Fact]
    public async Task SaveRoomTypeFromCommand_New_CreatesAndReportsIsNew()
    {
        var (roomType, isNew) = await _service.SaveRoomTypeFromCommandAsync(
            new SaveRoomTypeCommand(null, "Deluxe", "Nice", 3, 150m), CancellationToken.None);

        Assert.True(isNew);
        Assert.Equal(("Deluxe", "Nice", 3, 150m), (roomType.Name, roomType.Description, roomType.Capacity, roomType.BaseRate));
    }

    [Fact]
    public async Task SaveRoomTypeFromCommand_Existing_UpdatesFields()
    {
        var (roomType, isNew) = await _service.SaveRoomTypeFromCommandAsync(
            new SaveRoomTypeCommand(2, "Suite+", "Better", 5, 260m), CancellationToken.None);

        Assert.False(isNew);
        Assert.Same(_roomTypes.Store[2], roomType);
        Assert.Equal("Suite+", roomType.Name);
        Assert.Equal(5, roomType.Capacity);
    }

    [Fact]
    public async Task SaveRoomTypeFromCommand_InvalidCapacity_Throws()
    {
        await Assert.ThrowsAsync<ValidationException>(() => _service.SaveRoomTypeFromCommandAsync(
            new SaveRoomTypeCommand(null, "X", "Y", 0, 1m), CancellationToken.None));
    }

    // ---- rooms

    [Fact]
    public async Task SaveRoom_NoStatus_DefaultsToAvailable()
    {
        var room = new Room { RoomNumber = "101" };

        await _service.SaveRoomAsync(room, CancellationToken.None);

        Assert.Equal("AVAILABLE", room.RoomStatusCode);
    }

    [Fact]
    public async Task SaveRoom_WithStatus_KeepsStatus()
    {
        var room = new Room { RoomStatusCode = "MAINTENANCE" };

        await _service.SaveRoomAsync(room, CancellationToken.None);

        Assert.Equal("MAINTENANCE", room.RoomStatusCode);
    }

    [Fact]
    public async Task SaveRoomFromCommand_New_PopulatesRoom()
    {
        var saved = await _service.SaveRoomFromCommandAsync(new SaveRoomCommand(null, 2, "205", "2", "OCCUPIED"), CancellationToken.None);

        Assert.Equal("205", saved.RoomNumber);
        Assert.Equal(2, saved.Floor);
        Assert.Equal("OCCUPIED", saved.RoomStatusCode);
        Assert.Same(_roomTypes.Store[2], saved.RoomType);
    }

    [Fact]
    public async Task SaveRoomFromCommand_Existing_UpdatesSameInstance()
    {
        var existing = new Room { RoomId = 8, RoomNumber = "old" };
        _rooms.Store[8] = existing;

        var saved = await _service.SaveRoomFromCommandAsync(new SaveRoomCommand(8, 2, "new", "3", "AVAILABLE"), CancellationToken.None);

        Assert.Same(existing, saved);
        Assert.Equal("new", saved.RoomNumber);
    }

    [Fact]
    public async Task SaveRoomFromCommand_MissingRoomType_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveRoomFromCommandAsync(new SaveRoomCommand(null, null, "1", "1", "AVAILABLE"), CancellationToken.None));

        Assert.Equal("room_type_id must be a numeric identifier", ex.Message);
    }

    [Fact]
    public async Task SaveRoomFromCommand_UnknownRoomType_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveRoomFromCommandAsync(new SaveRoomCommand(null, 404, "1", "1", "AVAILABLE"), CancellationToken.None));

        Assert.Equal("RoomType not found", ex.Message);
    }

    [Theory]
    [InlineData("abc")]
    [InlineData("")]
    [InlineData(null)]
    [InlineData("1.5")]
    public async Task SaveRoomFromCommand_NonIntegerFloor_Throws(string? floor)
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveRoomFromCommandAsync(new SaveRoomCommand(null, 2, "1", floor, "AVAILABLE"), CancellationToken.None));

        Assert.Equal("floor must be an integer", ex.Message);
    }

    [Theory]
    [InlineData(null, "room_status is required")]
    [InlineData("", "room_status is required")]
    public async Task SaveRoomFromCommand_MissingStatus_ThrowsValidationWithRequiredMessage(string? status, string message)
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveRoomFromCommandAsync(new SaveRoomCommand(null, 2, "1", "1", status), CancellationToken.None));

        Assert.Equal(message, ex.Message);
    }

    [Fact]
    public async Task SaveRoomFromCommand_UnknownStatus_ThrowsValidation()
    {
        await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveRoomFromCommandAsync(new SaveRoomCommand(null, 2, "1", "1", "BROKEN"), CancellationToken.None));
    }

    // ---- guests

    [Fact]
    public async Task SaveGuest_InvalidEmail_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveGuestAsync(new Guest { Email = "nope" }, CancellationToken.None));

        Assert.Equal("email is required", ex.Message);
        Assert.Null(_guests.Saved);
    }

    [Fact]
    public async Task SaveGuest_ValidEmail_Saves()
    {
        var saved = await _service.SaveGuestAsync(new Guest { Email = "a@b.c" }, CancellationToken.None);

        Assert.Equal(100, saved.GuestId);
    }

    [Fact]
    public async Task SaveGuestFromCommand_New_ReportsIsNew()
    {
        var (guest, isNew) = await _service.SaveGuestFromCommandAsync(
            new SaveGuestCommand(null, "Ada", "Lovelace", "ada@x.com", "123", "Addr"), CancellationToken.None);

        Assert.True(isNew);
        Assert.Equal(("Ada", "Lovelace", "ada@x.com", "123", "Addr"),
            (guest.FirstName, guest.LastName, guest.Email, guest.Phone, guest.Address));
    }

    [Fact]
    public async Task SaveGuestFromCommand_Existing_UpdatesAndIsNotNew()
    {
        _guests.Store[7] = new Guest { GuestId = 7, FirstName = "Old", Email = "old@x.com" };

        var (guest, isNew) = await _service.SaveGuestFromCommandAsync(
            new SaveGuestCommand(7, "New", "Name", "new@x.com", "1", "A"), CancellationToken.None);

        Assert.False(isNew);
        Assert.Same(_guests.Store[7], guest);
        Assert.Equal("New", guest.FirstName);
    }

    [Fact]
    public async Task SaveGuestFromCommand_UnknownId_TreatedAsNew()
    {
        var (_, isNew) = await _service.SaveGuestFromCommandAsync(
            new SaveGuestCommand(404, "A", "B", "a@b.c", "1", "A"), CancellationToken.None);

        Assert.True(isNew);
    }

    [Fact]
    public async Task SaveGuestFromCommand_MissingEmail_Throws()
    {
        await Assert.ThrowsAsync<ValidationException>(() => _service.SaveGuestFromCommandAsync(
            new SaveGuestCommand(null, "A", "B", null, "1", "A"), CancellationToken.None));
    }

    // ---- rate plans

    [Theory]
    [InlineData("0")]
    [InlineData("100")]
    public async Task SaveRatePlan_DiscountInRange_Saves(string discount)
    {
        var plan = new RatePlan { DiscountPercentage = decimal.Parse(discount) };

        Assert.Same(plan, await _service.SaveRatePlanAsync(plan, CancellationToken.None));
    }

    [Theory]
    [InlineData("-1")]
    [InlineData("100.5")]
    public async Task SaveRatePlan_DiscountOutOfRange_Throws(string discount)
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveRatePlanAsync(new RatePlan { DiscountPercentage = decimal.Parse(discount) }, CancellationToken.None));

        Assert.Equal("discount_percentage must be 0-100", ex.Message);
    }

    [Fact]
    public async Task SaveRatePlanFromCommand_New_PopulatesFromCommand()
    {
        var saved = await _service.SaveRatePlanFromCommandAsync(
            new SaveRatePlanCommand(null, 2, "Promo", "Desc", "15"), CancellationToken.None);

        Assert.Equal(("Promo", "Desc", 15m, 2L), (saved.Name, saved.Description, saved.DiscountPercentage, saved.RoomTypeId));
        Assert.Same(_roomTypes.Store[2], saved.RoomType);
    }

    [Fact]
    public async Task SaveRatePlanFromCommand_Existing_UpdatesSameInstance()
    {
        var existing = new RatePlan { RatePlanId = 4 };
        _ratePlans.Store[4] = existing;

        var saved = await _service.SaveRatePlanFromCommandAsync(new SaveRatePlanCommand(4, 2, "N", "D", "5"), CancellationToken.None);

        Assert.Same(existing, saved);
    }

    [Fact]
    public async Task SaveRatePlanFromCommand_UnknownRoomType_Throws()
    {
        var ex = await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveRatePlanFromCommandAsync(new SaveRatePlanCommand(null, 404, "N", "D", "5"), CancellationToken.None));

        Assert.Equal("RoomType not found", ex.Message);
    }

    [Fact]
    public async Task SaveRatePlanFromCommand_DiscountAboveHundred_Throws()
    {
        await Assert.ThrowsAsync<ValidationException>(
            () => _service.SaveRatePlanFromCommandAsync(new SaveRatePlanCommand(null, 2, "N", "D", "101"), CancellationToken.None));
    }

    [Fact]
    public async Task SaveRatePlanFromCommand_MissingRoomTypeId_ThrowsInvalidOperation_AsLegacyUnhandledFailure()
    {
        await Assert.ThrowsAsync<InvalidOperationException>(
            () => _service.SaveRatePlanFromCommandAsync(new SaveRatePlanCommand(null, null, "N", "D", "5"), CancellationToken.None));
    }

    [Fact]
    public async Task SaveRatePlanFromCommand_NonNumericDiscount_ThrowsFormatException_AsLegacyUnhandledFailure()
    {
        await Assert.ThrowsAsync<FormatException>(
            () => _service.SaveRatePlanFromCommandAsync(new SaveRatePlanCommand(null, 2, "N", "D", "abc"), CancellationToken.None));
    }

    // ---- rate plan queries

    [Fact]
    public async Task FindRatePlansByRoomTypeId_ReturnsDtosForRoomType()
    {
        _pricing.RatePlans.Add(new RatePlan { RatePlanId = 1, RoomTypeId = 2, Name = "A", RoomType = new RoomType { RoomTypeId = 2 } });
        _pricing.RatePlans.Add(new RatePlan { RatePlanId = 2, RoomTypeId = 3, Name = "B", RoomType = new RoomType { RoomTypeId = 3 } });

        var result = await _service.FindRatePlansByRoomTypeIdAsync(2, CancellationToken.None);

        Assert.Equal("A", Assert.Single(result).Name);
    }
}
