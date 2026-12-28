using System.Globalization;
using HotelReservation.Application.Common.Validation;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Exceptions;
using HotelReservation.Application.Mappings;
using HotelReservation.Application.Pricing;
using HotelReservation.Domain.Enums;
using HotelReservation.Domain.Entities;

namespace HotelReservation.Application.MasterData;

/// <summary>
/// Hotel reference data maintenance use case. Delegates data access to the read repositories
/// and the write repositories, and maps the results to DTOs.
/// </summary>
public sealed class MasterDataService : IMasterDataService
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    private readonly IPricingReadRepository _pricingReadRepository;
    private readonly ISeasonalRateRepository _seasonalRateRepository;
    private readonly IRoomTypeRepository _roomTypeRepository;
    private readonly IRoomRepository _roomRepository;
    private readonly IRatePlanRepository _ratePlanRepository;
    private readonly IGuestRepository _guestRepository;

    /// <summary>
    /// Initializes the service with its repository dependencies.
    /// </summary>
    /// <param name="pricingReadRepository">Read repository for room type, rate plan and seasonal rate lookups.</param>
    /// <param name="seasonalRateRepository">Write repository for seasonal rate persistence.</param>
    /// <param name="roomTypeRepository">Write repository for room type lookups.</param>
    /// <param name="roomRepository">Write repository for room persistence.</param>
    /// <param name="ratePlanRepository">Write repository for rate plan persistence.</param>
    /// <param name="guestRepository">Write repository for guest persistence.</param>
    public MasterDataService(
        IPricingReadRepository pricingReadRepository,
        ISeasonalRateRepository seasonalRateRepository,
        IRoomTypeRepository roomTypeRepository,
        IRoomRepository roomRepository,
        IRatePlanRepository ratePlanRepository,
        IGuestRepository guestRepository)
    {
        _pricingReadRepository = pricingReadRepository ?? throw new ArgumentNullException(nameof(pricingReadRepository));
        _seasonalRateRepository = seasonalRateRepository ?? throw new ArgumentNullException(nameof(seasonalRateRepository));
        _roomTypeRepository = roomTypeRepository ?? throw new ArgumentNullException(nameof(roomTypeRepository));
        _roomRepository = roomRepository ?? throw new ArgumentNullException(nameof(roomRepository));
        _ratePlanRepository = ratePlanRepository ?? throw new ArgumentNullException(nameof(ratePlanRepository));
        _guestRepository = guestRepository ?? throw new ArgumentNullException(nameof(guestRepository));
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<RatePlanDto>> FindRatePlansByRoomTypeIdAsync(
        long roomTypeId,
        CancellationToken cancellationToken)
    {
        var ratePlans = await _pricingReadRepository.FindRatePlansByRoomTypeIdAsync(roomTypeId, cancellationToken);

        return ratePlans
            .Select(ratePlan => RatePlanMapper.ToDto(ratePlan))
            .ToList();
    }

    /// <inheritdoc />
    public async Task<SeasonalRate> SaveSeasonalRateAsync(SeasonalRate entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: if (entity.EndDate < entity.StartDate) { throw new ValidationException("end_date must be on or after start_date"); }
        if (entity.EndDate < entity.StartDate)
        {
            throw new ValidationException("end_date must be on or after start_date");
        }

        // Legacy: if (entity.RateMultiplier <= 0m) { throw new ValidationException("rate_multiplier must be > 0"); }
        if (entity.RateMultiplier <= 0m)
        {
            throw new ValidationException("rate_multiplier must be > 0");
        }

        // Legacy: List<SeasonalRate> existing = this.seasonalRateRepository.FindByRoomTypeId(entity.RoomTypeId);
        IReadOnlyList<SeasonalRate> existing =
            await _pricingReadRepository.FindSeasonalRatesByRoomTypeIdAsync(entity.RoomTypeId, cancellationToken);

        // Legacy: overlap check against every other seasonal rate of the same room type.
        int i;
        for (i = 0; i < existing.Count; i++)
        {
            SeasonalRate other = existing[i];

            // Legacy: a seasonal rate being updated is not compared with its own stored window.
            if (entity.SeasonalRateId != 0 && entity.SeasonalRateId == other.SeasonalRateId)
            {
                continue;
            }

            if (other.OverlapsWindow(entity.StartDate, entity.EndDate))
            {
                throw new ValidationException("SeasonalRate windows for the same room_type_id must not overlap");
            }
        }

        // Legacy: return this.seasonalRateRepository.Save(entity);
        return await _seasonalRateRepository.SaveAsync(entity, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<(SeasonalRate SeasonalRate, bool IsNew)> SaveSeasonalRateFromCommandAsync(
        SaveSeasonalRateCommand command,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(command);

        // Legacy: long? id = FormLong("seasonal_rate_id");
        // Legacy: SeasonalRate entity = id.HasValue ? App.SeasonalRates.FindById(id.Value) : new SeasonalRate();
        SeasonalRate? entity = command.SeasonalRateId.HasValue
            ? await _seasonalRateRepository.FindByIdAsync(command.SeasonalRateId.Value, cancellationToken)
            : new SeasonalRate();

        // Legacy: if (entity == null) { entity = new SeasonalRate(); }
        if (entity == null)
        {
            entity = new SeasonalRate();
        }

        // Legacy: RoomType type = App.RoomTypes.FindById(FormLong("room_type_id").Value);
        RoomType? type = await _roomTypeRepository.FindByIdAsync(command.RoomTypeId, cancellationToken);

        // Legacy: if (type == null) { throw new ValidationException("RoomType not found"); }
        if (type == null)
        {
            throw new ValidationException("RoomType not found");
        }

        // Legacy: entity.RoomType = type; entity.RoomTypeId = type.RoomTypeId;
        entity.RoomType = type;
        entity.RoomTypeId = type.RoomTypeId;

        // Legacy: entity.StartDate = FormDate("start_date"); entity.EndDate = FormDate("end_date");
        // Legacy: entity.RateMultiplier = decimal.Parse(Form("rate_multiplier"));
        entity.StartDate = command.StartDate;
        entity.EndDate = command.EndDate;
        entity.RateMultiplier = command.RateMultiplier;

        // A seasonal rate without a stored identifier is a new record (it is added by the repository save).
        bool isNew = entity.SeasonalRateId == 0;

        // Legacy: App.MasterData.SaveSeasonalRate(entity);
        SeasonalRate saved = await SaveSeasonalRateAsync(entity, cancellationToken);

        return (saved, isNew);
    }

    /// <inheritdoc />
    public async Task<RoomType> SaveRoomTypeAsync(RoomType entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: CanonicalValidators.RequirePositiveCapacity(entity.Capacity);
        CanonicalValidators.RequirePositiveCapacity(entity.Capacity);

        // Legacy: CanonicalValidators.RequireNonNegativeMoney(entity.BaseRate, "base_rate");
        CanonicalValidators.RequireNonNegativeMoney(entity.BaseRate, "base_rate");

        // Legacy: return this.roomTypeRepository.Save(entity);
        return await _roomTypeRepository.SaveAsync(entity, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<(RoomType RoomType, bool IsNew)> SaveRoomTypeFromCommandAsync(
        SaveRoomTypeCommand command,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(command);

        // Legacy: long? id = FormLong("room_type_id");
        // Legacy: RoomType entity = id.HasValue ? App.RoomTypes.FindById(id.Value) : new RoomType();
        RoomType? entity = command.RoomTypeId.HasValue
            ? await _roomTypeRepository.FindByIdAsync(command.RoomTypeId.Value, cancellationToken)
            : new RoomType();

        // Legacy: if (entity == null) { entity = new RoomType(); }
        if (entity == null)
        {
            entity = new RoomType();
        }

        // Legacy: entity.Name = Form("name"); entity.Description = Form("description");
        entity.Name = command.Name;
        entity.Description = command.Description;

        // Legacy: entity.Capacity = int.Parse(Form("capacity")); entity.BaseRate = decimal.Parse(Form("base_rate"));
        // (parsing is performed by the API model binder; the parsed values arrive in the command)
        entity.Capacity = command.Capacity;
        entity.BaseRate = command.BaseRate;

        // A room type without a stored identifier is a new record (it is added by the repository save).
        bool isNew = entity.RoomTypeId == 0;

        // Legacy: App.MasterData.SaveRoomType(entity);
        RoomType saved = await SaveRoomTypeAsync(entity, cancellationToken);

        return (saved, isNew);
    }

    /// <inheritdoc />
    public async Task<Room> SaveRoomAsync(Room entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: if (string.IsNullOrEmpty(entity.RoomStatusCode)) { entity.RoomStatus = RoomStatus.AVAILABLE; }
        if (string.IsNullOrEmpty(entity.RoomStatusCode))
        {
            // Legacy: the RoomStatus setter stores StatusCodec.Code(value) in RoomStatusCode.
            entity.RoomStatusCode = StatusCodec.Code(RoomStatus.AVAILABLE);
        }

        // Legacy: return this.roomRepository.Save(entity);
        return await _roomRepository.SaveAsync(entity, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<Room> SaveRoomFromCommandAsync(SaveRoomCommand command, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(command);

        // Legacy: long? id = FormLong("room_id");
        // Legacy: Room entity = id.HasValue ? App.Rooms.FindById(id.Value) : new Room();
        Room? entity = command.RoomId.HasValue
            ? await _roomRepository.FindByIdAsync(command.RoomId.Value, cancellationToken)
            : new Room();

        // Legacy: if (entity == null) { entity = new Room(); }
        if (entity == null)
        {
            entity = new Room();
        }

        // Legacy: long roomTypeId = FormLong("room_type_id").Value;
        // A missing or non-numeric room_type_id is reported as a validation failure (HTTP 400 contract).
        if (!command.RoomTypeId.HasValue)
        {
            throw new ValidationException("room_type_id must be a numeric identifier");
        }

        // Legacy: RoomType type = App.RoomTypes.FindById(roomTypeId);
        RoomType? type = await _roomTypeRepository.FindByIdAsync(command.RoomTypeId.Value, cancellationToken);

        // Legacy: if (type == null) { throw new ValidationException("RoomType not found"); }
        if (type == null)
        {
            throw new ValidationException("RoomType not found");
        }

        // Legacy: entity.RoomType = type; entity.RoomTypeId = type.RoomTypeId;
        // The target Room entity resolves its room type foreign key through the RoomType navigation.
        entity.RoomType = type;

        // Legacy: entity.RoomNumber = Form("room_number");
        // Legacy Form() may return null; the value is passed through unchanged so that the persistence layer rejects it as it did before.
        entity.RoomNumber = command.RoomNumber!;

        // Legacy: entity.Floor = int.Parse(Form("floor"));
        // Non-integer text is reported as a validation failure (HTTP 400 contract).
        if (!int.TryParse(command.Floor, NumberStyles.Integer, CultureInfo.CurrentCulture, out int floor))
        {
            throw new ValidationException("floor must be an integer");
        }

        entity.Floor = floor;

        // Legacy: entity.RoomStatus = StatusCodec.ParseRoom(Form("room_status"));
        // StatusCodec.ParseRoom reports a missing or unknown status as ArgumentException; it is surfaced as a validation failure.
        RoomStatus status;
        try
        {
            status = StatusCodec.ParseRoom(command.RoomStatus ?? string.Empty);
        }
        catch (ArgumentException ex)
        {
            throw new ValidationException(ex.Message);
        }

        // Legacy RoomStatus setter stores the status code in RoomStatusCode.
        entity.RoomStatusCode = StatusCodec.Code(status);

        // Legacy: App.MasterData.SaveRoom(entity);
        return await SaveRoomAsync(entity, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<Guest> SaveGuestAsync(Guest entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: CanonicalValidators.RequireEmail(entity.Email);
        CanonicalValidators.RequireEmail(entity.Email);

        // Legacy: return this.guestRepository.Save(entity);
        return await _guestRepository.SaveAsync(entity, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<(Guest Guest, bool IsNew)> SaveGuestFromCommandAsync(
        SaveGuestCommand command,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(command);

        // Legacy: Guest entity = new Guest();
        Guest entity = new Guest();

        // Legacy: long? id = FormLong("guest_id"); if (id.HasValue) { Guest existing = App.Guests.FindById(id.Value); ... }
        if (command.GuestId.HasValue)
        {
            Guest? existing = await _guestRepository.FindByIdAsync(command.GuestId.Value, cancellationToken);

            // Legacy: if (existing != null) { entity = existing; }
            if (existing != null)
            {
                entity = existing;
            }
        }

        // Legacy: entity.FirstName = Form("first_name"); entity.LastName = Form("last_name"); entity.Email = Form("email");
        // Legacy: entity.Phone = Form("phone"); entity.Address = Form("address");
        // Legacy Form() may return null; the values are passed through unchanged so that the email rule rejects them as before.
        entity.FirstName = command.FirstName!;
        entity.LastName = command.LastName!;
        entity.Email = command.Email!;
        entity.Phone = command.Phone!;
        entity.Address = command.Address!;

        // A guest without a stored identifier is a new record (it is added by the repository save).
        bool isNew = entity.GuestId == 0;

        // Legacy: App.MasterData.SaveGuest(entity);
        Guest saved = await SaveGuestAsync(entity, cancellationToken);

        return (saved, isNew);
    }

    /// <inheritdoc />
    public async Task<RatePlan> SaveRatePlanAsync(RatePlan entity, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(entity);

        // Legacy: CanonicalValidators.RequireDiscountPercent(entity.DiscountPercentage);
        CanonicalValidators.RequireDiscountPercent(entity.DiscountPercentage);

        // Legacy: return this.ratePlanRepository.Save(entity);
        return await _ratePlanRepository.SaveAsync(entity, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<RatePlan> SaveRatePlanFromCommandAsync(SaveRatePlanCommand command, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(command);

        // Legacy: long? id = FormLong("rate_plan_id");
        // Legacy: RatePlan entity = id.HasValue ? App.RatePlans.FindById(id.Value) : new RatePlan();
        RatePlan? entity = command.RatePlanId.HasValue
            ? await _ratePlanRepository.FindByIdAsync(command.RatePlanId.Value, cancellationToken)
            : new RatePlan();

        // Legacy: if (entity == null) { entity = new RatePlan(); }
        if (entity == null)
        {
            entity = new RatePlan();
        }

        // Legacy: RoomType type = App.RoomTypes.FindById(FormLong("room_type_id").Value);
        // A missing room_type_id fails on the nullable value access exactly as the legacy action did (unhandled, HTTP 500).
        RoomType? type = await _roomTypeRepository.FindByIdAsync(command.RoomTypeId.Value, cancellationToken);

        // Legacy: if (type == null) { throw new ValidationException("RoomType not found"); }
        if (type == null)
        {
            throw new ValidationException("RoomType not found");
        }

        // Legacy: entity.RoomType = type; entity.RoomTypeId = type.RoomTypeId;
        entity.RoomType = type;
        entity.RoomTypeId = type.RoomTypeId;

        // Legacy: entity.Name = Form("name"); entity.Description = Form("description");
        // Legacy Form() may return null; the values are passed through unchanged so that the persistence layer handles them as before.
        entity.Name = command.Name!;
        entity.Description = command.Description!;

        // Legacy: entity.DiscountPercentage = decimal.Parse(Form("discount_percentage"));
        // A missing or non-numeric value raises the same parse exception as the legacy action (unhandled, HTTP 500).
        entity.DiscountPercentage = decimal.Parse(command.DiscountPercentage!);

        // Legacy: App.MasterData.SaveRatePlan(entity);
        return await SaveRatePlanAsync(entity, cancellationToken);
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<RatePlanDto>> ListRatePlansAsync(CancellationToken cancellationToken)
    {
        // Legacy: return this.ratePlanRepository.FindAll();
        var ratePlans = await _ratePlanRepository.FindAllAsync(cancellationToken);

        return ratePlans
            .Select(ratePlan => RatePlanMapper.ToDto(ratePlan))
            .ToList();
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<SeasonalRate>> ListSeasonalRatesAsync(CancellationToken cancellationToken)
    {
        // Legacy: return this.seasonalRateRepository.FindAll();
        return await _pricingReadRepository.FindAllSeasonalRatesAsync(cancellationToken);
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<RoomTypeDto>> ListRoomTypesAsync(CancellationToken cancellationToken)
    {
        // Legacy: return this.roomTypeRepository.FindAll();
        var roomTypes = await _roomTypeRepository.FindAllAsync(cancellationToken);

        return roomTypes
            .Select(roomType => RoomTypeMapper.ToDto(roomType))
            .ToList();
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<GuestDto>> ListGuestsAsync(CancellationToken cancellationToken)
    {
        // Legacy: return this.guestRepository.FindAll();
        var guests = await _guestRepository.FindAllAsync(cancellationToken);

        return guests
            .Select(guest => GuestMapper.ToDto(guest))
            .ToList();
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<RoomDto>> ListRoomsAsync(CancellationToken cancellationToken)
    {
        // Legacy: return this.roomRepository.FindAll();
        var rooms = await _roomRepository.FindAllAsync(cancellationToken);

        return rooms
            .Select(room => RoomMapper.ToDto(room))
            .ToList();
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<Room>> ListRoomsWithRoomTypeAsync(CancellationToken cancellationToken)
    {
        // Legacy: return this.roomRepository.FindAll(); (rooms with RoomType included, ordered by RoomNumber)
        var rooms = await _roomRepository.FindAllAsync(cancellationToken);

        return rooms;
    }

    // NEW METHODS GO HERE
}
